from datetime import timedelta

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError

# Un silencio más largo que esto separa dos conversaciones distintas con el
# mismo cliente: al vincular se copia solo la última.
HORAS_ENTRE_CONVERSACIONES = 8
# Para la estimación de horas: un silencio más largo corta el tramo. El
# cliente se va a hacer otra cosa y vuelve a la media hora (David,
# 11-12-2026): ese rato no es trabajo.
MINUTOS_DE_TRAMO = 15
# Lo que se cuenta por un tramo de un solo mensaje: leer y contestar.
MINUTOS_MINIMOS = 3


class GtsChatroomVinculo(models.Model):
    """UNA CONVERSACIÓN ATADA A UNA FICHA DE ODOO (David, 11-12-2026): un
    ticket, una tarea de un proyecto. Mientras está activo, cada mensaje de
    la conversación se copia al historial de esa ficha, y las horas de la
    atención se imputan ahí.

    LA COPIA Y NO SOLO EL ENLACE: la ficha guarda todo aunque se borre el
    chat, y sale en sus búsquedas. Se copia como nota interna creando el
    mensaje directamente, sin `message_post`: así no se avisa a los
    seguidores de la ficha, que en un ticket incluyen al cliente, y no se
    le manda por correo lo que acaba de leer por WhatsApp.

    Qué fichas se pueden vincular lo deciden los módulos puente (Tickets,
    Proyectos): este modelo no sabe de ninguna."""

    _name = "gts.chatroom.vinculo"
    _description = "Conversación del ChatRoom vinculada a una ficha"
    _order = "activo desc, desde desc, id desc"
    _rec_name = "nombre"

    canal_id = fields.Many2one(
        "discuss.channel",
        string="Conversación",
        required=True,
        index=True,
        ondelete="cascade",
    )
    res_model = fields.Char(string="Modelo", required=True, index=True)
    res_id = fields.Many2oneReference(
        string="Ficha", model_field="res_model", required=True, index=True
    )
    nombre = fields.Char(compute="_compute_nombre")
    activo = fields.Boolean(
        string="Copiando",
        default=True,
        index=True,
        help="Mientras está activo, los mensajes nuevos se copian a la ficha. "
        "Deja de copiar al dar la conversación por resuelta o al desvincular.",
    )
    desde = fields.Datetime(string="Vinculada el", default=fields.Datetime.now)
    hasta = fields.Datetime(string="Hasta")
    usuario_id = fields.Many2one(
        "res.users", string="Vinculada por", default=lambda self: self.env.user
    )

    @api.depends("res_model", "res_id")
    def _compute_nombre(self):
        for vinculo in self:
            registro = vinculo._gts_registro()
            vinculo.nombre = registro.sudo().display_name if registro else False

    def _gts_registro(self):
        self.ensure_one()
        if not self.res_model or self.res_model not in self.env or not self.res_id:
            return None
        return self.env[self.res_model].browse(self.res_id).exists() or None

    # ------------------------------------------------------------------
    # Vincular, copiar, cerrar
    # ------------------------------------------------------------------

    @api.model
    def _gts_vincular(self, canal, registro, copiar_desde=None):
        """Ata `canal` a `registro` y copia lo hablado desde `copiar_desde`.
        Un vínculo que ya existe se reactiva en vez de duplicarse."""
        canal.ensure_one()
        registro.ensure_one()
        vinculo = self.search(
            [
                ("canal_id", "=", canal.id),
                ("res_model", "=", registro._name),
                ("res_id", "=", registro.id),
            ],
            limit=1,
        )
        if vinculo:
            vinculo.write({"activo": True, "hasta": False})
        else:
            vinculo = self.create(
                {
                    "canal_id": canal.id,
                    "res_model": registro._name,
                    "res_id": registro.id,
                }
            )
        if copiar_desde:
            mensajes = canal._gts_mensajes_de_la_conversacion(desde=copiar_desde)
            vinculo._gts_copiar(mensajes)
        canal._gts_avisar_cola()
        return vinculo

    def _gts_cerrar(self):
        activos = self.filtered("activo")
        activos.write({"activo": False, "hasta": fields.Datetime.now()})
        activos.canal_id._gts_avisar_cola()

    def action_gts_desvincular(self):
        self._gts_cerrar()
        return True

    def action_gts_abrir_ficha(self):
        self.ensure_one()
        registro = self._gts_registro()
        if not registro:
            raise UserError(self.env._("Esa ficha ya no existe."))
        return {
            "type": "ir.actions.act_window",
            "res_model": registro._name,
            "res_id": registro.id,
            "views": [(False, "form")],
            "target": "current",
        }

    def action_gts_abrir_chat(self):
        self.ensure_one()
        return self.canal_id.action_alma_abrir()

    @api.model
    def _gts_accion_lista(self, dominio, titulo):
        """Las conversaciones de una ficha (un ticket, una tarea, un
        proyecto entero), para su botón «WhatsApp»."""
        return {
            "type": "ir.actions.act_window",
            "name": titulo,
            "res_model": self._name,
            "view_mode": "list",
            "views": [
                (self.env.ref("gts_chatroom.gts_chatroom_vinculo_list").id, "list")
            ],
            "domain": dominio,
            "target": "current",
            "context": {"create": False},
        }

    def _gts_copiar(self, mensajes):
        """Copia `mensajes` de la conversación a la ficha de cada vínculo,
        en orden y sin repetir: un mensaje que ya está en esa ficha (por
        este vínculo o por «Vincular mensaje» de la OCA) no se copia otra
        vez."""
        nota = self.env.ref("mail.mt_note")
        Mensaje = self.env["mail.message"].sudo()
        mensajes = mensajes.sudo()
        for vinculo in self:
            registro = vinculo._gts_registro()
            if not registro:
                continue
            ya = Mensaje.search(
                [
                    ("model", "=", registro._name),
                    ("res_id", "=", registro.id),
                    ("gts_copia_de_id", "in", mensajes.ids),
                ]
            ).gts_copia_de_id
            ya |= mensajes.filtered(
                lambda m, r=registro: m.gateway_message_id.model == r._name
                and m.gateway_message_id.res_id == r.id
            )
            pendientes = (mensajes - ya).sorted(lambda m: (m.date, m.id))
            if not pendientes:
                continue
            Mensaje.create(
                [vinculo._gts_valores_copia(m, registro, nota) for m in pendientes]
            )

    def _gts_valores_copia(self, mensaje, registro, nota):
        origen = self.canal_id.sudo().gateway_id.name or self.env._("ChatRoom")
        quien = mensaje.author_id.name or mensaje.author_guest_id.name or ""
        cabecera = Markup('<p class="text-muted small mb-1">%s</p>') % (
            f"{origen} · {quien}" if quien else origen
        )
        return {
            "model": registro._name,
            "res_id": registro.id,
            "body": cabecera + (mensaje.body or Markup()),
            "author_id": mensaje.author_id.id,
            "author_guest_id": mensaje.author_guest_id.id,
            "email_from": mensaje.email_from,
            "date": mensaje.date,
            "message_type": "comment",
            "subtype_id": nota.id,
            # El fichero no se duplica: el mismo adjunto sale en los dos.
            "attachment_ids": [(4, a) for a in mensaje.attachment_ids.ids],
            "gts_copia_de_id": mensaje.id,
        }


