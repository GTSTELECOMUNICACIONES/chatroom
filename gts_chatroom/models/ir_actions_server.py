"""«ENVIAR WHATSAPP (CHATROOM)» EN LAS REGLAS DE AUTOMATIZACIÓN (David,
04-12-2026): al entrar un lead, la plantilla sale sola por WhatsApp, porque el
correo de respuesta se queda en spam en Outlook.

Es un tipo más de acción de servidor, como «Enviar SMS» de Odoo: se elige en
Configuración › Automatización (o en cualquier regla) y se le dice qué
plantilla. Cada ficha se manda por separado; la que no puede salir deja una
nota y no para a las demás (`gts.chatroom.nueva._gts_enviar_solo`).
"""

from odoo import api, fields, models


class IrActionsServer(models.Model):
    _inherit = "ir.actions.server"

    state = fields.Selection(
        selection_add=[("gts_chatroom", "Enviar WhatsApp (ChatRoom)")],
        ondelete={"gts_chatroom": "cascade"},
    )
    gts_plantilla_id = fields.Many2one(
        "gts.chatroom.plantilla",
        "Plantilla de WhatsApp",
        ondelete="set null",
        domain="[('se_puede_enviar', '=', True), '|', ('model_id', '=', False), "
        "('modelo', 'in', [model_name, 'res.partner'])]",
    )

    def _name_depends(self):
        return [*super()._name_depends(), "gts_plantilla_id"]

    def _generate_action_name(self):
        self.ensure_one()
        if self.state == "gts_chatroom" and self.gts_plantilla_id:
            return self.env._("WhatsApp «%s»", self.gts_plantilla_id.name)
        return super()._generate_action_name()

    @api.depends("state")
    def _compute_available_model_ids(self):
        nuestras = self.filtered(lambda a: a.state == "gts_chatroom")
        if nuestras:
            modelos = self.env["ir.model"].search(
                [("is_mail_thread", "=", True), ("transient", "=", False)]
            )
            for accion in nuestras:
                accion.available_model_ids = modelos.ids
        return super(IrActionsServer, self - nuestras)._compute_available_model_ids()

    @api.model
    def _warning_depends(self):
        return [*super()._warning_depends(), "gts_plantilla_id"]

    def _get_warning_messages(self):
        self.ensure_one()
        avisos = super()._get_warning_messages()
        plantilla = self.gts_plantilla_id
        if self.state == "gts_chatroom" and plantilla:
            if not plantilla.se_puede_enviar:
                avisos.append(
                    self.env._("La plantilla «%s» no se puede enviar.", plantilla.name)
                )
            if plantilla.model_id and plantilla.modelo not in (
                self.model_name,
                "res.partner",
            ):
                avisos.append(
                    self.env._(
                        "La plantilla «%(p)s» saca sus datos de otro tipo de "
                        "ficha (%(m)s).",
                        p=plantilla.name,
                        m=plantilla.model_id.name,
                    )
                )
        return avisos

    def _run_action_gts_chatroom_multi(self, eval_context=None):
        if not self.gts_plantilla_id or self._is_recompute():
            return False
        registros = eval_context.get("records") or eval_context.get("record")
        Nueva = self.env["gts.chatroom.nueva"]
        for registro in registros or []:
            Nueva._gts_enviar_solo(self.gts_plantilla_id, registro)
        return False
