import { Component, onMounted, onWillStart, onWillUnmount, reactive, useState } from "@odoo/owl";
import { threadActionsRegistry } from "@mail/core/common/thread_actions";
import { Thread } from "@mail/core/common/thread_model";
import { Record } from "@mail/core/common/record";
import { DiscussClientAction } from "@mail/core/public_web/discuss_client_action";
import { DiscussApp } from "@mail/core/public_web/discuss_app_model";
import { MessagingMenu } from "@mail/core/public_web/messaging_menu";
import { Discuss } from "@mail/core/public_web/discuss";
import { ChatWindow } from "@mail/core/common/chat_window";
import {
    DiscussSidebar,
    discussSidebarItemsRegistry,
} from "@mail/core/public_web/discuss_sidebar";
import {
    DiscussSidebarCategories,
    DiscussSidebarCategory,
} from "@mail/discuss/core/public_web/discuss_sidebar_categories";
import { DiscussAppCategory } from "@mail/core/public_web/discuss_app_category_model";
import { compareDatetime } from "@mail/utils/common/misc";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { session } from "@web/session";

/**
 * LOS CHATS DENTRO DEL CHATROOM (David, 25 y 26-11-2026).
 *
 * 1. El menú «Chats» del ChatRoom abre la pantalla de conversaciones de Odoo
 *    (`mail.action_discuss`) con `gts_chatroom` en el contexto: dentro de la
 *    app y SOLO con lo del ChatRoom. Sin la «Bandeja de entrada», los
 *    destacados ni el historial de Odoo, que traen todo lo demás. Desde el
 *    icono de conversaciones de siempre se sigue viendo todo.
 * 2. El lateral se reparte POR COLA, como las bandejas: Sin atender, Para
 *    mí, Contestadas sin asignar, Con otros operadores, Atendidos por la IA
 *    y Resueltas. Cada apartado se despliega con sus chats. La cola la manda
 *    el servidor (`_gts_datos_cola`) al cargar y por el bus al cambiar.
 * 3. En la cabecera de cada chat: Atender (cogerla y unirse), Devolver a la
 *    IA y Resuelta. Los mismos botones que las tarjetas.
 * 4. «Nueva conversación»: contacto, canal y plantilla, sin salir de aquí.
 * 5. Arriba, EL BUZÓN: el nombre del canal y el número por el que se
 *    atiende, para no contestar desde el que no es. Con varios, se elige.
 *    Mientras haya conversaciones sin atender, una bolita roja parpadea y
 *    pita cada pocos segundos (se puede silenciar).
 * 6. «Pasar a otra persona» en la cabecera del chat.
 * 7. En la bandeja de entrada NO se escribe (David, 04-12-2026): en vez del
 *    cuadro de escribir, «Atender: me la quedo».
 *
 * Lo que no es del portal (otras pasarelas) sigue en el apartado «ChatRoom».
 *
 * RAMA 18 (portado el 28-11-2026 desde la 19.0.0.19.1). Lo que cambia, todo
 * comprobado contra ~/ref/odoo-18.0/addons/mail/static/src:
 * - los campos de los modelos del store son `Record.one`/`Record.attr` (en la
 *   19 se escriben con el helper de campos de la 19);
 * - `DiscussAppCategory` vive en `core/public_web` y no en `discuss/core`;
 * - las acciones de la cabecera reciben el COMPONENTE (`condition(component)`,
 *   `open(component)`), no `{ owner, thread }`: ver `accionDelPortal`;
 * - el store no es reactivo por sí solo: los componentes lo envuelven en
 *   `useState`, como hace el propio Discuss de la 18;
 * - la plantilla del apartado del lateral no tiene `t[@name='titleText']`:
 *   el icono y el contador se cuelgan del nombre (`category.name`).
 */

// La vista que se está pintando: la del ChatRoom o la de siempre. Variable
// del módulo y no un campo del store: lo fija la acción antes de pintar.
const vista = { soloChatroom: false };

// El buzón elegido en el lateral (false = todos los míos). Reactivo: al
// cambiarlo se repinta. Clave nueva: la vieja guardaba un canal, no un buzón.
const CLAVE_BUZON = "gts_chatroom.buzon_id";
const CLAVE_SILENCIO = "gts_chatroom.silencio";
const filtro = reactive({ buzon: leerNumero(CLAVE_BUZON) });

