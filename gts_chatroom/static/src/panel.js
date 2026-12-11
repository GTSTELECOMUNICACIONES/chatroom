import { Component, onMounted, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

/**
 * EL PANEL DEL CHATROOM, como el de un call center (David, 04-12-2026): lo
 * que espera, lo de cada operador, lo de la IA y lo resuelto hoy, en colores
 * y en vivo. Se refresca solo cada 15 segundos; al pulsar una conversación
 * se abre en Chats.
 */
const CADA_MS = 15000;

export class GtsChatroomPanel extends Component {
    static template = "gts_chatroom.Panel";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.estado = useState({ datos: false, buzon: false, cargando: true });
        onWillStart(() => this.cargar());
        onMounted(() => {
            // Un fallo puntual (el servidor reiniciándose al actualizar) no
            // saca una ventana de error: se reintenta a los 15 segundos.
            this.reloj = browser.setInterval(() => this.cargar().catch(() => {}), CADA_MS);
        });
        onWillUnmount(() => browser.clearInterval(this.reloj));
    }

    async cargar() {
        this.estado.datos = await this.orm.call("discuss.channel", "gts_panel", [], {
            buzon_id: this.estado.buzon || false,
        });
        this.estado.cargando = false;
    }

    async elegir(buzon) {
        this.estado.buzon = buzon;
        await this.cargar();
    }

    abrir(fila) {
        this.action.doAction({
            type: "ir.actions.act_url",
            url: `/odoo/action-gts_chatroom.action_chatroom_chats?active_id=${fila.id}`,
            target: "self",
        });
    }

    /** «3 min», «1 h 20», «2 d». */
    tiempo(minutos) {
        if (minutos < 60) {
            return `${minutos} min`;
        }
        if (minutos < 60 * 24) {
            const resto = minutos % 60;
            return `${Math.floor(minutos / 60)} h${resto ? ` ${resto}` : ""}`;
        }
        return `${Math.floor(minutos / 60 / 24)} d`;
    }

    get hora() {
        const actualizado = this.estado.datos?.actualizado;
        if (!actualizado) {
            return "";
        }
        return new Date(actualizado.replace(" ", "T") + "Z").toLocaleTimeString();
    }
}

registry.category("actions").add("gts_chatroom.panel", GtsChatroomPanel);
