from odoo import fields, models


class HelpdeskTicket(models.Model):
    _inherit = "helpdesk.ticket"

    gts_conversaciones = fields.Integer(
        string="Conversaciones", compute="_compute_gts_conversaciones"
    )

    def _compute_gts_conversaciones(self):
        cuentas = dict(
            self.env["gts.chatroom.vinculo"]
            .sudo()
            ._read_group(
                [("res_model", "=", self._name), ("res_id", "in", self.ids)],
                ["res_id"],
                ["__count"],
            )
        )
        for ticket in self:
            ticket.gts_conversaciones = cuentas.get(ticket.id, 0)

    def action_gts_conversaciones(self):
        self.ensure_one()
        return self.env["gts.chatroom.vinculo"]._gts_accion_lista(
            [("res_model", "=", self._name), ("res_id", "=", self.id)],
            self.env._("Conversaciones de %s", self.display_name),
        )

    def write(self, vals):
        res = super().write(vals)
        if "stage_id" in vals:
            # Ticket cerrado (etapa «cerrada» de la OCA): lo que se hable
            # después no va a él. Si el cliente vuelve con lo mismo, se
            # vincula otra vez.
            cerrados = self.filtered("closed")
            if cerrados:
                self.env["gts.chatroom.vinculo"].sudo().search(
                    [
                        ("res_model", "=", self._name),
                        ("res_id", "in", cerrados.ids),
                        ("activo", "=", True),
                    ]
                )._gts_cerrar()
        return res
