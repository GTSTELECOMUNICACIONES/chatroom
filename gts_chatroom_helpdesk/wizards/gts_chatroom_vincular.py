from odoo import api, fields, models
from odoo.exceptions import UserError


class GtsChatroomVincular(models.TransientModel):
    _inherit = "gts.chatroom.vincular"

    tipo = fields.Selection(
        selection_add=[("ticket", "A un ticket")],
        ondelete={"ticket": "set default"},
    )
    ticket_nuevo = fields.Boolean(
        string="Crear un ticket nuevo",
        compute="_compute_ticket_nuevo",
        store=True,
        readonly=False,
    )
    ticket_id = fields.Many2one(
        "helpdesk.ticket",
        string="Ticket",
        domain="[('fold', '=', False)]"
        " + ([('partner_id', 'child_of', cliente_id)] if cliente_id else [])",
    )
    ticket_nombre = fields.Char(
        string="Asunto", compute="_compute_ticket_nombre", store=True, readonly=False
    )
    equipo_id = fields.Many2one(
        "helpdesk.team",
        string="Equipo",
        default=lambda self: self._default_equipo_id(),
    )

    @api.model
    def _default_tipo(self):
        # Con Tickets instalado, lo normal es un ticket.
        return "ticket"

    @api.model
    def _default_equipo_id(self):
        """El primer equipo con partes de horas en el que estoy; si no, el
        primero con partes de horas."""
        Equipo = self.env["helpdesk.team"]
        return Equipo.search(
            [("use_helpdesk_timesheet", "=", True), ("member_ids", "in", self.env.uid)],
            limit=1,
        ) or Equipo.search([("use_helpdesk_timesheet", "=", True)], limit=1)

    @api.depends("cliente_id")
    def _compute_ticket_nuevo(self):
        """Nuevo, salvo que el cliente ya tenga alguno abierto."""
        for asistente in self:
            asistente.ticket_nuevo = not (
                asistente.cliente_id
                and self.env["helpdesk.ticket"].search_count(
                    [
                        ("fold", "=", False),
                        ("partner_id", "child_of", asistente.cliente_id.id),
                    ],
                    limit=1,
                )
            )

    @api.depends("partner_id", "canal_id")
    def _compute_ticket_nombre(self):
        for asistente in self:
            asistente.ticket_nombre = self.env._(
                "WhatsApp: %s",
                asistente.partner_id.name or asistente.canal_id.name or "",
            )

    def _gts_registro_ticket(self):
        if not self.ticket_nuevo:
            if not self.ticket_id:
                raise UserError(
                    self.env._("Elige el ticket, o marca «Crear un ticket nuevo».")
                )
            return self.ticket_id
        if not self.equipo_id:
            raise UserError(self.env._("Elige el equipo del ticket."))
        if not (self.ticket_nombre or "").strip():
            raise UserError(self.env._("Ponle un asunto al ticket."))
        return self.env["helpdesk.ticket"].create(
            {
                "name": self.ticket_nombre.strip(),
                "team_id": self.equipo_id.id,
                "partner_id": self.partner_id.id,
                "user_id": self.env.uid,
            }
        )
