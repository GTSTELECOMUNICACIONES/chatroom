from odoo import api, fields, models
from odoo.exceptions import UserError


class GtsChatroomImputar(models.TransientModel):
    """¿IMPUTAR HORAS? (David, 11-12-2026). Sale al dar por resuelta una
    conversación vinculada, y con el botón «Imputar horas» cuando se quiera.

    LA CIFRA LA PONE QUIEN ATENDIÓ. Odoo no sabe cuánto se trabajó: el
    cliente tarda en contestar y al final se charla de otras cosas que no
    son soporte. La estimación se enseña como referencia y se puede copiar
    con un botón, pero las horas nacen vacías."""

    _name = "gts.chatroom.imputar"
    _description = "Imputar las horas de una conversación del ChatRoom"

    canal_id = fields.Many2one("discuss.channel", required=True, readonly=True)
    vinculo_ids = fields.Many2many(
        "gts.chatroom.vinculo",
        string="Vínculos posibles",
        default=lambda self: self._default_vinculo_ids(),
    )
    vinculo_id = fields.Many2one(
        "gts.chatroom.vinculo",
        string="Imputar a",
        domain="[('id', 'in', vinculo_ids)]",
        compute="_compute_vinculo_id",
        store=True,
        readonly=False,
        required=True,
    )
    fecha = fields.Date(default=fields.Date.context_today, required=True)
    horas = fields.Float(string="Tiempo", help="Horas y minutos (1:30).")
    descripcion = fields.Char(
        string="Qué se hizo",
        compute="_compute_descripcion",
        store=True,
        readonly=False,
        required=True,
    )
    minutos_estimados = fields.Integer(compute="_compute_minutos_estimados")
    estimacion = fields.Char(compute="_compute_minutos_estimados")

    @api.model
    def _default_vinculo_ids(self):
        ids = self.env.context.get("gts_vinculos") or []
        return [(6, 0, self.env["gts.chatroom.vinculo"].browse(ids).exists().ids)]

    @api.depends("vinculo_ids")
    def _compute_vinculo_id(self):
        for asistente in self:
            if asistente.vinculo_id not in asistente.vinculo_ids:
                asistente.vinculo_id = asistente.vinculo_ids[:1]

    @api.depends("canal_id")
    def _compute_descripcion(self):
        for asistente in self:
            asistente.descripcion = self.env._(
                "Atención por WhatsApp: %s", asistente.canal_id.name or ""
            )

    @api.depends("canal_id", "vinculo_id")
    def _compute_minutos_estimados(self):
        for asistente in self:
            canal = asistente.canal_id.sudo()
            minutos = 0
            if canal:
                desde = canal._gts_inicio_de_la_conversacion()
                minutos = canal._gts_minutos_atendidos(desde=desde)
            asistente.minutos_estimados = minutos
            asistente.estimacion = (
                self.env._(
                    "Odoo calcula unos %(m)s minutos de conversación con "
                    "respuesta vuestra hoy, contando solo los ratos seguidos "
                    "(un silencio de más de 15 minutos corta). Es orientativo: "
                    "no sabe si parte de ese rato no fue soporte.",
                    m=minutos,
                )
                if minutos
                else self.env._("No hay conversación con respuesta vuestra que contar.")
            )

    def action_usar_estimacion(self):
        self.ensure_one()
        self.horas = round(self.minutos_estimados / 60, 2)
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "views": [(False, "form")],
            "target": "new",
            "name": self.env._("¿Imputar horas?"),
            "context": self.env.context,
        }

    # ------------------------------------------------------------------

    def _gts_valores_parte(self, registro):
        """Dónde cae el parte, según la ficha. Cada módulo puente añade la
        suya (la tarea, el ticket)."""
        raise UserError(
            self.env._("No se pueden imputar horas a «%s».", registro.display_name)
        )

    def action_imputar(self):
        self.ensure_one()
        if self.horas <= 0:
            raise UserError(
                self.env._(
                    "Pon el tiempo que dedicaste, o pulsa «No imputar». Si te "
                    "vale, «Usar la estimación» lo rellena."
                )
            )
        registro = self.vinculo_id._gts_registro()
        if not registro:
            raise UserError(self.env._("Esa ficha ya no existe."))
        valores = {
            "name": self.descripcion,
            "date": self.fecha,
            "unit_amount": self.horas,
            "user_id": self.env.uid,
            **self._gts_valores_parte(registro),
        }
        if "account.analytic.line" not in self.env:
            raise UserError(self.env._("Este Odoo no tiene partes de horas."))
        # Con los permisos de quien imputa, no con sudo: si no puede apuntar
        # horas en esa ficha, que se lo diga Odoo.
        self.env["account.analytic.line"].create(valores)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "success",
                "message": self.env._("Imputado a %(a)s.", a=registro.display_name),
                "next": {"type": "ir.actions.act_window_close"},
            },
        }