function leerNumero(clave) {
    try {
        return parseInt(browser.localStorage.getItem(clave)) || false;
    } catch {
        return false;
    }
}

function delBuzon(thread) {
    return !filtro.buzon || thread.gts_buzon_id === filtro.buzon;
}

// (id del apartado, nombre, icono). El orden es el de la pantalla.
const APARTADOS = [
    // La BANDEJA DE ENTRADA: donde entra todo lo que nadie ha cogido
    // (David, 26-11-2026). Siempre abierta, con contador y bolita.
    ["gts_esperando", _t("Bandeja de entrada (sin atender)"), "fa fa-inbox"],
    ["gts_mias", _t("Mis chats"), "fa fa-user-circle-o"],
    ["gts_contestada", _t("Contestadas sin asignar"), "fa fa-reply"],
    ["gts_otros", _t("Atendidas por compañeros"), "fa fa-users"],
    ["gts_ia", _t("Atendidos por la IA"), "fa fa-magic"],
    ["gts_resuelta", _t("Resueltas"), "fa fa-check-circle-o"],
    // Lo marcado como spam: la IA no le contesta y no cuenta como pendiente.
    ["gts_spam", _t("Spam"), "fa fa-ban"],
];

function esNuestro(id) {
    return id === "gateway" || String(id).startsWith("gts_");
}

function esMia(thread) {
    const correo = session.gts_chatroom_correo;
    return Boolean(correo && thread.gts_asignado_a === correo);
}

function apartadoDe(thread) {
    if (thread.gts_spam) {
        return "gts_spam";
    }
    switch (thread.gts_cola) {
        case "esperando":
            return "gts_esperando";
        case "contestada":
            return "gts_contestada";
        case "asignada":
            return esMia(thread) ? "gts_mias" : "gts_otros";
        case "ia":
            return "gts_ia";
        case "resuelta":
            return "gts_resuelta";
    }
    return false;
}

patch(DiscussApp.prototype, {
    setup(env) {
        super.setup(env);
        // Mismo apartado que el de mail_gateway (id «gateway»), otro nombre.
        // Queda para lo que no es del portal y se esconde si está vacío.
        this.gateway = Record.one("DiscussAppCategory", {
            compute() {
                return {
                    extraClass: "o-mail-DiscussSidebarCategory-gateway",
                    id: "gateway",
                    name: _t("ChatRoom"),
                    icon: "fa fa-comments",
                    canView: false,
                    hideWhenEmpty: true,
                    sequence: 9,
                    serverStateKey: "is_discuss_sidebar_category_gateway_open",
                };
            },
            eager: true,
        });
        APARTADOS.forEach(([id, name, icon], n) => {
            this[id] = Record.one("DiscussAppCategory", {
                compute() {
                    return {
                        extraClass: `o-mail-DiscussSidebarCategory-${id}`,
                        id,
                        name,
                        icon,
                        canView: false,
                        sequence: 1 + n,
                    };
                },
                eager: true,
            });
        });
    },
});

patch(DiscussAppCategory.prototype, {
    get open() {
        // La bandeja de entrada no se puede plegar: lo que espera, se ve.
        return this.id === "gts_esperando" ? true : super.open;
    },
    set open(value) {
        if (this.id !== "gts_esperando") {
            super.open = value;
        }
    },
    get isVisible() {
        if (vista.soloChatroom && !esNuestro(this.id)) {
            return false;
        }
        // En las conversaciones de siempre, solo los apartados con algo: a
        // quien no atiende WhatsApp no se le llena el lateral de vacíos.
        if (!vista.soloChatroom && String(this.id).startsWith("gts_") && !this.threads.length) {
            return false;
        }
        return super.isVisible;
    },
    sortThreads(t1, t2) {
        if (String(this.id).startsWith("gts_")) {
            return compareDatetime(t2.lastInterestDt, t1.lastInterestDt) || t2.id - t1.id;
        }
        return super.sortThreads(t1, t2);
    },
});

