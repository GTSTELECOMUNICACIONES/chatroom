import re
from datetime import timedelta

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html2plaintext

from odoo.addons.mail.tools.discuss import Store

from .mail_gateway_alma import _digitos, _fecha

RELEVO = [
    ("ia", "La IA"),
    ("humano", "Una persona"),
    ("resuelta", "Resuelta"),
]

# «/nota» al principio del mensaje: nota interna (ver `message_post`).
NOTA = re.compile(r"^\s*/nota\b", re.IGNORECASE)
# Lo mismo dentro del HTML del compositor, con lo que lo separe del texto.
NOTA_EN_HTML = re.compile(r"/nota\b[\s:]*", re.IGNORECASE)

# Meta: fuera de las 24 h desde el último mensaje del cliente, solo plantillas.
VENTANA_WHATSAPP = timedelta(hours=24)

# LA COLA SE DERIVA AQUI, de las piezas que manda el portal. Si el portal
# mandara la etiqueta ya calculada, se perderia lo que el no previo. Y se
# perdia: «humano, sin asignar, ya contestada» -el dueno contesta desde su
# movil antes de que nadie la coja- no cabia en cuatro valores y tuvo el
# buzon mudo un dia entero (Carlos, 19-11-2026). Las cuatro ultimas
# conversaciones archivadas en GTS Racing acabaron asi.
#
# EL ORDEN DE ESTA LISTA ES EL DE LA PANTALLA: con `group_expand` Odoo pinta
# los grupos en el orden en que se definen (`fields_selection.py`,
# `_default_group_expand`), asi que «Esperando» sale siempre arriba, tambien
# cuando esta vacio. Cambiar el orden no toca los datos guardados.
COLA = [
    ("esperando", "Esperando a una persona"),
    ("contestada", "Contestada, sin asignar"),
    ("asignada", "Le atiende un operador"),
    ("ia", "Con la IA"),
    ("resuelta", "Resuelta"),
]

# Minutos en «esperando» antes de crear la actividad, si no hay ajuste.
MINUTOS_AVISO = 5
PARAM_MINUTOS = "gts_chatroom.minutos_aviso"
PARAM_RESPONSABLE = "gts_chatroom.responsable_id"


def _escapar_like(texto):
    """`=ilike` trata `_` y `%` como comodines; un correo puede llevar `_`."""
    return re.sub(r"([\\%_])", r"\\\1", texto or "")


