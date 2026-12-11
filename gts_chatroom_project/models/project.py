from odoo import api, fields, models

# Estados de tarea que la dan por terminada (project/models/project_task.py,
# CLOSED_STATES).
CERRADA = ("1_done", "1_canceled")


class ProjectTask(models.Model):
    _inherit = "project.task"

    gts_conversaciones = fields.Integer(
        string="Conversaciones", compute="_compute_gts_conversaciones"
    )

    def _compute_gts_conversaciones(self):
        cuentas = dict(
            self.env["gts.chatroom.vinculo"]
            .sudo()
            ._read_group(
                [("res_model", "=", self._name), ("res_id", "in", self.ids)],
                ["res_id"],
                ["__count"],
            )
        )
        for tarea in self:
            tarea.gts_conversaciones = cuentas.get(tarea.id, 0)

    def action_gts_conversaciones(self):
        self.ensure_one()
        return self.env["gts.chatroom.vinculo"]._gts_accion_lista(
            [("res_model", "=", self._name), ("res_id", "=", self.id)],
            self.env._("Conversaciones de %s", self.display_name),
        )

    def write(self, vals):
        res = super().write(vals)
        if "state" in vals and vals["state"] in CERRADA:
            # Tarea terminada: lo que se hable después no va a ella.
            self.env["gts.chatroom.vinculo"].sudo().search(
                [
                    ("res_model", "=", self._name),
                    ("res_id", "in", self.ids),
                    ("activo", "=", True),
                ]
            )._gts_cerrar()
        return res


class ProjectProject(models.Model):
    _inherit = "project.project"

    gts_conversaciones = fields.Integer(
        string="Conversaciones", compute="_compute_gts_conversaciones"
    )

    @api.model
    def _gts_dominio_conversaciones(self, proyectos):
        """Todo lo hablado con el cliente en el proyecto: las conversaciones
        de cualquiera de sus tareas (David, 11-12-2026, como los
        expedientes de COPYE)."""
        tareas = (
            self.env["project.task"]
            .sudo()
            .with_context(active_test=False)
            .search([("project_id", "in", proyectos.ids)])
        )
        return [("res_model", "=", "project.task"), ("res_id", "in", tareas.ids)]

    def _compute_gts_conversaciones(self):
        Vinculo = self.env["gts.chatroom.vinculo"].sudo()
        for proyecto in self:
            proyecto.gts_conversaciones = (
                Vinculo.search_count(self._gts_dominio_conversaciones(proyecto))
                if proyecto.id
                else 0
            )

    def action_gts_conversaciones(self):
        self.ensure_one()
        return self.env["gts.chatroom.vinculo"]._gts_accion_lista(
            self._gts_dominio_conversaciones(self),
            self.env._("Conversaciones de %s", self.display_name),
        )