patch(Thread.prototype, {
    setup() {
        super.setup();
        this.gts_cola = Record.attr(false);
        this.gts_asignado_a = Record.attr(false);
        this.gts_asignado_nombre = Record.attr(false);
        this.gts_canal_id = Record.attr(false);
        this.gts_buzon_id = Record.attr(false);
        this.gts_spam = Record.attr(false);
        this.gts_cortada = Record.attr(false);
        this.gts_corte_titulo = Record.attr(false);
        this.gts_corte_explicacion = Record.attr(false);
        this.gts_codigo_recarga = Record.attr(false);
        this.gts_saldo_texto = Record.attr(false);
        this.gts_puede_vincular = Record.attr(false);
        this.gts_vinculos = Record.attr([]);
    },
    _computeDiscussAppCategory() {
        if (this.channel_type === "gateway" && this.gts_cola) {
            const apartado = apartadoDe(this);
            if (apartado) {
                return this.store.discuss[apartado];
            }
        }
        return super._computeDiscussAppCategory(...arguments);
    },
});

patch(DiscussSidebar.prototype, {
    get discussSidebarItems() {
        if (!vista.soloChatroom) {
            return super.discussSidebarItems;
        }
        // Sin la bandeja de entrada, los destacados ni el historial.
        return discussSidebarItemsRegistry
            .getEntries()
            .filter(([clave]) => clave !== "mailbox")
            .map(([, item]) => item);
    },
});

patch(DiscussSidebarCategory.prototype, {
    /** El icono de cada apartado del ChatRoom, delante del nombre. */
    get gtsIcono() {
        return String(this.category.id).startsWith("gts_") ? this.category.icon : false;
    },
    /** Las que esperan en la bandeja de entrada (del buzón elegido). */
    get gtsPendientes() {
        if (this.category.id !== "gts_esperando") {
            return 0;
        }
        return this.category.threads.filter((t) => t.displayInSidebar && delBuzon(t))
            .length;
    },
    get actions() {
        const actions = super.actions;
        if (this.category.id === "gts_resuelta") {
            // El histórico entero, con buscador: al resolverse salen del
            // lateral, pero hay que poder encontrarlas (calidad).
            actions.push({
                onSelect: () =>
                    this.env.services.action.doAction("gts_chatroom.action_chatroom_resueltas"),
                label: _t("Histórico de resueltas: buscar por nombre o teléfono"),
                icon: "fa fa-history",
            });
        }
        return actions;
    },
});

patch(DiscussSidebarCategories.prototype, {
    setup() {
        super.setup(...arguments);
        // Leer el filtro a través de useState suscribe el lateral a él.
        this.gtsFiltro = useState(filtro);
    },
    filteredThreads(threads) {
        const hilos = super.filteredThreads(threads);
        if (!vista.soloChatroom || !this.gtsFiltro.buzon) {
            return hilos;
        }
        return hilos.filter(
            (thread) => thread.channel_type !== "gateway" || delBuzon(thread)
        );
    },
});