class DiscussChannel(models.Model):
    _inherit = "discuss.channel"

    alma_es = fields.Boolean(
        string="Del portal de Alma",
        compute="_compute_alma_es",
        store=True,
    )
    alma_conversacion_id = fields.Char(
        string="Conversacion en el portal", index=True, readonly=True
    )
    # EL RELEVO MANDA EL PORTAL; ESTO ES UNA COPIA PARA PINTAR. Se cura sola:
    # cada mensaje entrante trae el estado dentro, asi que perder un aviso no
    # la deja mintiendo para siempre. Hueco aceptado: una conversacion sin
    # trafico no se cura, pero es justo la que nadie mira.
    alma_relevo = fields.Selection(RELEVO, string="Relevo", readonly=True)
    alma_asignado_a = fields.Char(string="La atiende", readonly=True)
    alma_espera = fields.Boolean(string="Espera respuesta", readonly=True)
    # Para el aviso de «Resuelta»: no se guarda, se mira al pintar.
    alma_ultimo_cliente = fields.Boolean(compute="_compute_alma_ultimo_cliente")
    alma_motivo_relevo = fields.Char(string="Motivo del relevo", readonly=True)
    # EL BLOQUEO DEL PORTAL (Carlos, 26-11-2026), dentro de `estado`. Solo
    # `motivo_bloqueo == "spam"` esconde la conversación: `bloqueado` a secas
    # también es una baja de marketing de un cliente real, que se sigue
    # viendo y al que se le puede escribir a mano.
    alma_bloqueado = fields.Boolean(string="Bloqueado en el portal", readonly=True)
    alma_motivo_bloqueo = fields.Char(string="Motivo del bloqueo", readonly=True)
    # LA VENTANA DE META en Messenger e Instagram (Carlos, 04-12-2026): la
    # calcula el portal, que sabe desde qué mensaje o acción cuenta y si
    # entró por un anuncio. La IA solo dentro de `ia_hasta`; una persona
    # hasta `humano_hasta`. En WhatsApp no viene y no frena nada.
    alma_ia_hasta = fields.Datetime(string="La IA puede contestar hasta", readonly=True)
    alma_humano_hasta = fields.Datetime(
        string="Una persona puede contestar hasta", readonly=True
    )

    @api.model
    def _gts_rotulos_de_la_cola(self):
        """Los rótulos de la cola en TODOS los idiomas activos. Al actualizar,
        Odoo solo reescribe el en_US y una instancia en español seguiría
        enseñando el viejo («La atiende una persona» → «Le atiende un
        operador», David, 25-11-2026). Lo llama data/rotulos_data.xml en cada
        actualización."""
        opciones = (
            self.env["ir.model.fields.selection"]
            .sudo()
            .search(
                [
                    ("field_id.model", "=", "discuss.channel"),
                    ("field_id.name", "=", "alma_cola"),
                ]
            )
        )
        rotulos = dict(COLA)
        idiomas = ["en_US", *self.env["res.lang"].search([]).mapped("code")]
        for opcion in opciones.filtered(lambda o: o.value in rotulos):
            for idioma in set(idiomas):
                opcion.with_context(lang=idioma).name = rotulos[opcion.value]
        return True

    alma_cola = fields.Selection(
        COLA,
        string="Cola",
        compute="_compute_alma_cola",
        store=True,
        index=True,
        group_expand=True,
    )
    alma_estado_en = fields.Datetime(
        string="Estado a fecha de",
        readonly=True,
        help="Emision del evento que trajo el estado. Uno mas viejo no lo pisa: "
        "los eventos pueden llegar desordenados.",
    )
    alma_esperando_desde = fields.Datetime(string="Esperando desde", readonly=True)
    alma_ultimo_mensaje = fields.Datetime(string="Ultimo mensaje", readonly=True)
    alma_es_mia = fields.Boolean(
        string="La atiendo yo",
        compute="_compute_alma_es_mia",
        search="_search_alma_es_mia",
    )
    # EL AVISO ES UN REGISTRO, NO UNA NOTIFICACION: una notificacion que suena
    # una vez se la pierde quien no estaba delante, que es justo a quien hay
    # que avisar. Una por cada vez que entra en espera; se cierra sola al
    # salir de «esperando».
    alma_actividad_id = fields.Many2one(
        "mail.activity",
        string="Aviso de espera",
        readonly=True,
        copy=False,
        ondelete="set null",
    )

    @api.depends("gateway_id.gateway_type")
    def _compute_alma_es(self):
        for channel in self:
            channel.alma_es = channel.gateway_id.gateway_type == "alma"

    @api.depends("alma_relevo", "alma_asignado_a", "alma_espera")
    def _compute_alma_cola(self):
        for channel in self:
            if channel.alma_relevo != "humano":
                channel.alma_cola = channel.alma_relevo or False
            elif channel.alma_asignado_a:
                channel.alma_cola = "asignada"
            elif channel.alma_espera:
                channel.alma_cola = "esperando"
            else:
                channel.alma_cola = "contestada"

    @api.depends("alma_asignado_a")
    @api.depends_context("uid")
    def _compute_alma_es_mia(self):
        correo = (self._alma_correo(self.env.user) or "").lower()
        for channel in self:
            channel.alma_es_mia = bool(
                correo and (channel.alma_asignado_a or "").lower() == correo
            )

    def _search_alma_es_mia(self, operator, value):
        if operator not in ("in", "not in"):
            return NotImplemented
        correo = _escapar_like(self._alma_correo(self.env.user))
        if (True in value) == (operator == "in"):
            return [("alma_asignado_a", "=ilike", correo)]
        return [
            "|",
            ("alma_asignado_a", "=", False),
            ("alma_asignado_a", "not =ilike", correo),
        ]

    @api.model
    def _alma_correo(self, usuario):
        """Como se identifica a una persona ante el portal: su correo, o el
        usuario de entrada si no tiene. Es lo que viaja en `asignado_a`."""
        return usuario.email or usuario.login

    def _gts_comprobar_correo_unico(self, usuario):
        """EL CORREO ES LA IDENTIDAD DEL OPERADOR: «Para mí» compara con él y
        el portal asigna por él. Dos usuarios con el mismo correo son la misma
        persona para el ChatRoom; pasarle la conversación a uno se la deja
        también al otro (GTS Racing, 26-11-2026: David y José con el correo
        genérico de la empresa). Se para antes de llamar al portal."""
        correo = (self._alma_correo(usuario) or "").strip()
        if not correo:
            return
        otros = (
            self.env["res.users"]
            .sudo()
            .search(
                [
                    ("id", "!=", usuario.id),
                    ("share", "=", False),
                    "|",
                    ("email", "=ilike", correo),
                    ("login", "=ilike", correo),
                ]
            )
        )
        if otros:
            raise UserError(
                self.env._(
                    "%(u)s comparte el correo %(c)s con %(o)s. El ChatRoom "
                    "reconoce a cada operador por su correo, así que no los "
                    "puede distinguir. Pon a cada uno su propio correo en su "
                    "usuario (Ajustes → Usuarios) y vuelve a intentarlo.",
                    u=usuario.name,
                    c=correo,
                    o=", ".join(otros.mapped("name")),
                )
            )

    # ------------------------------------------------------------------
    # La copia del estado
    # ------------------------------------------------------------------

    def _alma_aplicar_estado(self, estado, emitido_en, confirmado=False):
        """Copia las piezas del relevo que manda el portal, si no son mas
        viejas que las que ya hay. Se compara por `emitido_en`, el reloj del
        portal al emitir, nunca por la fecha del mensaje.

        `confirmado`: el cambio lo acaba de aceptar el portal en una llamada
        nuestra. Es lo mas nuevo que se sabe aunque los relojes no casen, asi
        que no se descarta por viejo."""
        self.ensure_one()
        if "cortada" in estado and self.gateway_id:
            self.sudo().gateway_id._alma_aplicar_corte(estado)
        if "bloqueado" in estado and (
            confirmado or not self.alma_estado_en or emitido_en >= self.alma_estado_en
        ):
            bloqueo = {
                "alma_bloqueado": bool(estado.get("bloqueado")),
                "alma_motivo_bloqueo": estado.get("motivo_bloqueo") or False,
            }
            if (self.alma_bloqueado, self.alma_motivo_bloqueo) != tuple(
                bloqueo.values()
            ):
                self.sudo().write(bloqueo)
                self._gts_avisar_cola()
        ventana = estado.get("ventana")
        if isinstance(ventana, dict) and (
            confirmado or not self.alma_estado_en or emitido_en >= self.alma_estado_en
        ):
            hasta = {
                "alma_ia_hasta": ventana.get("ia_hasta")
                and _fecha(ventana["ia_hasta"]),
                "alma_humano_hasta": ventana.get("humano_hasta")
                and _fecha(ventana["humano_hasta"]),
            }
            if (self.alma_ia_hasta, self.alma_humano_hasta) != tuple(hasta.values()):
                self.sudo().write(hasta)
        relevo = estado.get("relevo")
        espera = bool(estado.get("espera"))
        if relevo == "esperando":
            # La forma de la version 0.1 del contrato, por si llega alguna.
            relevo, espera = "humano", True
        if relevo not in dict(RELEVO):
            return
        if self.alma_estado_en and emitido_en < self.alma_estado_en:
            if not confirmado:
                return
            emitido_en = self.alma_estado_en
        antes = self.alma_cola
        valores = {
            "alma_relevo": relevo,
            "alma_espera": espera,
            "alma_motivo_relevo": estado.get("motivo_relevo") or False,
            "alma_estado_en": emitido_en,
        }
        # TRES CASOS (Carlos, 10-12-2026): `asignado_a` con correo = la lleva
        # esa persona; `null` = no la lleva nadie; SIN la clave = el portal no
        # lo ha podido resolver y se conserva lo que había. Un `null` por
        # error le quitó a David una conversación viva. Si deja de estar en
        # manos de una persona, el dueño no sigue.
        if "asignado_a" in estado:
            valores["alma_asignado_a"] = estado.get("asignado_a") or False
        elif relevo != "humano":
            valores["alma_asignado_a"] = False
        self.sudo().write(valores)
        self._gts_avisar_cola()
        # «Esperando desde» se fija al ENTRAR en espera y no se mueve con cada
        # mensaje: la cola se ordena por cuanto lleva esperando.
        if self.alma_cola == "esperando" and antes != "esperando":
            self.sudo().alma_esperando_desde = emitido_en
            self._alma_programar_aviso()
            self._alma_avisar_al_entrar_en_espera()
        elif self.alma_cola != "esperando":
            self.sudo().alma_esperando_desde = False
            self._alma_cerrar_aviso()
        if self.alma_cola == "resuelta" and antes != "resuelta":
            self._gts_cerrar_para_todos()

    def _gts_es_whatsapp(self):
        return (self.sudo().gateway_id.canal_tipo or "whatsapp") == "whatsapp"

    def _gts_whatsapp_hasta(self):
        """LA VENTANA DE 24 H DE WHATSAPP (David, 18-12-2026): José escribió a
        una alumna 25 horas después de su último mensaje, Meta lo rechazó y
        solo vio «Error del portal». En WhatsApp el portal no manda la
        ventana (sí en Messenger e Instagram): se cuenta aquí desde el último
        mensaje del cliente. False si el cliente no ha escrito nunca."""
        self.ensure_one()
        ultimo = (
            self.env["mail.message"]
            .sudo()
            .search(
                [
                    ("model", "=", "discuss.channel"),
                    ("res_id", "=", self.id),
                    ("alma_origen", "=", "contacto"),
                ],
                order="date desc, id desc",
                limit=1,
            )
        )
        return ultimo.date + VENTANA_WHATSAPP if ultimo else False

    def _gts_escribir_hasta(self):
        """(cuenta, hasta): si hay ventana que cuente y hasta cuándo puede
        escribir una persona texto libre. `hasta` False con `cuenta` es que
        ya no puede (el cliente nunca escribió)."""
        self.ensure_one()
        if self._gts_es_whatsapp():
            return True, self._gts_whatsapp_hasta()
        return bool(self.alma_humano_hasta), self.alma_humano_hasta

    def _gts_texto_fuera_de_whatsapp(self):
        hasta = self._gts_whatsapp_hasta()
        if not hasta:
            return self.env._(
                "Este cliente no ha escrito nunca por WhatsApp: solo se le puede "
                "enviar una plantilla aprobada. Use «Enviar plantilla»."
            )
        return self.env._(
            "Han pasado más de 24 horas desde el último mensaje del cliente "
            "(%s): WhatsApp solo deja enviarle una plantilla aprobada. Use "
            "«Enviar plantilla»; en cuanto el cliente conteste, podrá escribirle "
            "con normalidad.",
            fields.Datetime.to_string(
                fields.Datetime.context_timestamp(self, hasta - VENTANA_WHATSAPP)
            )[:16],
        )

    def _alma_ventana_cerrada(self, por, plantilla=False):
        """El motivo para no enviar, o vacío. Mejor frenarlo aquí que mandar
        a Meta algo que va a rechazar (respond.io lo deja fallar)."""
        self.ensure_one()
        ahora = fields.Datetime.now()
        if self._gts_es_whatsapp():
            # Fuera de las 24 h, una plantilla sí sale.
            if plantilla:
                return ""
            hasta = self._gts_whatsapp_hasta()
            if hasta and ahora <= hasta:
                return ""
            return self._gts_texto_fuera_de_whatsapp()
        hasta = self.alma_ia_hasta if por == "ia" else self.alma_humano_hasta
        if not hasta or ahora <= hasta:
            return ""
        if por == "ia":
            return self.env._(
                "Han pasado más de 24 horas desde el último mensaje del cliente: "
                "la IA ya no puede contestar. Puede hacerlo una persona hasta "
                "el %s.",
                (
                    fields.Datetime.to_string(
                        fields.Datetime.context_timestamp(self, self.alma_humano_hasta)
                    )[:16]
                    if self.alma_humano_hasta
                    else "…"
                ),
            )
        return self.env._(
            "Han pasado más de 7 días desde el último mensaje del cliente: Meta "
            "no deja contestar. El cliente tiene que escribir primero."
        )

    # ------------------------------------------------------------------
    # La cola en la pantalla de Chats (David, 26-11-2026)
    # ------------------------------------------------------------------

    def _gts_nombre_asignado(self):
        """El nombre de quien la atiende, no su correo. El portal puede mandar
        en `asignado_a` algo que no es un correo (un id suyo, 10-12-2026, con
        el saludo automático del móvil): eso no se enseña tal cual."""
        self.ensure_one()
        valor = (self.alma_asignado_a or "").strip()
        if not valor:
            return False
        if "@" not in valor:
            return self.env._("otra persona (desde el móvil o el portal)")
        usuario = (
            self.env["res.users"]
            .sudo()
            .search(
                ["|", ("login", "=ilike", valor), ("email", "=ilike", valor)], limit=1
            )
        )
        return usuario.name or valor

    def _gts_datos_cola(self):
        """Lo que necesita el lateral de Chats para poner la conversación en
        su apartado. «Para mí» lo decide el navegador comparando
        `gts_asignado_a` con el correo del usuario (`ir.http`): este mismo
        dato viaja por el bus a todos los miembros y no puede llevar «mía»."""
        self.ensure_one()
        cuenta, hasta = self._gts_escribir_hasta()
        return {
            "id": self.id,
            "gts_cola": self.alma_cola or False,
            "gts_asignado_a": (self.alma_asignado_a or "").lower() or False,
            "gts_asignado_nombre": self._gts_nombre_asignado(),
            "gts_canal_id": self.gateway_id.id or False,
            "gts_buzon_id": self.sudo().gateway_id.gts_buzon_id.id or False,
            "gts_spam": self.alma_motivo_bloqueo == "spam",
            "gts_ventana_cuenta": cuenta,
            "gts_escribir_hasta": hasta and fields.Datetime.to_string(hasta),
            **self.sudo().gateway_id._gts_datos_corte(),
        }

    @api.model
    def gts_buzones(self):
        """Los buzones (canales del portal) para la cabecera de Chats: su
        nombre, el número por el que se atiende y cuántas esperan. Con sudo:
        la pasarela solo la lee un administrador. Si el usuario es miembro de
        alguno, solo esos."""
        if not self.env.user.has_group("mail_gateway.gateway_user"):
            return []
        canales = (
            self.env["mail.gateway"]
            .sudo()
            .search(
                [
                    ("gateway_type", "=", "alma"),
                    ("integrated_webhook_state", "=", "integrated"),
                ],
                order="id",
            )
        )
        mios = canales.filtered(lambda g: self.env.user in g.member_ids)
        esperando = self.env["mail.gateway"]._gts_esperando_por_canal()
        return [
            {
                "id": canal.id,
                "nombre": canal.name or canal.canal_etiqueta,
                "canal": canal.canal_etiqueta,
                "numero": canal.canal_numero or "",
                "esperando": esperando.get(canal.id, 0),
            }
            for canal in (mios or canales)
        ]

    def action_gts_spam(self, spam=True):
        """MARCAR COMO SPAM (David y Carlos, 26-11-2026): la IA del portal
        deja de contestarle y la conversación se va al apartado «Spam».
        `spam: false` va SIEMPRE explícito: el portal marca si no viene.
        Al desmarcar, el portal devuelve el bloqueo que tuviera antes (una
        baja, por ejemplo) en vez de reactivarlo."""
        self.ensure_one()
        if not self.alma_es:
            raise UserError(self.env._("Esta conversación no es del ChatRoom."))
        if not self.env.user.has_group("mail_gateway.gateway_user"):
            raise UserError(
                self.env._("No tiene permiso para atender conversaciones de WhatsApp.")
            )
        self.check_access("write")
        gateway = self.sudo().gateway_id
        Alma = self.env["mail.gateway.alma"]
        try:
            respuesta = Alma._alma_peticion(
                gateway,
                "POST",
                "/api/odoo/spam",
                json={
                    "numero": _digitos(gateway.alma_numero),
                    "a": self.gateway_channel_token,
                    "spam": bool(spam),
                },
            )
        except Exception as error:  # noqa: BLE001 - se explica, no se pierde
            raise UserError(
                self.env._(
                    "No se ha podido hablar con el portal: la conversación sigue "
                    "como estaba.\n\nDetalle: %s",
                    error,
                )
            ) from error
        datos = Alma._alma_json(respuesta)
        if not Alma._alma_ok(respuesta, datos):
            raise UserError(Alma._alma_texto_error(respuesta, datos))
        marcado = bool(datos.get("spam"))
        self.sudo().write(
            {
                "alma_bloqueado": marcado or bool(datos.get("sigue_bloqueado")),
                "alma_motivo_bloqueo": (
                    "spam" if marcado else (datos.get("motivo_bloqueo") or False)
                ),
            }
        )
        self._gts_avisar_cola()
        if marcado:
            texto = self.env._(
                "%s la marca como spam: la IA deja de contestarle.",
                self.env.user.name,
            )
        else:
            texto = self.env._("%s quita la marca de spam.", self.env.user.name)
        self.sudo().with_context(no_gateway_notification=True).message_post(
            body=texto, message_type="notification", subtype_xmlid="mail.mt_note"
        )
        return False

    def action_gts_descartar(self):
        """DESCARTAR UNA CONVERSACIÓN ABIERTA SIN ESCRIBIR (David,
        26-11-2026): «Abrir la conversación» la crea, y si al final no se le
        manda nada se queda en el lateral. Se borra SOLO si está vacía y el
        portal no la conoce todavía; con mensajes, se cierra con «Resuelta»."""
        self.ensure_one()
        if not self.alma_es:
            raise UserError(self.env._("Esta conversación no es del ChatRoom."))
        con_mensajes = (
            self.env["mail.message"]
            .sudo()
            .search_count(
                [
                    ("model", "=", "discuss.channel"),
                    ("res_id", "=", self.id),
                    ("message_type", "=", "comment"),
                ],
                limit=1,
            )
        )
        if con_mensajes or self.alma_conversacion_id:
            raise UserError(
                self.env._(
                    "Esta conversación ya tiene mensajes: no se borra. Ciérrala "
                    "con «Dar por resuelta»."
                )
            )
        self.sudo().unlink()
        return True

    def action_gts_plantilla(self):
        """«Enviar plantilla» del aviso de fuera de las 24 h: el diálogo de
        conversación nueva con este contacto y este canal ya puestos. Se
        llama con `orm.call` desde Chats (como «Pasar a otra persona»)."""
        self.ensure_one()
        canal = self.sudo()
        enlace = (
            self.env["res.partner.gateway.channel"]
            .sudo()
            .search(
                [
                    ("gateway_id", "=", canal.gateway_id.id),
                    ("gateway_token", "=", canal.gateway_channel_token),
                ],
                limit=1,
            )
        )
        accion = self.env["ir.actions.act_window"]._for_xml_id(
            "gts_chatroom.action_chatroom_nueva"
        )
        contexto = {"default_gateway_id": canal.gateway_id.id}
        if enlace.partner_id:
            contexto["default_partner_id"] = enlace.partner_id.id
        else:
            contexto["default_telefono"] = "+" + _digitos(canal.gateway_channel_token)
        accion["context"] = contexto
        return accion

    def action_gts_pasar(self):
        """Abre «Pasar a otra persona». Se llama con `orm.call` desde Chats,
        no como botón: ese camino no pasa por `clean_action`, que es quien
        rellena `views` a partir de `view_mode`, y sin `views` el cliente
        revienta («reading 'map'»)."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Pasar a otra persona"),
            "res_model": "gts.chatroom.pasar",
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "new",
            "context": {"default_canal_id": self.id},
        }

    def _to_store(self, store: Store, fields):
        res = super()._to_store(store, fields)
        for canal in self.filtered("alma_es"):
            store.add_model_values(self._name, canal._gts_datos_cola())
        return res

    def _gts_cerrar_para_todos(self):
        """RESUELTA = CERRADA (David, 26-11-2026): se quita del lateral de
        todos los operadores, como cerrar un chat. No se borra nada: si el
        cliente vuelve a escribir, el mensaje nuevo la vuelve a fijar
        (`is_pinned` compara con `last_interest_dt` del canal) y entra otra
        vez por su cola."""
        ahora = fields.Datetime.now()
        for canal in self.sudo():
            canal.channel_member_ids.filtered("partner_id").write({"unpin_dt": ahora})

    def _gts_avisar_cola(self):
        """La conversación cambia de apartado en el lateral sin recargar."""
        for canal in self.filtered("alma_es"):
            Store(bus_channel=canal).add_model_values(
                canal._name, canal._gts_datos_cola()
            ).bus_send()

    def _get_message_create_valid_field_names(self):
        # Una plantilla se publica como un mensaje más de la conversación
        # (gts.chatroom.nueva): `_send` la manda como plantilla.
        return super()._get_message_create_valid_field_names() | {
            "alma_plantilla_id",
            "alma_parametros",
        }

    def _gts_solo_si_es_mia(self, message_type):
        """LA DE UN COMPAÑERO NO SE CONTESTA (David, 09-12-2026). Escribió
        sin darse cuenta a clientes de «Con otros operadores»: entre
        comerciales, meterse en el cliente de otro es un problema. Para
        escribirle hay que quedársela antes («Quedármela yo»); una nota
        interna sí vale. Solo lo que escribe una persona desde la pantalla:
        lo que publica el propio ChatRoom va con `no_gateway_notification`."""
        if (
            len(self) != 1
            or message_type != "comment"
            or not self.alma_es
            or self.alma_cola != "asignada"
            or self.alma_es_mia
            or self.env.context.get("no_gateway_notification")
            or not self.env.user._is_internal()
        ):
            return
        raise UserError(
            self.env._(
                "Esta conversación la atiende %s. Para escribir al cliente, "
                "quédatela antes con «Quedármela yo». Para avisarle sin que lo "
                "vea el cliente, empieza el mensaje por /nota.",
                self._gts_nombre_asignado(),
            )
        )

    # ------------------------------------------------------------------
    # Notas internas (David, 09-12-2026)
    # ------------------------------------------------------------------

    def message_post(self, *, body="", partner_ids=None, **kwargs):
        """NOTA INTERNA: «/nota texto @Fulano» en una conversación del
        ChatRoom. El cliente no la ve, no sale al portal y no cambia el
        relevo: es pedir ayuda a un compañero sin pasarle la conversación,
        que es como lo hace la competencia (WATI, Trengo, Callbell...).

        Va por aquí y no como comando de Discuss (`discuss.channel_commands`)
        porque un comando recibe el texto plano y pierde las menciones; así
        el compositor manda `partner_ids` como en cualquier mensaje. Un
        mencionado que no está en la conversación entra como miembro: en un
        canal que no es `channel`, Odoo solo avisa a los miembros
        (`_get_allowed_message_partner_ids`)."""
        if (
            len(self) != 1
            or not body
            or not self.alma_es
            or not NOTA.match(html2plaintext(body))
            or not self.env.user._is_internal()
        ):
            self._gts_solo_si_es_mia(kwargs.get("message_type"))
            return super().message_post(body=body, partner_ids=partner_ids, **kwargs)
        resto = NOTA_EN_HTML.sub("", str(body), count=1)
        body = Markup("<p><b>%s</b> · %s</p>%s") % (
            self.env._("🔒 Nota interna"),
            self.env._("el cliente no la ve"),
            Markup(resto) if isinstance(body, Markup) else resto,
        )
        if partner_ids:
            nuevos = (
                self.env["res.partner"]
                .browse(partner_ids)
                .exists()
                .filtered(
                    lambda p: any(u._is_internal() for u in p.user_ids)
                    and p not in self.channel_member_ids.partner_id
                )
            )
            if nuevos:
                self.sudo()._add_members(partners=nuevos)
        for clave in ("message_type", "subtype_xmlid", "subtype_id"):
            kwargs.pop(clave, None)
        return super(
            DiscussChannel, self.with_context(no_gateway_notification=True)
        ).message_post(
            body=body,
            partner_ids=partner_ids,
            message_type="comment",
            subtype_xmlid="mail.mt_note",
            **kwargs,
        )

    # ------------------------------------------------------------------
    # Los botones de la cola
    # ------------------------------------------------------------------

    def action_alma_atender(self):
        """Me la quedo: relevo a una persona, asignada a mi."""
        return self._alma_cambiar_relevo("humano")

    def action_alma_devolver_ia(self):
        return self._alma_cambiar_relevo("ia")

    def action_alma_resolver(self):
        return self._alma_cambiar_relevo("resuelta")

    def _alma_cambiar_relevo(self, relevo, para=None):
        """LA COPIA DE ODOO NUNCA SE ADELANTA AL PORTAL. Primero se le pide el
        cambio al portal; solo si lo acepta se toca la conversacion aqui. Si
        falla, el error sube como UserError, la transaccion se deshace y la
        conversacion se queda como estaba.

        `para`: pasarla a otra persona (David, 26-11-2026). Es el mismo
        relevo «humano» con el correo de esa persona en `asignado_a`; si no es
        miembro de la cuenta en el portal, vuelve «operador_no_es_miembro»."""
        self.ensure_one()
        if not self.alma_es:
            raise UserError(self.env._("Esta conversación no es del portal de Alma."))
        if not self.env.user.has_group("mail_gateway.gateway_user"):
            raise UserError(
                self.env._("No tiene permiso para atender conversaciones de WhatsApp.")
            )
        self.check_access("read")
        # «Resuelta» con el ultimo mensaje del cliente SE AVISA, no se impide
        # (acordado con Carlos, 21-11-2026): puede haberse resuelto por
        # telefono o en persona, y quien pulsa lo sabe. La regla de «nunca se
        # archiva» es para el barrido automatico, donde nadie mira. El aviso
        # es el `confirm` del boton, con `alma_ultimo_cliente`.
        if not self.alma_conversacion_id:
            raise UserError(
                self.env._(
                    "Esta conversación todavía no tiene su identificador del "
                    "portal, así que no se le puede avisar. Espere al siguiente "
                    "mensaje del cliente o pulse «Recuperar del portal» en la "
                    "pasarela."
                )
            )
        usuario = para or self.env.user
        quien = self.env.user
        if relevo == "humano":
            self._gts_comprobar_correo_unico(usuario)
        # La hora de ANTES de llamar: cualquier evento que el portal emita
        # despues de aplicar el cambio sera mas nuevo y pisara a este.
        antes_de_llamar = fields.Datetime.now()
        Alma = self.env["mail.gateway.alma"]
        datos, error = Alma._alma_relevo(self.sudo().gateway_id, self, relevo, usuario)
        estado = datos.get("estado") if isinstance(datos.get("estado"), dict) else {}
        if not estado:
            # El portal no devolvio el estado: se pone el que se le pidio.
            estado = {
                "relevo": relevo,
                "asignado_a": (
                    self._alma_correo(usuario) if relevo == "humano" else None
                ),
                "espera": self.alma_espera if relevo == "humano" else False,
                "motivo_relevo": (
                    self.alma_motivo_relevo if relevo == "humano" else None
                ),
            }
        emitido_en = antes_de_llamar
        if datos.get("emitido_en"):
            try:
                emitido_en = Alma._alma_fecha(datos["emitido_en"])
            except ValueError:
                emitido_en = antes_de_llamar
        self._alma_aplicar_estado(estado, emitido_en, confirmado=True)
        if error:
            # El portal no hizo lo pedido pero dijo como queda: se copia eso y
            # se ensena el motivo, sin deshacer la copia.
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "type": "danger",
                    "sticky": True,
                    "message": error,
                    "next": {"type": "ir.actions.client", "tag": "soft_reload"},
                },
            }
        if relevo == "humano" and usuario != quien:
            texto = self.env._(
                "%(quien)s pasa la conversación a %(a)s.",
                quien=quien.name,
                a=usuario.name,
            )
        elif relevo == "humano":
            texto = self.env._("%s atiende la conversación.", usuario.name)
        elif relevo == "ia":
            texto = self.env._("%s devuelve la conversación a la IA.", usuario.name)
        else:
            texto = self.env._("%s da la conversación por resuelta.", usuario.name)
        # Una linea en la propia conversacion, para que se vea quien la cogio.
        # Tipo «notification»: la pasarela de la OCA no manda esas al cliente.
        self.sudo().with_context(no_gateway_notification=True).message_post(
            body=Markup("<p>%s</p>") % texto,
            author_id=quien.partner_id.id,
            message_type="notification",
            subtype_xmlid="mail.mt_note",
        )
        if relevo == "humano":
            # Coger la conversación es unirse a ella: aparece en «Para mí»
            # aunque no fuera miembro.
            self.sudo()._add_members(users=usuario, post_joined_message=False)
            if self.env.context.get("gts_desde_chats"):
                return False
            return self.action_alma_abrir()
        if self.env.context.get("gts_desde_chats"):
            return False
        return {"type": "ir.actions.client", "tag": "soft_reload"}

    def _compute_alma_ultimo_cliente(self):
        for canal in self:
            canal.alma_ultimo_cliente = bool(
                canal.id and canal.alma_es and canal._alma_ultimo_es_del_cliente()
            )

    def _alma_ultimo_es_del_cliente(self):
        self.ensure_one()
        ultimo = (
            self.env["mail.message"]
            .sudo()
            .search(
                [
                    ("model", "=", "discuss.channel"),
                    ("res_id", "=", self.id),
                    ("message_type", "=", "comment"),
                    # Una nota interna no contesta al cliente.
                    ("subtype_id", "!=", self.env.ref("mail.mt_note").id),
                ],
                order="date desc, id desc",
                limit=1,
            )
        )
        return ultimo.alma_origen == "contacto"

    # ------------------------------------------------------------------
    # El aviso cuando nadie la coge
    # ------------------------------------------------------------------

    @api.model
    def _alma_minutos_aviso(self):
        valor = (
            self.env["ir.config_parameter"].sudo().get_param(PARAM_MINUTOS) or ""
        ).strip()
        try:
            return max(1, int(valor))
        except ValueError:
            return MINUTOS_AVISO

    def _alma_programar_aviso(self):
        """Despierta el cron justo cuando toque, en vez de esperar a su vuelta
        de cada cuarto de hora."""
        cron = self.env.ref(
            "gts_chatroom.ir_cron_alma_avisar_esperas", raise_if_not_found=False
        )
        if not cron:
            return
        minutos = timedelta(minutes=self._alma_minutos_aviso())
        ahora = fields.Datetime.now()
        momentos = [
            max(ahora, (channel.alma_esperando_desde or ahora) + minutos)
            for channel in self
        ]
        cron.sudo()._trigger(momentos)

    def _alma_avisar_al_entrar_en_espera(self):
        """Un aviso emergente a quien atiende, en el momento en que la
        conversacion ENTRA en espera (no en cada evento: eso lo decide quien
        llama). Peticion de David, 21-11-2026: tomo el control y no tuvo
        ninguna senal de que alguien esperaba.

        SIN JAVASCRIPT NUESTRO: `simple_notification` es del bus de Odoo
        (`bus/static/src/simple_notification_service.js`), que lo pinta con
        el servicio de notificaciones. Un fallo en un componente propio de la
        barra superior ya dejo el backend en blanco una vez. El bus envia al
        hacer commit, asi que un reintento por concurrencia no avisa dos
        veces. Sin sonido: Odoo no lo trae para esto sin JS.

        Lo que ya habia se queda: la actividad a los N minutos y el contador
        del menu."""
        self.ensure_one()
        usuarios = self.sudo().gateway_id.member_ids.filtered("active")
        if not usuarios:
            usuarios = self._alma_responsable()
        if not usuarios:
            return
        # El portal manda a veces un CÓDIGO («sin_ia») y no una frase: eso no
        # se le enseña a nadie (David, 03-12-2026). Solo las frases.
        motivo = self.alma_motivo_relevo
        if motivo and re.fullmatch(r"[a-z0-9_]+", motivo):
            motivo = False
        mensaje = (
            self.env._(
                "%(nombre)s espera a una persona: %(motivo)s",
                nombre=self.name,
                motivo=motivo,
            )
            if motivo
            else self.env._("%(nombre)s espera a una persona.", nombre=self.name)
        )
        for usuario in usuarios:
            usuario._bus_send(
                "simple_notification",
                {
                    "type": "warning",
                    "title": self.env._("WhatsApp: alguien espera"),
                    "message": mensaje,
                    "sticky": True,
                },
            )

    def _alma_cerrar_aviso(self):
        for channel in self.filtered("alma_actividad_id"):
            actividad = channel.alma_actividad_id.sudo()
            channel.sudo().alma_actividad_id = False
            if actividad.exists() and actividad.active:
                actividad.action_feedback(
                    feedback=self.env._(
                        "Ya no espera: %s.",
                        dict(
                            self._fields["alma_cola"]._description_selection(self.env)
                        ).get(channel.alma_cola, ""),
                    )
                )

    @api.model
    def _alma_avisar_esperas(self):
        """Cron: una actividad al responsable por cada conversacion que lleva
        mas de N minutos esperando sin que nadie la coja."""
        limite = fields.Datetime.now() - timedelta(minutes=self._alma_minutos_aviso())
        canales = self.sudo().search(
            [
                ("alma_es", "=", True),
                ("alma_cola", "=", "esperando"),
                ("alma_actividad_id", "=", False),
                ("alma_esperando_desde", "<=", limite),
            ]
        )
        if not canales:
            return
        responsable = self._alma_responsable()
        if not responsable:
            return
        tipo = self.env.ref("mail.mail_activity_data_todo", raise_if_not_found=False)
        modelo_contacto = self.env["ir.model"]._get_id("res.partner")
        for canal in canales:
            contacto = canal._get_gateway_partner()
            # La actividad va en el CONTACTO y no en el canal: crearla en un
            # canal intenta suscribir al responsable como seguidor, y
            # discuss.channel lo prohibe con un UserError
            # (`discuss_channel.py`, `_message_subscribe`).
            vals = {
                "user_id": responsable.id,
                "activity_type_id": tipo.id if tipo else False,
                "summary": self.env._("WhatsApp: %s espera a una persona", canal.name),
                "note": Markup(
                    '<p>%s</p><p><a href="/odoo/action-mail.action_discuss'
                    '?active_id=%s">%s</a></p>'
                )
                % (
                    self.env._(
                        "Lleva esperando desde %s y nadie la ha cogido todavía.",
                        fields.Datetime.context_timestamp(
                            self.with_context(tz=responsable.tz or "UTC"),
                            canal.alma_esperando_desde,
                        ).strftime("%d/%m/%Y %H:%M"),
                    ),
                    canal.id,
                    self.env._("Abrir la conversación"),
                ),
                "date_deadline": fields.Date.context_today(self),
            }
            if contacto:
                vals.update({"res_model_id": modelo_contacto, "res_id": contacto.id})
            canal.alma_actividad_id = self.env["mail.activity"].sudo().create(vals)

    @api.model
    def _alma_responsable(self):
        valor = self.env["ir.config_parameter"].sudo().get_param(PARAM_RESPONSABLE)
        responsable = self.env["res.users"]
        if valor:
            try:
                responsable = responsable.sudo().browse(int(valor)).exists()
            except ValueError:
                responsable = self.env["res.users"]
        if not responsable or not responsable.active:
            # Sin responsable puesto, el administrador: un aviso sin nadie a
            # quien le duela no es un aviso.
            responsable = self.env.ref("base.user_admin", raise_if_not_found=False)
        return responsable if responsable and responsable.active else False

    def action_alma_abrir(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_url",
            # En Chats del ChatRoom, no en las conversaciones de Odoo.
            "url": (
                f"/odoo/action-gts_chatroom.action_chatroom_chats?active_id={self.id}"
            ),
            "target": "self",
        }
