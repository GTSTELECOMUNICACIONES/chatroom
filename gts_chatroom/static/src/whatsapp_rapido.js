import { Chatter } from "@mail/chatter/web_portal/chatter";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";

/**
 * EL WHATSAPP EN LA VENTANA PEQUEÑA (David, 15-12-2026): desde una ficha, «que
 * al pinchar abra la última conversación del ChatRoom en la ventana pequeña,
 * no en el ChatRoom grande, para seguir la conversación o para enviar un
 * mensaje nuevo con plantilla».
 *
 * `gts_chatroom.abrir_chat` abre la conversación `params.canal_id` en la
 * ventana de chat de Odoo, sin cambiar de pantalla, y sigue con
 * `params.next` (cerrar el diálogo, o el de la plantilla si hace falta).
 */
async function abrirChat(env, action) {
    const { canal_id, next } = action.params || {};
    if (canal_id) {
        const thread = await env.services["mail.store"].Thread.getOrFetch({
            model: "discuss.channel",
            id: canal_id,
        });
        await thread?.openChatWindow({ focus: true });
    }
    return next;
}

registry.category("actions").add("gts_chatroom.abrir_chat", abrirChat);

/**
 * El botón «Pasarela» del chatter (de la OCA) pasa a ser el WhatsApp del
 * ChatRoom: el compositor de la OCA usa sus propias plantillas, no las
 * aprobadas por Meta, y no respeta la ventana de 24 horas.
 */
patch(Chatter.prototype, {
    setup() {
        super.setup(...arguments);
        this.gtsOrm = useService("orm");
        this.gtsAction = useService("action");
    },
    async gtsWhatsapp() {
        if (!this.props.threadId) {
            const guardado = await this.props.saveRecord?.();
            if (!guardado) {
                return;
            }
        }
        const accion = await this.gtsOrm.call(
            "gts.chatroom.nueva",
            "gts_whatsapp_desde",
            [this.props.threadModel, this.props.threadId]
        );
        await this.gtsAction.doAction(accion);
    },
});