patch(DiscussClientAction.prototype, {
    setup() {
        super.setup(...arguments);
        // Antes de pintar: el lateral se dibuja ya filtrado.
        vista.soloChatroom = Boolean(this.props.action?.context?.gts_chatroom);
        if (vista.soloChatroom && this.store.discuss.activeTab === "main") {
            // En el móvil, la pestaña «main» de Odoo (los buzones) pinta la
            // bandeja de entrada de avisos internos en vez de la lista: se
            // empieza por la lista. Rama 18: no hay pestaña «notification»;
            // cualquier otra que no sea «main» enseña la lista
            // (mail.MessagingMenu.content y mail.Discuss de la 18).
            this.store.discuss.activeTab = "channel";
        }
    },
    async restoreDiscussThread(props) {
        if (!vista.soloChatroom) {
            return super.restoreDiscussThread(props);
        }
        // EN EL CHATROOM SOLO SE ABRE UNA CONVERSACIÓN DEL CHATROOM (David,
        // 26-11-2026): a José, recién dado de alta, le salía al entrar la
        // última conversación interna de Odoo o el chat de bienvenida de
        // OdooBot. Se abre la que pide el enlace (una tarjeta, un aviso) o la
        // última del ChatRoom; si no hay, la ventana queda en blanco hasta
        // que entre una.
        let explicito = props.action.context.active_id ?? props.action.params?.active_id;
        // Un enlace `?active_id=5` (la tarjeta, el aviso de espera) llega como
        // NÚMERO, y `parseActiveId` de Odoo hace `.split("_")`: se le da la
        // forma que espera, «discuss.channel_5».
        if (typeof explicito === "number" || /^\d+$/.test(String(explicito ?? ""))) {
            explicito = `discuss.channel_${explicito}`;
        }
        // (La 19 guarda además la última conversación abierta,
        // `discuss.lastActiveId`; la 18 no la tiene.)
        const candidato =
            explicito ||
            this.store.Thread.localIdToActiveId(this.store.discuss.thread?.localId);
        if (candidato && (explicito || this._gtsEsDelChatroom(candidato))) {
            return super.restoreDiscussThread({
                ...props,
                action: {
                    ...props.action,
                    context: { ...props.action.context, active_id: candidato },
                },
            });
        }
        this.store.discuss.thread = undefined;
        this.store.discuss.hasRestoredThread = true;
    },
    _gtsEsDelChatroom(activeId) {
        const [model, id] = String(activeId).split("_");
        if (model !== "discuss.channel") {
            return false;
        }
        const thread = this.store.Thread.get({ model, id: parseInt(id) });
        return thread?.channel_type === "gateway";
    },
});

// ---------------------------------------------------------------------
// El buzón: nombre, número y el aviso de lo que espera
// ---------------------------------------------------------------------

let audio = null;

function pitar() {
    // Dos notas cortas, sin fichero de sonido. El navegador no deja sonar
    // nada hasta que se ha pulsado algo en la página: el primer pitido puede
    // no oírse.
    try {
        audio = audio || new (window.AudioContext || window.webkitAudioContext)();
        audio.resume?.();
        [0, 0.25].forEach((desfase, n) => {
            const nota = audio.createOscillator();
            const volumen = audio.createGain();
            const inicio = audio.currentTime + desfase;
            nota.frequency.value = n ? 1175 : 880;
            volumen.gain.setValueAtTime(0.0001, inicio);
            volumen.gain.exponentialRampToValueAtTime(0.25, inicio + 0.02);
            volumen.gain.exponentialRampToValueAtTime(0.0001, inicio + 0.2);
            nota.connect(volumen).connect(audio.destination);
            nota.start(inicio);
            nota.stop(inicio + 0.22);
        });
    } catch {
        // Sin audio: queda la bolita.
    }
}

// Cada cuánto pita mientras haya conversaciones sin atender.
const CADA_MS = 20000;

export class GtsBuzon extends Component {
    static template = "gts_chatroom.Buzon";
    static props = {};

    setup() {
        super.setup();
        this.store = useState(useService("mail.store"));
        this.orm = useService("orm");
        this.action = useService("action");
        this.filtro = useState(filtro);
        this.estado = useState({
            buzones: [],
            silencio: Boolean(leerNumero(CLAVE_SILENCIO)),
        });
        onWillStart(async () => {
            if (!vista.soloChatroom) {
                return;
            }
            this.estado.buzones = await this.orm.call("gts.chatroom.buzon", "gts_mis_buzones", []);
            // Un buzón guardado que ya no es mío no puede dejar el lateral vacío.
            if (!this.estado.buzones.some((b) => b.id === this.filtro.buzon)) {
                this.filtro.buzon = false;
            }
        });
        onMounted(() => {
            this.reloj = browser.setInterval(() => this.avisar(), CADA_MS);
            this.avisar();
        });
        onWillUnmount(() => browser.clearInterval(this.reloj));
    }

    get visible() {
        return vista.soloChatroom && this.estado.buzones.length > 0;
    }

    get esAdmin() {
        return Boolean(session.is_admin);
    }

    get elegido() {
        return this.estado.buzones.find((b) => b.id === this.filtro.buzon) || false;
    }

    /** Las que esperan, en vivo: del bus, no de la carga. */
    esperandoDe(buzon) {
        return (this.store.discuss.gts_esperando?.threads || []).filter(
            (t) => t.gts_buzon_id === buzon.id
        ).length;
    }

