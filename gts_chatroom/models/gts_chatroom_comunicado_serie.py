"""COMUNICADOS QUE SE REPITEN (David, 11-12-2026): «todos los martes a las
17:00, a esta lista, con esta plantilla» (en GTS Racing, avisar de que las
plazas están reservadas). Se pueden pausar.

CADA ENVÍO ES UN COMUNICADO NORMAL, creado por adelantado en «Programado»
(las próximas `por_delante` ediciones). Así una semana concreta se puede
tocar sin tocar las demás (felicitar las Navidades): se abre esa edición y se
cambian SUS datos. El texto fijo de la plantilla no se puede cambiar al
enviar —es lo que aprobó Meta—; lo único que varía en cada envío son los
datos {{n}}, y por eso lo personal va ahí.

Reglas, para que nada salga dos veces ni se pierda un cambio:
- Una edición por día y serie (`edicion_dia`, índice único en el
  comunicado). Si se quita de la programación, ese día queda cubierto y no
  se rehace: así se salta una semana.
- Una edición tocada a mano queda «Cambiada a mano» y la serie ya no la
  rehace ni la pisa. Las que nadie ha tocado se rehacen al cambiar la serie.
- Pausada, no sale nada: las ediciones sin tocar se borran y las tocadas a
  mano esperan (el cron no manda las de una serie que no está activa).
- Las horas se calculan en la zona de la serie (la del usuario o Madrid),
  así que «las 17:00» siguen siendo las 17:00 al cambiar de horario.
"""

from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.base.models.res_partner import _tz_get

from .fechas import ZONA_POR_DEFECTO, fecha_en_espanol
from .gts_chatroom_comunicado import comandos_de_datos, comprobar_datos, pista_y_ejemplo

# Los días, en el orden de `weekday()`.
DIAS_CAMPOS = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
# Lo que, cambiado en la serie, rehace las ediciones que nadie ha tocado.
CAMPOS_QUE_REHACEN = {
    "name",
    "gateway_id",
    "plantilla_id",
    "dato_ids",
    "lista_ids",
    "partner_ids",
    "hora",
    "tz",
    "fecha_inicio",
    "fecha_fin",
    "por_delante",
    *DIAS_CAMPOS,
}
# Hasta dónde se buscan días que cuadren: dos años da para cualquier serie
# semanal, y una sin días o con un «hasta» ya pasado termina antes.
DIAS_A_MIRAR = 731


