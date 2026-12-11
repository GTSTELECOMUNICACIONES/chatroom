from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..models.project import CERRADA


class GtsChatroomVincular(models.TransientModel):
    """VINCULAR LA CONVERSACIÓN (David, 11-12-2026): a una tarea de un
    proyecto aquí; «Alma ChatRoom · Tickets» añade el ticket. Lo ya hablado
    se copia desde `copiar_desde`, y lo que venga después se copia solo."""

    _name = "gts.chatroom.vincular"
    _description = "Vincular una conversación del ChatRoom"

    canal_id = fields.Many2one("discuss.channel", required=True, readonly=True)
    partner_id = fields.Many2one(
        "res.partner",
        string="Contacto",
        compute="_compute_partner_id",
        store=True,
        readonly=False,
        help="El contacto de la conversación. Filtra los proyectos y va en lo "
        "que se cree.",
    )
    cliente_id = fields.Many2one(
        "res.partner", related="partner_id.commercial_partner_id", string="Empresa"
    )
    tipo = fields.Selection(
        [("tarea", "A una tarea de un proyecto")],
        string="Vincular",
        required=True,
        default=lambda self: self._default_tipo(),
    )
    proyecto_id = fields.Many2one(
        "project.project",
        string="Proyecto",
        compute="_compute_proyecto_id",
        store=True,
        readonly=False,
        domain="[('is_template', '=', False)]"
        " + ([('partner_id', 'child_of', cliente_id)]"
        " if cliente_id and not todos_los_proyectos else [])",
    )
    todos_los_proyectos = fields.Boolean(
        string="Proyectos de otros clientes",
        help="Deja elegir cualquier proyecto, no solo los del cliente.",
    )
    tarea_nueva = fields.Boolean(string="Crear una tarea nueva")
    tarea_id = fields.Many2one(
        "project.task",
        string="Tarea",
        domain="[('project_id', '=', proyecto_id), ('is_template', '=', False),"
        f" ('state', 'not in', {list(CERRADA)})]",
    )
    tarea_nombre = fields.Char(
        string="Nombre de la tarea",
        compute="_compute_tarea_nombre",
        store=True,
        readonly=False,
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
        return "tarea"

    @api.model
    def _default_copiar_desde(self):
        canal = self.env["discuss.channel"].browse(
            self.env.context.get("default_canal_id")
        )
        return canal.exists() and canal._gts_inicio_de_la_conversacion() or False

    @api.depends("canal_id")
    def _compute_partner_id(self):
        for asistente in self:
            asistente.partner_id = (
                asistente.canal_id and asistente.canal_id.sudo()._get_gateway_partner()
            )

    @api.depends("cliente_id")
    def _compute_proyecto_id(self):
        """Si el cliente tiene un solo proyecto abierto, ya puesto."""
        for asistente in self:
            proyectos = self.env["project.project"]
            if asistente.cliente_id:
                proyectos = proyectos.search(
                    [
                        ("is_template", "=", False),
                        ("partner_id", "child_of", asistente.cliente_id.id),
                    ],
                    limit=2,
                )
            asistente.proyecto_id = proyectos if len(proyectos) == 1 else False

    @api.depends("partner_id", "canal_id")
    def _compute_tarea_nombre(self):
        for asistente in self:
            asistente.tarea_nombre = self.env._(
                "Atención por WhatsApp: %s",
                asistente.partner_id.name or asistente.canal_id.name or "",
            )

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

    def _gts_registro_tarea(self):
        if not self.proyecto_id:
            raise UserError(self.env._("Elige el proyecto."))
        if not self.tarea_nueva:
            if not self.tarea_id:
                raise UserError(
                    self.env._("Elige la tarea, o marca «Crear una tarea nueva».")
                )
            return self.tarea_id
        if not (self.tarea_nombre or "").strip():
            raise UserError(self.env._("Ponle un nombre a la tarea."))
        return self.env["project.task"].create(
            {
                "name": self.tarea_nombre.strip(),
                "project_id": self.proyecto_id.id,
                "partner_id": self.partner_id.id,
                "user_ids": [(4, self.env.uid)],
            }
        )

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
