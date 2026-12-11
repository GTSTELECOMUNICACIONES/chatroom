from odoo import models


class GtsChatroomImputar(models.TransientModel):
    _inherit = "gts.chatroom.imputar"

    def _gts_valores_parte(self, registro):
        if registro._name != "project.task":
            return super()._gts_valores_parte(registro)
        return {"task_id": registro.id, "project_id": registro.project_id.id}
