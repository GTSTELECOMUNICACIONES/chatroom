import { threadActionsRegistry } from "@mail/core/common/thread_actions";
import { Thread } from "@mail/core/common/thread_model";
import { Record } from "@mail/core/common/record";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";

/**
 * VINCULAR A UN TICKET O A UNA TAREA (David, 11-12-2026): lo hablado se copia
 * a esa ficha y las horas se imputan allí. Va en su propio módulo: el
 * ChatRoom base no sabe nada de esto.
 */

patch(Thread.prototype, {
    setup() {
        super.setup();
        this.gts_vinculos = Record.attr([]);
    },
});

function delChatroom(owner, thread) {
    return (
        thread?.model === "discuss.channel" &&
        thread.channel_type === "gateway" &&
        Boolean(thread.gts_cola) &&
        (!owner.props.chatWindow || owner.props.chatWindow.isOpen)
    );
}

/**
 * Rama 18: el registro llama a `condition(component)` y `open(component)` con
 * el componente de la cabecera (mail/static/src/core/common/thread_actions.js);
 * la 19 pasa `{ owner, thread }`. Igual que `accionDelPortal` del ChatRoom.
 */
function accion18(accion) {
    const contexto = (component) => ({ owner: component, thread: component.thread });
    return {
        ...accion,
        condition: (component) => accion.condition(contexto(component)),
        open: (component) => accion.open(contexto(component)),
    };
}

async function abrirAccion(owner, thread, metodo) {
    const accion = await owner.env.services.orm.call("discuss.channel", metodo, [[thread.id]]);
    if (accion) {
        await owner.env.services.action.doAction(accion);
    }
}

threadActionsRegistry
    .add("gts-vincular", accion18({
        condition: ({ owner, thread }) => delChatroom(owner, thread),
        icon: "fa fa-fw fa-link",
        iconLarge: "fa fa-fw fa-lg fa-link",
        name: ({ thread }) =>
            thread.gts_vinculos?.length
                ? _t(
                      "Vinculada a: %s (cambiar)",
                      thread.gts_vinculos.map((v) => v.nombre).join(", ")
                  )
                : _t("Vincular a un ticket o a una tarea"),
        open: ({ owner, thread }) => abrirAccion(owner, thread, "action_gts_vincular"),
        sequence: 10,
    }))
    .add("gts-imputar", accion18({
        condition: ({ owner, thread }) =>
            delChatroom(owner, thread) && Boolean(thread.gts_vinculos?.length),
        icon: "fa fa-fw fa-clock-o",
        iconLarge: "fa fa-fw fa-lg fa-clock-o",
        name: _t("Imputar horas"),
        open: ({ owner, thread }) => abrirAccion(owner, thread, "action_gts_imputar"),
        sequence: 11,
    }));
