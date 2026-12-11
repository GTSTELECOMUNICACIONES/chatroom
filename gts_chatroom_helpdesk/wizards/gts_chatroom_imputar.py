from odoo import models
from odoo.exceptions import UserError


class GtsChatroomImputar(models.TransientModel):
    _inherit = "gts.chatroom.imputar"

    def _gts_valores_parte(self, registro):
        if registro._name != "helpdesk.ticket":
            return super()._gts_valores_parte(registro)
        # Los partes de un ticket van al proyecto de su equipo
        # (helpdesk_timesheet): sin él, Odoo no los admite.
        if not registro.project_id:
            raise UserError(
                self.env._(
                    "El equipo «%s» no tiene activados los partes de horas: "
                    "actívalos en la configuración del equipo para poder "
                    "imputar a sus tickets.",
                    registro.team_id.display_name,
                )
            )
        return {"helpdesk_ticket_id": registro.id, "project_id": registro.project_id.id}
