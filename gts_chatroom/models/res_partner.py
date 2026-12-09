"""ESCRIBIR A UN CONTACTO QUE NUNCA HA ESCRITO (David, 25-11-2026).

La pasarela de la OCA solo deja «Enviar a pasarela» a un seguidor de la ficha
que tenga canal (`res.partner.gateway.channel`), y ese enlace lo creaba el
ChatRoom al ENTRAR un mensaje. A quien no ha escrito nunca por este número no
se le podía escribir desde su ficha.

- «Enlazar con WhatsApp» crea el enlace con su teléfono en cada pasarela del
  portal y lo hace seguidor de su propia ficha.
- «Enviar plantilla de WhatsApp» abre un comunicado solo para él: fuera de las
  24 horas desde su último mensaje, Meta no deja mandar texto libre, solo una
  plantilla aprobada.
"""

from odoo import api, models
from odoo.exceptions import UserError

from odoo.addons.mail.tools.discuss import Store

from .mail_gateway_alma import _digitos


class ResPartner(models.Model):
    _inherit = "res.partner"

    @api.model
    def get_mention_suggestions_from_channel(self, channel_id, search, limit=8):
        """En una conversación del ChatRoom, @ sugiere también a quien
        atiende su buzón aunque no esté en ella: así una nota interna puede
        llamar a un compañero (`discuss.channel.message_post`), que entra al
        mencionarlo. Odoo de serie solo sugiere a los miembros."""
        resultado = super().get_mention_suggestions_from_channel(
            channel_id, search, limit=limit
        )
        canal = self.env["discuss.channel"].search([("id", "=", channel_id)])
        if not canal.alma_es:
            return resultado
        termino = (search or "").lower()
        operadores = (
            canal.sudo()
            .gateway_id.gts_buzon_id.usuario_ids.filtered(
                lambda u: u.active
                and u.has_group("mail_gateway.gateway_user")
                and termino in (u.name or "").lower()
            )
            .partner_id
            - canal.channel_member_ids.partner_id
        )[:limit]
        if not operadores:
            return resultado
        extra = (
            Store()
            .add(operadores, extra_fields=operadores._get_store_mention_fields())
            .get_result()
        )
        for modelo, filas in extra.items():
            if isinstance(filas, list):
                resultado.setdefault(modelo, []).extend(filas)
        return resultado

    def _gts_pasarelas_alma(self):
        return (
            self.env["mail.gateway"]
            .sudo()
            .search(
                [
                    ("gateway_type", "=", "alma"),
                    ("integrated_webhook_state", "=", "integrated"),
                ]
            )
        )

    def accion_enlazar_whatsapp(self):
        pasarelas = self._gts_pasarelas_alma()
        if not pasarelas:
            raise UserError(
                self.env._("No hay ninguna pasarela del portal de Alma integrada.")
            )
        Enlace = self.env["res.partner.gateway.channel"].sudo()
        enlazados, sin_telefono = 0, []
        for partner in self:
            telefono = _digitos(partner.phone_sanitized)
            if not telefono:
                sin_telefono.append(partner.display_name)
                continue
            for gateway in pasarelas:
                existe = Enlace.search(
                    [
                        ("gateway_id", "=", gateway.id),
                        "|",
                        ("partner_id", "=", partner.id),
                        ("gateway_token", "=", telefono),
                    ],
                    limit=1,
                )
                if not existe:
                    Enlace.create(
                        {
                            "partner_id": partner.id,
                            "gateway_id": gateway.id,
                            "gateway_token": telefono,
                        }
                    )
                    enlazados += 1
            # Para que salga en el selector de «Enviar a pasarela» de su ficha.
            partner.message_subscribe(partner_ids=partner.ids)
        mensaje = self.env._("%s contactos enlazados con WhatsApp.", enlazados)
        if sin_telefono:
            mensaje += " " + self.env._(
                "Sin teléfono válido: %s.", ", ".join(sin_telefono[:10])
            )
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("WhatsApp"),
                "type": "warning" if sin_telefono else "success",
                "message": mensaje,
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    def accion_enviar_plantilla_whatsapp(self):
        nombre = (
            self.env._("WhatsApp a %s", self.display_name)
            if len(self) == 1
            else self.env._("WhatsApp a %s contactos", len(self))
        )
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Enviar plantilla de WhatsApp"),
            "res_model": "gts.chatroom.comunicado",
            "view_mode": "form",
            "target": "current",
            "context": {
                "default_name": nombre,
                "default_partner_ids": [(6, 0, self.ids)],
            },
        }