class GtsChatroomComunicadoSerie(models.Model):
    _name = "gts.chatroom.comunicado.serie"
    _description = "Comunicado de WhatsApp que se repite"
    _inherit = ["mail.thread"]
    _order = "id desc"

    name = fields.Char("Asunto", required=True, tracking=True)
    gateway_id = fields.Many2one(
        "mail.gateway",
        "Pasarela",
        required=True,
        domain=[("gateway_type", "=", "alma")],
        default=lambda self: self.env["mail.gateway"].search(
            [
                ("gateway_type", "=", "alma"),
                ("integrated_webhook_state", "=", "integrated"),
            ],
            limit=1,
        ),
    )
    plantilla_id = fields.Many2one(
        "gts.chatroom.plantilla",
        "Plantilla",
        required=True,
        tracking=True,
        domain="[('gateway_id', '=', gateway_id), ('se_puede_enviar', '=', True)]",
    )
    categoria_texto = fields.Char(related="plantilla_id.categoria_texto")
    variables = fields.Integer(related="plantilla_id.variables_cuerpo")
    ejemplo_texto = fields.Text(related="plantilla_id.ejemplo_texto")
    dato_ids = fields.One2many(
        "gts.chatroom.comunicado.serie.dato",
        "serie_id",
        "Datos de la plantilla",
        copy=True,
    )
    vista_previa = fields.Text("Así llegará", compute="_compute_vista_previa")
    lista_ids = fields.Many2many(
        "gts.chatroom.lista",
        "gts_chatroom_serie_lista_rel",
        "serie_id",
        "lista_id",
        string="Listas",
    )
    partner_ids = fields.Many2many(
        "res.partner",
        "gts_chatroom_serie_partner_rel",
        "serie_id",
        "partner_id",
        string="Además, a estos contactos",
    )
    lunes = fields.Boolean("Lunes")
    martes = fields.Boolean("Martes")
    miercoles = fields.Boolean("Miércoles")
    jueves = fields.Boolean("Jueves")
    viernes = fields.Boolean("Viernes")
    sabado = fields.Boolean("Sábado")
    domingo = fields.Boolean("Domingo")
    hora = fields.Float("A las", default=17.0, required=True)
    tz = fields.Selection(
        _tz_get,
        "Zona horaria",
        required=True,
        default=lambda self: self.env.user.tz or ZONA_POR_DEFECTO,
    )
    fecha_inicio = fields.Date(
        "Desde", required=True, default=lambda self: fields.Date.context_today(self)
    )
    fecha_fin = fields.Date("Hasta", help="Vacío: sin fecha de fin.")
    por_delante = fields.Integer(
        "Envíos preparados por adelantado",
        default=4,
        required=True,
        help="Cuántos de los próximos envíos están ya creados como comunicados "
        "programados. Solo esos se pueden tocar uno a uno antes de su día.",
    )
    state = fields.Selection(
        [("borrador", "Sin activar"), ("activa", "Activa"), ("pausada", "En pausa")],
        "Estado",
        default="borrador",
        required=True,
        tracking=True,
        copy=False,
    )
    activada_por_id = fields.Many2one(
        "res.users", "Activada por", copy=False, readonly=True
    )
    edicion_ids = fields.One2many(
        "gts.chatroom.comunicado", "serie_id", "Envíos", readonly=True
    )
    proximo_envio = fields.Datetime("Próximo envío", compute="_compute_proximo")
    ediciones = fields.Integer("Envíos", compute="_compute_proximo")
    cuando_texto = fields.Char("Cuándo", compute="_compute_cuando_texto")

    @api.constrains("por_delante")
    def _check_por_delante(self):
        for serie in self:
            if not 1 <= serie.por_delante <= 52:
                raise UserError(
                    self.env._("Los envíos preparados por adelantado van de 1 a 52.")
                )

    @api.constrains("hora")
    def _check_hora(self):
        for serie in self:
            if not 0 <= serie.hora < 24:
                raise UserError(self.env._("La hora va de 00:00 a 23:59."))

    @api.depends("plantilla_id.cuerpo", "dato_ids.valor", "dato_ids.posicion")
    def _compute_vista_previa(self):
        for serie in self:
            texto = serie.plantilla_id.cuerpo or ""
            for n, valor in enumerate(serie._lista_parametros(), start=1):
                texto = texto.replace(f"{{{{{n}}}}}", valor)
            serie.vista_previa = texto or False

    @api.depends("edicion_ids.state", "edicion_ids.programado_para")
    def _compute_proximo(self):
        for serie in self:
            programadas = serie.edicion_ids.filtered(
                lambda c: c.state == "programado" and c.programado_para
            )
            serie.proximo_envio = min(
                programadas.mapped("programado_para"), default=False
            )
            serie.ediciones = len(serie.edicion_ids)

    @api.depends(*DIAS_CAMPOS, "hora")
    def _compute_cuando_texto(self):
        nombres = dict(zip(DIAS_CAMPOS, self._dias_en_texto(), strict=True))
        for serie in self:
            dias = [nombres[c] for c in DIAS_CAMPOS if serie[c]]
            serie.cuando_texto = (
                self.env._(
                    "Los %(dias)s a las %(hora)s",
                    dias=", ".join(dias),
                    hora=serie._hora_texto(),
                )
                if dias
                else False
            )

    def _dias_en_texto(self):
        return [
            self.env._("lunes"),
            self.env._("martes"),
            self.env._("miércoles"),
            self.env._("jueves"),
            self.env._("viernes"),
            self.env._("sábados"),
            self.env._("domingos"),
        ]

    def _hora_y_minuto(self):
        self.ensure_one()
        minutos = round((self.hora or 0.0) * 60)
        return min(minutos // 60, 23), minutos % 60

    def _hora_texto(self):
        hora, minuto = self._hora_y_minuto()
        return f"{hora:02d}:{minuto:02d}"

    def _lista_parametros(self):
        self.ensure_one()
        return [(d.valor or "").strip() for d in self.dato_ids.sorted("posicion")]

    @api.onchange("plantilla_id")
    def _onchange_plantilla_datos(self):
        if len(self.dato_ids) != (self.plantilla_id.variables_cuerpo or 0):
            self.dato_ids = comandos_de_datos(self.dato_ids, self.plantilla_id)

    # ------------------------------------------------------------------
    # Guardar
    # ------------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        series = super().create(vals_list)
        series._ajustar_datos()
        return series

    def write(self, vals):
        # El contexto evita que cada casilla tocada rehaga la serie por su
        # cuenta: aquí se rehace una vez, al final.
        res = super(
            GtsChatroomComunicadoSerie, self.with_context(gts_serie_guardando=True)
        ).write(vals)
        if "plantilla_id" in vals:
            self._ajustar_datos()
        if CAMPOS_QUE_REHACEN & set(vals):
            activas = self.filtered(lambda s: s.state == "activa")
            for serie in activas:
                serie._comprobar()
            activas._rehacer()
        return res

    def _ajustar_datos(self):
        """Sin onchange (API, importación): una casilla por dato al guardar."""
        for serie in self:
            if len(serie.dato_ids) != (serie.variables or 0):
                serie.dato_ids = comandos_de_datos(serie.dato_ids, serie.plantilla_id)

    def unlink(self):
        if self.filtered(lambda s: s.state == "activa"):
            raise UserError(self.env._("Pausa la serie antes de borrarla."))
        # Que no se quede nada programado de una serie que ya no existe:
        # sin serie, el cron lo mandaría como un programado suelto.
        programadas = self.edicion_ids.filtered(lambda c: c.state == "programado")
        programadas.filtered(lambda c: not c.personalizada).sudo().unlink()
        programadas.exists().write({"state": "borrador"})
        return super().unlink()

    # ------------------------------------------------------------------
    # Activar y pausar
    # ------------------------------------------------------------------

    def _comprobar(self):
        """Lo mismo que se pide a un comunicado antes de enviarlo, menos los
        destinatarios (las listas cambian; se miran en cada envío)."""
        self.ensure_one()
        if not any(self[c] for c in DIAS_CAMPOS):
            raise UserError(self.env._("Marca al menos un día de la semana."))
        if not self.plantilla_id.se_puede_enviar:
            raise UserError(
                self.plantilla_id.por_que_no
                or self.env._("Esta plantilla no se puede enviar.")
            )
        if not (self.lista_ids or self.partner_ids):
            raise UserError(self.env._("Elige al menos una lista o un contacto."))
        comprobar_datos(self.env, self.plantilla_id, self._lista_parametros())

    def accion_activar(self):
        for serie in self:
            if serie.state == "activa":
                continue
            serie._comprobar()
            serie.write({"state": "activa", "activada_por_id": self.env.uid})
            serie._generar()
            if not serie.edicion_ids.filtered(lambda c: c.state == "programado"):
                raise UserError(
                    self.env._(
                        "Con estos días y fechas no queda ningún envío por "
                        "delante. Revisa «Desde» y «Hasta»."
                    )
                )
        return True

    def accion_pausar(self):
        """No sale nada más. Las ediciones sin tocar se borran (se rehacen al
        reanudar); las cambiadas a mano esperan, para no perder lo escrito."""
        self.write({"state": "pausada"})
        self._borrar_sin_tocar()
        return True

    def accion_ver_envios(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.name,
            "res_model": "gts.chatroom.comunicado",
            "view_mode": "list,form",
            "domain": [("serie_id", "=", self.id)],
            "context": {"create": False},
        }

    # ------------------------------------------------------------------
    # Las ediciones
    # ------------------------------------------------------------------

    def _proximas(self, cuantas, desde):
        """Los próximos `cuantas` envíos después de `desde` (UTC sin zona),
        como pares (día local, hora UTC sin zona)."""
        self.ensure_one()
        dias = {i for i, campo in enumerate(DIAS_CAMPOS) if self[campo]}
        if not dias or cuantas < 1:
            return []
        zona = pytz.timezone(self.tz or ZONA_POR_DEFECTO)
        hora, minuto = self._hora_y_minuto()
        hoy = pytz.utc.localize(desde).astimezone(zona).date()
        dia = max(hoy, self.fecha_inicio or hoy)
        resultado = []
        for _vuelta in range(DIAS_A_MIRAR):
            if self.fecha_fin and dia > self.fecha_fin:
                break
            if dia.weekday() in dias:
                # normalize: una hora que no existe el día del cambio de
                # horario (02:30 de marzo) se corre, no revienta.
                local = zona.normalize(
                    zona.localize(datetime.combine(dia, time(hora, minuto)))
                )
                utc = local.astimezone(pytz.utc).replace(tzinfo=None)
                if utc > desde:
                    resultado.append((dia, utc))
                    if len(resultado) >= cuantas:
                        break
            dia += timedelta(days=1)
        return resultado

    @api.model
    def _generar_todas(self):
        """Del cron: las series activas, con sus próximos envíos creados."""
        self.search([("state", "=", "activa")])._generar()

    def _generar(self):
        Comunicado = self.env["gts.chatroom.comunicado"].with_context(
            gts_desde_serie=True, mail_create_nolog=True, tracking_disable=True
        )
        ahora = fields.Datetime.now()
        for serie in self.filtered(lambda s: s.state == "activa"):
            cubiertos = set(serie.edicion_ids.mapped("edicion_dia"))
            nuevas = []
            for dia, utc in serie._proximas(serie.por_delante, ahora):
                if dia in cubiertos:
                    continue
                nuevas.append(serie._valores_de_la_edicion(dia, utc))
            if nuevas:
                ediciones = Comunicado.create(nuevas)
                ediciones._despertar_cron()

    def _valores_de_la_edicion(self, dia, utc):
        self.ensure_one()
        zona = pytz.timezone(self.tz or ZONA_POR_DEFECTO)
        return {
            "name": f"{self.name} · {fecha_en_espanol(self.env, dia, zona=zona)}",
            "gateway_id": self.gateway_id.id,
            "plantilla_id": self.plantilla_id.id,
            "lista_ids": [(6, 0, self.lista_ids.ids)],
            "partner_ids": [(6, 0, self.partner_ids.ids)],
            "dato_ids": [
                (0, 0, {"posicion": d.posicion, "valor": d.valor})
                for d in self.dato_ids.sorted("posicion")
            ],
            "serie_id": self.id,
            "edicion_dia": dia,
            "programado_para": utc,
            "programado_por_id": (self.activada_por_id or self.env.user).id,
            "state": "programado",
        }

    def _borrar_sin_tocar(self):
        """Las ediciones programadas que nadie ha tocado. sudo: el operador
        no puede borrar comunicados (solo el administrador), y estas las creó
        la serie y no las ha visto nadie."""
        Comunicado = self.env["gts.chatroom.comunicado"]
        candidatas = self.edicion_ids.filtered(
            lambda c: c.state == "programado" and not c.personalizada
        )
        if not candidatas:
            return
        # Con la fila cogida: si el cron la está mandando en este momento,
        # se salta (y su día queda cubierto) en vez de borrar lo que sale.
        Comunicado.flush_model(["state", "personalizada"])
        self.env.cr.execute(
            "SELECT id FROM gts_chatroom_comunicado WHERE id IN %s "
            "AND state = 'programado' AND personalizada IS NOT TRUE "
            "FOR UPDATE SKIP LOCKED",
            [tuple(candidatas.ids)],
        )
        libres = [fila[0] for fila in self.env.cr.fetchall()]
        Comunicado.browse(libres).sudo().unlink()

    def _rehacer(self):
        """Tras cambiar la serie: fuera las ediciones sin tocar y de nuevo
        con lo de ahora. Las cambiadas a mano se quedan como están."""
        self._borrar_sin_tocar()
        self.invalidate_recordset(["edicion_ids"])
        self._generar()


class GtsChatroomComunicadoSerieDato(models.Model):
    _name = "gts.chatroom.comunicado.serie.dato"
    _description = "Dato de la plantilla de un comunicado que se repite"
    _order = "serie_id, posicion"

    serie_id = fields.Many2one(
        "gts.chatroom.comunicado.serie",
        "Serie",
        required=True,
        ondelete="cascade",
        index=True,
    )
    posicion = fields.Integer("Dato", required=True)
    pista = fields.Char("Dónde va", compute="_compute_pista")
    ejemplo = fields.Char("Ejemplo", compute="_compute_pista")
    valor = fields.Char("Texto")

    @api.depends("posicion", "serie_id.plantilla_id.cuerpo")
    def _compute_pista(self):
        for dato in self:
            dato.pista, dato.ejemplo = pista_y_ejemplo(
                self.env, dato.serie_id.plantilla_id, dato.posicion
            )

    def write(self, vals):
        """Una casilla cambiada sin pasar por la serie (por API, por un
        agente) también se comprueba y rehace los envíos sin tocar."""
        res = super().write(vals)
        if "valor" in vals and not self.env.context.get("gts_serie_guardando"):
            activas = self.serie_id.filtered(lambda s: s.state == "activa")
            for serie in activas:
                serie._comprobar()
            activas._rehacer()
        return res
