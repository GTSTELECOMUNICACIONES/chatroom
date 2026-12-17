from odoo import models
from odoo.exceptions import UserError


class GtsChatroomImputar(models.TransientModel):
    _inherit = "gts.chatroom.imputar"

    def _gts_valores_parte(self, registro):
        if registro._name != "helpdesk.ticket":
            return super()._gts_valores_parte(registro)
        # En la OCA un parte de ticket necesita el proyecto del ticket
        # (helpdesk_mgmt_timesheet solo deja elegir tickets con proyecto, y
        # le copia el suyo al parte). Lo pone el equipo con partes de horas
        # al elegirlo, o se pone a mano en el ticket.
        if not registro.project_id:
            raise UserError(
                self.env._(
                    "El ticket «%s» no tiene proyecto: ponle uno, o activa los "
                    "partes de horas con un proyecto por defecto en el equipo "
                    "«%s», para poder imputarle horas.",
                    registro.display_name,
                    registro.team_id.display_name,
                )
            )
        return {"ticket_id": registro.id, "project_id": registro.project_id.id}
