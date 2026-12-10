import { Component, onWillStart, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

/**
 * EL SALDO DEL CHATROOM (David, 10-12-2026): «quiero que lo tengan ahí
 * encima y que den recargar y se acabó», sin entrar en Ajustes. El saldo
 * desglosado, el código de recarga, «Recargar» (copia el código y abre la
 * tienda) y el consumo por día y por mes en barras.
 */
export class GtsChatroomSaldo extends Component {
    static template = "gts_chatroom.Saldo";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.estado = useState({ datos: false, vista: "dia", comprobando: false });
        onWillStart(() => this.cargar(true));
    }

    async cargar(comprobar = false) {
        this.estado.comprobando = comprobar;
        try {
            this.estado.datos = await this.orm.call("mail.gateway", "gts_saldo", [], {
                comprobar,
            });
        } finally {
            this.estado.comprobando = false;
        }
    }

    numero(valor) {
        return typeof valor === "number" ? valor.toLocaleString("es-ES") : "—";
    }

    async recargar(cuenta) {
        if (cuenta.codigo_recarga) {
            try {
                await browser.navigator.clipboard.writeText(cuenta.codigo_recarga);
                this.notification.add(
                    _t("Código %s copiado: pégalo en el pedido de la tienda.", cuenta.codigo_recarga),
                    { type: "info" }
                );
            } catch {
                // Sin permiso de portapapeles: el código sigue a la vista.
            }
        }
        if (!this.estado.datos.url_tienda) {
            this.notification.add(
                _t("Falta la dirección de la tienda: ponla en Ajustes › ChatRoom."),
                { type: "warning" }
            );
            return;
        }
        browser.open(this.estado.datos.url_tienda, "_blank");
    }

    get filas() {
        const consumo = this.estado.datos?.consumo;
        return (consumo && consumo[this.estado.vista]) || [];
    }

    get maximo() {
        return Math.max(1, ...this.filas.map((f) => f.creditos));
    }

    get total() {
        return this.filas.reduce((suma, f) => suma + f.creditos, 0);
    }

    altura(fila) {
        return `height: ${Math.round((fila.creditos / this.maximo) * 100)}%`;
    }

    etiqueta(fecha) {
        if (!fecha) {
            return "";
        }
        const [anio, mes, dia] = fecha.split("-");
        return this.estado.vista === "mes" ? `${mes}/${anio.slice(2)}` : `${dia}/${mes}`;
    }
}

registry.category("actions").add("gts_chatroom.saldo", GtsChatroomSaldo);