    get pendientes() {
        return (this.store.discuss.gts_esperando?.threads || []).filter(delBuzon).length;
    }

    /** El corte de alguno de mis canales: lo que llega en vivo con las
     * conversaciones manda sobre lo cargado al abrir. */
    get corte() {
        const hilos = Object.values(this.store.Thread?.records || {}).filter(
            (t) => t.channel_type === "gateway" && t.gts_canal_id
        );
        const vivo = hilos.find((t) => t.gts_cortada);
        if (vivo) {
            return {
                titulo: vivo.gts_corte_titulo,
                explicacion: vivo.gts_corte_explicacion,
                codigo: vivo.gts_codigo_recarga,
                saldo: vivo.gts_saldo_texto,
            };
        }
        const conocidos = new Set(hilos.map((t) => t.gts_canal_id));
        const canal = this.estado.buzones
            .flatMap((b) => b.canales)
            .find((c) => c.gts_cortada && !conocidos.has(c.id));
        return canal
            ? {
                  titulo: canal.gts_corte_titulo,
                  explicacion: canal.gts_corte_explicacion,
                  codigo: canal.gts_codigo_recarga,
                  saldo: canal.gts_saldo_texto,
              }
            : false;
    }

    async gtsComprobarSaldo() {
        await comprobarSaldo(this);
        this.estado.buzones = await this.orm.call("gts.chatroom.buzon", "gts_mis_buzones", []);
    }

    avisar() {
        if (this.visible && this.pendientes && !this.estado.silencio) {
            pitar();
        }
    }

    elegir(id) {
        this.filtro.buzon = id || false;
        try {
            browser.localStorage.setItem(CLAVE_BUZON, this.filtro.buzon || "");
        } catch {
            // Sin almacenamiento: vale para esta pestaña.
        }
    }

    silenciar() {
        this.estado.silencio = !this.estado.silencio;
        try {
            browser.localStorage.setItem(CLAVE_SILENCIO, this.estado.silencio ? "1" : "");
        } catch {
            // Sin almacenamiento: vale para esta pestaña.
        }
        if (!this.estado.silencio) {
            pitar();
        }
    }

    abrirPendiente() {
        const thread = (this.store.discuss.gts_esperando?.threads || []).find(delBuzon);
        thread?.setAsDiscussThread();
    }

    nuevoBuzon() {
        this.action.doAction("gts_chatroom.action_chatroom_buzones");
    }
}

/** La lista de buzones, debajo de los apartados, como en Superchat. */
export class GtsBuzones extends GtsBuzon {
    static template = "gts_chatroom.Buzones";

    avisar() {
        // El pitido lo da la cabecera; aquí, una sola vez no dos.
    }
}

discussSidebarItemsRegistry.add("gts_buzon", GtsBuzon, { sequence: 15 });
discussSidebarItemsRegistry.add("gts_buzones", GtsBuzones, { sequence: 35 });

// ---------------------------------------------------------------------
// Nueva conversación
// ---------------------------------------------------------------------

export class GtsNuevaConversacion extends Component {
    static template = "gts_chatroom.NuevaConversacion";
    static props = {};

    setup() {
        super.setup();
        this.store = useState(useService("mail.store"));
        this.action = useService("action");
    }

    get visible() {
        return vista.soloChatroom;
    }

    abrir() {
        this.action.doAction("gts_chatroom.action_chatroom_nueva", {
            onClose: async (info) => {
                if (!info?.gts_canal_id) {
                    return;
                }
                const thread = await this.store.Thread.getOrFetch({
                    model: "discuss.channel",
                    id: info.gts_canal_id,
                });
                thread?.setAsDiscussThread();
            },
        });
    }
}

discussSidebarItemsRegistry.add("gts_nueva_conversacion", GtsNuevaConversacion, {
    sequence: 25,
});

// ---------------------------------------------------------------------
// Atender, devolver a la IA y resolver, desde la cabecera del chat
// ---------------------------------------------------------------------

function esDelPortal(owner, thread) {
    return (
        thread?.model === "discuss.channel" &&
        thread.channel_type === "gateway" &&
        Boolean(thread.gts_cola) &&
        (!owner.props.chatWindow || owner.props.chatWindow.isOpen)
    );
}