class MailMessage(models.Model):
    _inherit = "mail.message"

    # De qué mensaje del ChatRoom es copia este: para no copiar dos veces.
    gts_copia_de_id = fields.Many2one(
        "mail.message", index="btree_not_null", readonly=True, ondelete="set null"
    )


class DiscussChannel(models.Model):
    _inherit = "discuss.channel"

    gts_vinculo_ids = fields.One2many(
        "gts.chatroom.vinculo", "canal_id", string="Vinculada a"
    )

    def _message_post_after_hook(self, message, msg_vals):
        """Cada mensaje nuevo, a las fichas vinculadas. Por aquí pasan los
        dos sentidos: lo que entra del portal y lo que escribe el operador."""
        res = super()._message_post_after_hook(message, msg_vals)
        if (
            len(self) == 1
            and self.channel_type == "gateway"
            and message.message_type == "comment"
        ):
            vinculos = self.sudo().gts_vinculo_ids.filtered("activo")
            if vinculos:
                vinculos._gts_copiar(message)
        return res

    def _gts_mensajes_de_la_conversacion(self, desde=None, hasta=None):
        """Los mensajes de verdad (no los avisos de «X atiende la
        conversación»), en orden. Las notas internas («/nota») van: en la
        ficha también son internas."""
        self.ensure_one()
        dominio = [
            ("model", "=", "discuss.channel"),
            ("res_id", "=", self.id),
            ("message_type", "=", "comment"),
        ]
        if desde:
            dominio.append(("date", ">=", desde))
        if hasta:
            dominio.append(("date", "<=", hasta))
        return self.env["mail.message"].sudo().search(dominio, order="date, id")

    def _gts_inicio_de_la_conversacion(self):
        """Dónde empieza lo que se está hablando ahora: hacia atrás desde el
        último mensaje, hasta un silencio de más de HORAS_ENTRE_CONVERSACIONES.
        Un cliente de hace meses no arrastra todo su historial al ticket."""
        self.ensure_one()
        fechas = self._gts_mensajes_de_la_conversacion().mapped("date")
        if not fechas:
            return fields.Datetime.now()
        corte = timedelta(hours=HORAS_ENTRE_CONVERSACIONES)
        inicio = fechas[-1]
        for fecha in reversed(fechas[:-1]):
            if inicio - fecha > corte:
                break
            inicio = fecha
        return inicio

    def _gts_es_del_equipo(self, mensaje):
        """Escrito por una persona de la empresa: desde Odoo (autor con
        usuario interno, sin origen del portal) o desde el portal o su móvil.
        La IA no cuenta: su rato no es trabajo de nadie."""
        if mensaje.alma_origen:
            return mensaje.alma_origen in ("operador", "movil")
        return any(u._is_internal() for u in mensaje.author_id.user_ids)

    def _gts_minutos_atendidos(self, desde=None, hasta=None):
        """ORIENTATIVO, nunca se imputa solo (David, 11-12-2026): el cliente
        tarda en contestar, y al final se habla de otras cosas que no son
        soporte. Se parte la conversación en tramos (un silencio de más de
        MINUTOS_DE_TRAMO corta) y se suman los tramos donde ha escrito
        alguien del equipo. Las notas internas no cuentan."""
        self.ensure_one()
        nota = self.env.ref("mail.mt_note")
        mensajes = self._gts_mensajes_de_la_conversacion(desde, hasta).filtered(
            lambda m: m.subtype_id != nota
        )
        corte = timedelta(minutes=MINUTOS_DE_TRAMO)
        tramos = []
        for mensaje in mensajes:
            if tramos and mensaje.date - tramos[-1]["fin"] <= corte:
                tramos[-1]["fin"] = mensaje.date
            else:
                tramos.append(
                    {"inicio": mensaje.date, "fin": mensaje.date, "equipo": False}
                )
            tramos[-1]["equipo"] |= self._gts_es_del_equipo(mensaje)
        total = 0
        for tramo in tramos:
            if tramo["equipo"]:
                minutos = (tramo["fin"] - tramo["inicio"]).total_seconds() / 60
                total += max(minutos, MINUTOS_MINIMOS)
        return round(total)

    def _gts_datos_cola(self):
        datos = super()._gts_datos_cola()
        vinculos = self.sudo().gts_vinculo_ids.filtered("activo")
        datos["gts_puede_vincular"] = self._gts_puede_vincular()
        datos["gts_vinculos"] = [
            {"id": v.id, "nombre": v.nombre or ""} for v in vinculos
        ]
        return datos

    @api.model
    def _gts_puede_vincular(self):
        """Hay algún módulo puente instalado (Tickets, Proyectos)."""
        return "gts.chatroom.vincular" in self.env

    def action_gts_vincular(self):
        """El asistente de vincular lo trae el módulo puente."""
        raise UserError(
            self.env._(
                "Para vincular una conversación hace falta el módulo «Alma "
                "ChatRoom · Proyectos» o «Alma ChatRoom · Tickets»."
            )
        )

    def action_gts_imputar(self, vinculos=None):
        raise UserError(
            self.env._(
                "Para imputar horas hace falta el módulo «Alma ChatRoom · "
                "Proyectos» o «Alma ChatRoom · Tickets»."
            )
        )

    def action_alma_resolver(self):
        """AL CERRAR, LAS HORAS (David, 11-12-2026): si estaba vinculada, se
        deja de copiar y se pregunta si se imputan horas a lo vinculado."""
        vinculos = self.sudo().gts_vinculo_ids.filtered("activo")
        resultado = super().action_alma_resolver()
        if vinculos and self.alma_cola == "resuelta" and self._gts_puede_vincular():
            return self.action_gts_imputar(vinculos=vinculos.ids)
        return resultado

    def _alma_aplicar_estado(self, estado, emitido_en, confirmado=False):
        """Resuelta por cualquier camino (el botón, el portal, el barrido
        automático): deja de copiar a las fichas. Si el cliente vuelve a
        escribir de otra cosa, no se mete en el ticket viejo."""
        antes = self.alma_cola
        res = super()._alma_aplicar_estado(estado, emitido_en, confirmado=confirmado)
        if self.alma_cola == "resuelta" and antes != "resuelta":
            self.sudo().gts_vinculo_ids._gts_cerrar()
        return res
