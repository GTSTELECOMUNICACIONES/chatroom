import { messageActionsRegistry } from "@mail/core/common/message_actions";
// Primero las acciones de mail_gateway, para poder corregirlas.
import "@mail_gateway/core/common/message_actions.esm";

/**
 * mail_gateway (OCA) registra dos acciones de mensaje cuya condición lee
 * `thread.model` sin comprobar que haya hilo. Cuando Odoo pinta las
 * reacciones de un mensaje sin hilo, revienta con «Cannot read properties of
 * undefined (reading 'model')» y sale el error de OWL en pantalla (GTS
 * Racing, 30-11-2026). Sigue igual en OCA/mail 19.0 a esa fecha.
 *
 * Sin hilo no hay nada que vincular ni a quien enviar: las dos se ocultan.
 */
for (const clave of ["link_gateway_to_thread", "send_with_gateway"]) {
    if (messageActionsRegistry.contains(clave)) {
        const accion = messageActionsRegistry.get(clave);
        const original = accion.condition;
        accion.condition = (argumentos) => Boolean(argumentos.thread) && original(argumentos);
    }
}
