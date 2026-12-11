from odoo import api, fields, models
from odoo.exceptions import UserError

from ..models.project import CERRADA


class GtsChatroomVincular(models.TransientModel):
    _inherit = "gts.chatroom.vincular"

    tipo = fields.Selection(
        selection_add=[("tarea", "A una tarea de un proyecto")],
        ondelete={"tarea": "cascade"},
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