/** «Ya he recargado, comprobar» (David, 10-12-2026), como el botón de la
 * licencia de Odoo: pregunta al servidor de ChatRoom por cada cuenta. Si ya
 * no está cortada, la banda se va sola con el aviso del bus. */
async function comprobarSaldo(owner) {
    const cuentas = await owner.env.services.orm.call("mail.gateway", "gts_comprobar_cuentas", []);
    const cortadas = cuentas.filter((c) => c.cortada);
    const fallos = cuentas.filter((c) => c.error);
    if (fallos.length) {
        owner.env.services.notification.add(fallos.map((c) => c.error).join("\n"), {
            type: "danger",
            title: _t("No se ha podido comprobar"),
        });
    } else if (cortadas.length) {
        owner.env.services.notification.add(
            cortadas.map((c) => c.saldo || c.titulo || c.nombre).join("\n"),
            { type: "warning", title: _t("Sigue sin saldo") }
        );
    } else {
        owner.env.services.notification.add(_t("Ya puedes escribir."), {
            type: "success",
            title: _t("Saldo comprobado"),
        });
    }
}

async function cambiarRelevo(owner, thread, metodo) {
    const resultado = await owner.env.services.orm.call(
        "discuss.channel",
        metodo,
        [[thread.id]],
        { context: { gts_desde_chats: true } }
    );
    // Si el portal no lo aceptó, vuelve el aviso con el motivo.
    if (resultado) {
        await owner.env.services.action.doAction(resultado);
    }
}

async function marcarSpam(owner, thread, spam) {
    await owner.env.services.orm.call("discuss.channel", "action_gts_spam", [[thread.id]], {
        spam,
    });
}

/**
 * Rama 18: el registro de acciones llama a `condition(component)` y
 * `open(component)` con el componente que pinta la cabecera (Discuss o la
 * ventana de chat), que tiene `thread` y `props.chatWindow`
 * (mail/static/src/core/common/thread_actions.js). La 19 pasa
 * `{ owner, thread }`. Así las acciones se escriben igual en las dos ramas.
 */
function accionDelPortal(accion) {
    const contexto = (component) => ({ owner: component, thread: component.thread });
    return {
        ...accion,
        condition: (component) => accion.condition(contexto(component)),
        open: (component) => accion.open(contexto(component)),
    };
}

