from markupsafe import Markup

from odoo import api, fields, models


class GtsChatroomVincular(models.TransientModel):
    """VINCULAR LA CONVERSACIÓN (David, 11-12-2026). A qué se puede vincular
    lo añade cada módulo puente con `selection_add` en `tipo` y su
    `_gts_registro_<tipo>`. Lo ya hablado se copia desde `copiar_desde`, y lo
    que venga después se copia solo."""

    _name = "gts.chatroom.vincular"
    _description = "Vincular una conversación del ChatRoom"

    canal_id = fields.Many2one("discuss.channel", required=True, readonly=True)
    partner_id = fields.Many2one(
        "res.partner",
        string="Contacto",
        compute="_compute_partner_id",
        store=True,
        readonly=False,
        help="El contacto de la conversación. Filtra lo que se puede elegir y "
        "va en lo que se cree.",
    )
    cliente_id = fields.Many2one(
        "res.partner", related="partner_id.commercial_partner_id", string="Empresa"
    )
    tipo = fields.Selection(
        [], string="Vincular", required=True, default=lambda self: self._default_tipo()
    )
    copiar_desde = fields.Datetime(
        string="Copiar lo hablado desde",
        default=lambda self: self._default_copiar_desde(),
        help="Los mensajes de la conversación desde esta fecha se copian a la "
        "ficha. Por defecto, desde que empezó lo que se está hablando ahora "
        "(un silencio de más de 8 horas separa conversaciones). Vacío: no se "
        "copia nada de antes, solo lo que venga.",
    )
    dejar_anteriores = fields.Boolean(
        string="Dejar de copiar a lo que ya estaba vinculada",
        help="Si la conversación ya copiaba a otra ficha, deja de hacerlo.",
    )
    vinculos_activos = fields.Char(compute="_compute_vinculos_activos")

    @api.model
    def _default_tipo(self):
        """El ticket si está el módulo de Tickets; si no, lo primero."""
        opciones = [v for v, _ in self._fields["tipo"]._description_selection(self.env)]
        if "ticket" in opciones:
            return "ticket"
        return opciones[0] if opciones else False

    @api.model
    def _default_copiar_desde(self):
        canal = self.env["discuss.channel"].browse(
            self.env.context.get("default_canal_id")
        )
        return canal.exists() and canal._gts_inicio_de_la_conversacion() or False

    @api.depends("canal_id")
    def _compute_partner_id(self):
        for asistente in self:
            # La OCA de la 18 no tiene `_get_gateway_partner` (la de la 19 sí).
            canal = asistente.canal_id.sudo()
            asistente.partner_id = canal and canal._gts_contacto_de_la_pasarela()

    @api.depends("canal_id")
    def _compute_vinculos_activos(self):
        for asistente in self:
            asistente.vinculos_activos = ", ".join(
                asistente.canal_id.sudo()
                .gts_vinculo_ids.filtered("activo")
                .mapped(lambda v: v.nombre or "")
            )

    # ------------------------------------------------------------------

    def _gts_registro(self):
        """La ficha a la que se vincula, según `tipo`. Cada módulo puente
        resuelve el suyo con `_gts_registro_<tipo>`."""
        self.ensure_one()
        return getattr(self, f"_gts_registro_{self.tipo}")()

    def action_vincular(self):
        self.ensure_one()
        registro = self._gts_registro()
        canal = self.canal_id
        if self.dejar_anteriores:
            canal.sudo().gts_vinculo_ids.filtered("activo")._gts_cerrar()
        self.env["gts.chatroom.vinculo"].sudo()._gts_vincular(
            canal, registro, copiar_desde=self.copiar_desde
        )
        # Una línea en la conversación: quién la vinculó y a qué. Tipo
        # «notification»: no sale al cliente ni se copia a la ficha.
        canal.sudo().with_context(no_gateway_notification=True).message_post(
            body=Markup("<p>%s</p>")
            % self.env._(
                "%(quien)s vincula la conversación a %(a)s: lo que se hable se "
                "copia allí.",
                quien=self.env.user.name,
                a=registro.display_name,
            ),
            author_id=self.env.user.partner_id.id,
            message_type="notification",
            subtype_xmlid="mail.mt_note",
        )
        return {"type": "ir.actions.act_window_close"}
