from odoo import api, fields, models
from odoo.exceptions import UserError

from .discuss_channel import MINUTOS_AVISO, PARAM_MINUTOS, PARAM_RESPONSABLE


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    alma_minutos_aviso = fields.Integer(
        string="Minutos de espera antes de avisar",
        config_parameter=PARAM_MINUTOS,
        default=MINUTOS_AVISO,
    )
    alma_responsable_id = fields.Many2one(
        "res.users",
        string="Responsable de las esperas",
        config_parameter=PARAM_RESPONSABLE,
        domain=[("share", "=", False)],
    )

    # SALDO Y RECARGAS (David, 10-12-2026): el código de recarga a la vista
    # siempre, no solo en la banda roja, y la comprobación a mano.
    gts_codigo_recarga = fields.Char("Código de recarga", compute="_compute_gts_cuenta")
    gts_saldo_texto = fields.Char("Saldo", compute="_compute_gts_cuenta")
    gts_cuenta_cortada = fields.Boolean(compute="_compute_gts_cuenta")
    gts_url_tienda = fields.Char(
        "Tienda para recargar",
        config_parameter="gts_chatroom.url_tienda",
        help="Donde se compran los créditos. Si el servidor de ChatRoom manda la "
        "suya, manda esa.",
    )

    @api.depends("company_id")
    def _compute_gts_cuenta(self):
        pasarela = self.env["mail.gateway"]._gts_pasarelas_alma()[:1]
        datos = pasarela._gts_datos_corte() if pasarela else {}
        for ajustes in self:
            ajustes.gts_codigo_recarga = datos.get("gts_codigo_recarga") or False
            ajustes.gts_saldo_texto = datos.get("gts_saldo_texto") or False
            ajustes.gts_cuenta_cortada = bool(datos.get("gts_cortada"))

    def action_gts_comprobar_saldo(self):
        cuentas = self.env["mail.gateway"].gts_comprobar_cuentas()
        errores = [c["error"] for c in cuentas if c.get("error")]
        if errores:
            raise UserError("\n".join(errores))
        return {"type": "ir.actions.client", "tag": "reload"}