threadActionsRegistry
    .add("gts-spam", accionDelPortal({
        condition: ({ owner, thread }) => esDelPortal(owner, thread) && !thread.gts_spam,
        icon: "fa fa-fw fa-ban",
        iconLarge: "fa fa-fw fa-lg fa-ban",
        name: _t("Marcar como spam: la IA deja de contestarle"),
        open: ({ owner, thread }) => marcarSpam(owner, thread, true),
        sequence: 30,
    }))
    .add("gts-no-spam", accionDelPortal({
        condition: ({ owner, thread }) => esDelPortal(owner, thread) && thread.gts_spam,
        icon: "fa fa-fw fa-undo",
        iconLarge: "fa fa-fw fa-lg fa-undo",
        name: _t("No es spam"),
        open: ({ owner, thread }) => marcarSpam(owner, thread, false),
        sequence: 30,
    }))
    .add("gts-descartar", accionDelPortal({
        // Una conversación abierta desde «Nueva conversación» a la que no se
        // llegó a escribir: el portal aún no la conoce (sin cola).
        condition: ({ owner, thread }) =>
            thread?.model === "discuss.channel" &&
            thread.channel_type === "gateway" &&
            !thread.gts_cola &&
            vista.soloChatroom &&
            (!owner.props.chatWindow || owner.props.chatWindow.isOpen),
        icon: "fa fa-fw fa-trash-o",
        iconLarge: "fa fa-fw fa-lg fa-trash-o",
        name: _t("Descartar (no se le ha escrito nada)"),
        async open({ owner, thread }) {
            await owner.env.services.orm.call("discuss.channel", "action_gts_descartar", [
                [thread.id],
            ]);
            thread.store.discuss.thread = undefined;
            thread.delete();
        },
        sequence: 9,
    }))
    .add("gts-pasar", accionDelPortal({
        condition: ({ owner, thread }) =>
            esDelPortal(owner, thread) && thread.gts_cola !== "resuelta",
        // Persona con flecha: «transferir a un compañero», como en las
        // centralitas.
        icon: "fa fa-fw fa-user-plus",
        iconLarge: "fa fa-fw fa-lg fa-user-plus",
        name: _t("Pasar a otro operador"),
        async open({ owner, thread }) {
            const accion = await owner.env.services.orm.call(
                "discuss.channel",
                "action_gts_pasar",
                [[thread.id]]
            );
            await owner.env.services.action.doAction(accion);
        },
        sequence: 8,
    }))
    .add("gts-atender", accionDelPortal({
        condition: ({ owner, thread }) =>
            esDelPortal(owner, thread) && !(thread.gts_cola === "asignada" && esMia(thread)),
        icon: "fa fa-fw fa-hand-paper-o",
        iconLarge: "fa fa-fw fa-lg fa-hand-paper-o",
        name: _t("Atender: me la quedo"),
        open: ({ owner, thread }) => cambiarRelevo(owner, thread, "action_alma_atender"),
        sequence: 5,
    }))
    .add("gts-devolver-ia", accionDelPortal({
        condition: ({ owner, thread }) => esDelPortal(owner, thread) && thread.gts_cola !== "ia",
        icon: "fa fa-fw fa-magic",
        iconLarge: "fa fa-fw fa-lg fa-magic",
        name: _t("Devolver a la IA"),
        open: ({ owner, thread }) => cambiarRelevo(owner, thread, "action_alma_devolver_ia"),
        sequence: 6,
    }))
    .add("gts-resolver", accionDelPortal({
        condition: ({ owner, thread }) =>
            esDelPortal(owner, thread) && thread.gts_cola !== "resuelta",
        icon: "fa fa-fw fa-check",
        iconLarge: "fa fa-fw fa-lg fa-check",
        name: _t("Dar por resuelta"),
        open: ({ owner, thread }) => cambiarRelevo(owner, thread, "action_alma_resolver"),
        sequence: 7,
    }))
    // VINCULAR A UN TICKET O A UNA TAREA (David, 11-12-2026): lo hablado se
    // copia a esa ficha y las horas se imputan allí. El asistente lo trae el
    // módulo puente; sin ninguno instalado, el botón no sale.
    .add("gts-vincular", accionDelPortal({
        condition: ({ owner, thread }) =>
            esDelPortal(owner, thread) && Boolean(thread.gts_puede_vincular),
        icon: "fa fa-fw fa-link",
        iconLarge: "fa fa-fw fa-lg fa-link",
        name: ({ thread }) =>
            thread.gts_vinculos?.length
                ? _t("Vinculada a: %s (cambiar)", thread.gts_vinculos.map((v) => v.nombre).join(", "))
                : _t("Vincular a un ticket o a una tarea"),
        open: ({ owner, thread }) => abrirAccion(owner, thread, "action_gts_vincular"),
        sequence: 10,
    }))
    .add("gts-imputar", accionDelPortal({
        condition: ({ owner, thread }) =>
            esDelPortal(owner, thread) &&
            Boolean(thread.gts_puede_vincular) &&
            Boolean(thread.gts_vinculos?.length),
        icon: "fa fa-fw fa-clock-o",
        iconLarge: "fa fa-fw fa-lg fa-clock-o",
        name: _t("Imputar horas"),
        open: ({ owner, thread }) => abrirAccion(owner, thread, "action_gts_imputar"),
        sequence: 11,
    }));

async function abrirAccion(owner, thread, metodo) {
    const accion = await owner.env.services.orm.call("discuss.channel", metodo, [[thread.id]]);
    if (accion) {
        await owner.env.services.action.doAction(accion);
    }
}

// ---------------------------------------------------------------------
// SIN ATENDER NO SE ESCRIBE (David, 04-12-2026): contestó a una clienta
// desde la bandeja de entrada sin cogerla, el mensaje salió y la
// conversación quedó «atendida» sin operador; desde el portal no se podía ni
// coger. Como un correo: se abre y se lee, pero para contestar primero hay
// que quedársela. En el sitio del cuadro de escribir, el botón. Vale en el
// ChatRoom y en la pantalla de conversaciones de siempre.
// ---------------------------------------------------------------------

