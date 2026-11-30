import { messageActionsRegistry } from "@mail/core/common/message_actions";
// Primero las acciones de mail_gateway, para poder corregirlas.
import "@mail_gateway/core/common/message_actions.esm";

/**
 * mail_gateway (OCA) registra dos acciones de mensaje cuya condición lee
 * `component.props.thread.model` sin comprobar que haya hilo. Al pintar un
 * mensaje sin hilo revienta con «Cannot read properties of undefined
 * (reading 'model')» y sale el error de OWL en pantalla (visto en la 19, en
 * GTS Racing, 30-11-2026; en OCA/social 18.0 el código es el mismo).
 *
 * Sin hilo no hay nada que vincular ni a quien enviar: las dos se ocultan.
 */
for (const clave of ["link_gateway_to_thread", "send_with_gateway"]) {
    if (messageActionsRegistry.contains(clave)) {
        const accion = messageActionsRegistry.get(clave);
        const original = accion.condition;
        accion.condition = (component) =>
            Boolean(component?.props?.thread) && original(component);
    }
}
