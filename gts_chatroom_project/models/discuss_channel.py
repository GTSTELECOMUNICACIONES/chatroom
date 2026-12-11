from odoo import models


class DiscussChannel(models.Model):
    _inherit = "discuss.channel"

    def action_gts_vincular(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Vincular la conversación"),
            "res_model": "gts.chatroom.vincular",
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "new",
            "context": {"default_canal_id": self.id},
        }

    def action_gts_imputar(self, vinculos=None):
        """`vinculos`: los que se acaban de cerrar al resolver. Sin ellos,
        los activos de la conversación."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("¿Imputar horas?"),
            "res_model": "gts.chatroom.imputar",
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "new",
            "context": {
                "default_canal_id": self.id,
                "gts_vinculos": vinculos or self.gts_vinculo_ids.filtered("activo").ids,
            },
        }