// SOLO SE ESCRIBE EN LO QUE ES TUYO (David, 09-12-2026): se metió en
// «Con otros operadores» sin darse cuenta y escribió a los clientes de sus
// compañeros. Para contestar, la conversación tiene que ser tuya: en la
// bandeja, con la IA, contestada sin dueño o resuelta, el cuadro se cambia
// por «Atender». En la de un compañero el cuadro se queda, para las notas
// internas, con un aviso encima; el servidor rechaza lo que no sea nota.
function sinAtender(thread) {
    return (
        thread?.model === "discuss.channel" &&
        thread.channel_type === "gateway" &&
        ["esperando", "contestada", "ia", "resuelta"].includes(thread.gts_cola)
    );
}

function deUnCompanero(thread) {
    return (
        thread?.model === "discuss.channel" &&
        thread.channel_type === "gateway" &&
        thread.gts_cola === "asignada" &&
        !esMia(thread)
    );
}

const atenderAntesDeEscribir = {
    /** CUENTA CORTADA (David, 04-12-2026): «tiene que haber un cartel por
     * todos lados». Mientras el portal diga que la cuenta está cortada, no
     * se escribe: lo que se escribiera no saldría. */
    get gtsCortada() {
        const thread = this.thread;
        return (
            thread?.model === "discuss.channel" &&
            thread.channel_type === "gateway" &&
            Boolean(thread.gts_cortada)
        );
    },
    get gtsSinAtender() {
        return sinAtender(this.thread);
    },
    get gtsDeUnCompanero() {
        return deUnCompanero(this.thread);
    },
    async gtsAtender() {
        await cambiarRelevo(this, this.thread, "action_alma_atender");
    },
    async gtsComprobarSaldo() {
        await comprobarSaldo(this);
    },
};

// Rama 18: la conversación abierta en Discuss la pinta `Discuss`
// (mail/core/public_web/discuss.js, plantilla mail.Discuss); `DiscussContent`
// es de la 19.
patch(Discuss.prototype, atenderAntesDeEscribir);
patch(ChatWindow.prototype, atenderAntesDeEscribir);

// ---------------------------------------------------------------------
// EN EL MÓVIL (David, 04-12-2026): Odoo no pinta el lateral sino su menú de
// mensajes, con TODO (avisos internos, reservas, reuniones, chats) y las
// pestañas de abajo. En el ChatRoom solo van las conversaciones de los
// buzones conectados (WhatsApp, Messenger, Instagram), sin pestañas ni
// avisos sueltos. Desde el icono de conversaciones de siempre se ve todo.
//
// RAMA 18 (comprobado en ~/ref/odoo-18.0/addons/mail/static/src):
// - las pestañas son «main» (los buzones de Odoo: pinta la bandeja de
//   entrada en vez de la lista), «chat» y «channel»; no hay «notification»
//   ni `visibleStandaloneMessages` (eso es de la 19);
// - `store.menuThreads` filtra por pestaña con `tabToThreadType`, y una
//   conversación de pasarela («gateway») no cae en NINGUNA: la lista se
//   hace aquí, con el mismo criterio de «se ve» que `menuThreads`
//   (`displayToSelf` o con avisos), y la más reciente arriba;
// - la barra de pestañas no lleva el número de pestañas en la clase: se
//   esconde por CSS cuando no tiene botones (discuss_chatroom.css).
// ---------------------------------------------------------------------

function chatroomEnMovil(menu) {
    return vista.soloChatroom && menu.env.inDiscussApp && menu.ui.isSmall;
}

patch(MessagingMenu.prototype, {
    get threads() {
        if (!chatroomEnMovil(this)) {
            return super.threads;
        }
        return Object.values(this.store.Thread.records)
            .filter(
                (thread) =>
                    thread.channel_type === "gateway" &&
                    (thread.displayToSelf || thread.needactionMessages.length > 0) &&
                    delBuzon(thread)
            )
            .sort(
                (a, b) => compareDatetime(b.lastInterestDt, a.lastInterestDt) || b.id - a.id
            );
    },
    get tabs() {
        return chatroomEnMovil(this) ? [] : super.tabs;
    },
});
