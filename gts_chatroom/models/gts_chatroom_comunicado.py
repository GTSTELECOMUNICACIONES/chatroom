"""COMUNICADOS: una plantilla aprobada a una o varias listas (David,
25-11-2026). Sale por `POST /api/odoo/enviar/lote` del portal
(docs/contrato-plantillas-y-comunicados.md).

LO QUE DECIDE EL PORTAL Y NO ODOO, a proposito (Carlos):
- el RITMO: Odoo manda la lista entera en lotes de hasta 300 y el portal
  reparte los envios; dos ritmos que no se conocen acaban pasandose;
- las BAJAS, segun la categoria de la plantilla, y los bloqueados: vuelven
  rechazados en el acto, antes de mandar nada;
- el SALDO, una vez para el lote entero: media lista avisada es peor que
  ninguna.

EL ENVIO VA DESPUES DEL COMMIT, como el de un mensaje (ver el bucle de eco
del 21-11-2026 en el LEEME): si Odoo reintentara la transaccion, un POST
dentro de ella repetiria el comunicado entero, y cada plantilla se paga. El
boton deja el comunicado en «Enviando» y el POST sale una vez, guardado ya.

El seguimiento de cada destinatario son los acuses de siempre, casados por el
`mensaje_id` que devuelve el lote. No hay un contador aparte en el portal: dos
sitios que cuentan lo mismo acaban diciendo cosas distintas.

PROGRAMADOS (David, 11-12-2026, 0.28.0): un comunicado puede quedarse en
«Programado» con su día y hora, y lo manda el cron
`_gts_enviar_programados` por el MISMO camino que el botón: `_lanzar_envio`
lo deja en «Enviando», el cron hace commit y el POST sale en el postcommit,
una vez y ya guardado. Las ediciones de un comunicado que se repite
(gts_chatroom_comunicado_serie.py) son comunicados programados normales.
"""

import logging
import re
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

from .fechas import fecha_en_espanol, zona_horaria
from .gts_chatroom_plantilla import CATEGORIAS
from .mail_gateway_alma import _digitos

_logger = logging.getLogger(__name__)

# El tope del portal por peticion (Carlos: 300 s de funcion, 0,41 s por envio).
POR_LOTE = 300
# El lote valida cientos de contactos antes de contestar: mas que un mensaje.
TIMEOUT_LOTE = 60
# UN PROGRAMADO NO SALE CON RETRASO (11-12-2026). Si Odoo estuvo parado y el
# cron lo ve mucho después de su hora, «las plazas del martes están
# reservadas» el miércoles hace más daño que no mandarlo: se queda en «No
# salió» con el motivo, y una persona decide.
RETRASO_MAXIMO = timedelta(hours=2)
# Lo que, cambiado a mano, hace que una edición de una serie sea «suya» y la
# serie ya no la rehaga (ver gts_chatroom_comunicado_serie.py).
CAMPOS_DE_LA_EDICION = {
    "name",
    "plantilla_id",
    "dato_ids",
    "lista_ids",
    "partner_ids",
    "programado_para",
    "gateway_id",
}


def comprobar_datos(env, plantilla, valores):
    """Lo que Meta acepta en los datos de una plantilla: todos rellenos, en
    una línea, sin tabuladores ni más de cuatro espacios seguidos. Lo usan
    el comunicado y el que se repite, al guardar y antes de enviar."""
    total = plantilla.variables_cuerpo or 0
    if len(valores) != total or not all(valores):
        raise UserError(
            env._(
                "La plantilla %(p)s necesita %(n)s datos y falta alguno por "
                "rellenar.",
                p=plantilla.name,
                n=total,
            )
        )
    for valor in valores:
        # Meta rechaza un dato con tabuladores o con mas de 4 espacios
        # seguidos, igual que con saltos de linea.
        if "\t" in valor or "\n" in valor or re.search(r" {5,}", valor):
            raise UserError(
                env._(
                    "El dato «%s» lleva saltos de línea, tabuladores o más de "
                    "cuatro espacios seguidos: WhatsApp no lo acepta.",
                    valor,
                )
            )


def comandos_de_datos(datos, plantilla):
    """Los comandos para dejar una casilla por dato de la plantilla,
    guardando lo ya escrito en la misma posición. `datos` son las casillas
    que hay (de un comunicado o de uno que se repite)."""
    escritos = {d.posicion: d.valor for d in datos}
    comandos = [(5, 0, 0)]
    for posicion in range(1, (plantilla.variables_cuerpo or 0) + 1):
        comandos.append(
            (0, 0, {"posicion": posicion, "valor": escritos.get(posicion) or ""})
        )
    return comandos


def _recorte(texto, largo, final=False):
    """Un trozo de frase por palabras enteras: el final o el principio."""
    if len(texto) <= largo:
        return texto
    if final:
        return "…" + texto[-largo:].split(" ", 1)[-1]
    return texto[:largo].rsplit(" ", 1)[0] + "…"


def pista_y_ejemplo(env, plantilla, posicion):
    """Lo que rodea al dato en la plantilla, para saber qué escribir:
    «…para este fin de semana: [1] … Apuntaos con tiempo…», y el ejemplo que
    vio Meta para ese dato, si el portal lo separó. Las líneas que son solo
    otro dato se saltan: no dicen nada. Lo usan el comunicado y la
    conversación nueva."""
    solo_dato = re.compile(r"^\{\{\d+\}\}$")
    marca = f"{{{{{posicion}}}}}"
    lineas = [
        linea.strip()
        for linea in (plantilla.cuerpo or "").splitlines()
        if linea.strip()
    ]
    pista = ""
    for i, linea in enumerate(lineas):
        if marca not in linea:
            continue
        if not solo_dato.match(linea):
            pista = linea.replace(marca, f"[{posicion}]")
            break
        antes = next((x for x in reversed(lineas[:i]) if not solo_dato.match(x)), "")
        despues = next((x for x in lineas[i + 1 :] if not solo_dato.match(x)), "")
        orden = sum(1 for x in lineas[:i] if solo_dato.match(x)) + 1
        pista = env._(
            "%(orden)sº bloque suelto después de «%(antes)s», antes de «%(despues)s»",
            orden=orden,
            antes=_recorte(antes, 60, final=True),
            despues=_recorte(despues, 45),
        )
        break
    ejemplos = plantilla.ejemplos or {}
    ejemplo = (
        str(ejemplos.get(str(posicion)) or "") if isinstance(ejemplos, dict) else ""
    )
    return pista[:200], ejemplo or False


ESTADOS_DESTINATARIO = [
    ("pendiente", "Pendiente"),
    ("sin_telefono", "Sin teléfono válido"),
    ("rechazado", "Rechazado por el portal"),
    ("en_cola", "En cola"),
    ("salio", "Salió"),
    ("entregado", "Entregado"),
    ("leido", "Leído"),
    ("fallido", "Falló"),
]
# El orden en que avanza un envio; «fallido» va aparte.
AVANCE = ["en_cola", "salio", "entregado", "leido"]


class GtsChatroomComunicado(models.Model):
    _name = "gts.chatroom.comunicado"
    _description = "Comunicado de WhatsApp"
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
    es_marketing = fields.Boolean(compute="_compute_es_marketing")
    variables = fields.Integer(related="plantilla_id.variables_cuerpo")
    ejemplo_texto = fields.Text(related="plantilla_id.ejemplo_texto")
    # UNA CASILLA POR DATO (David, 25-11-2026): un texto con «uno por línea»
    # no era cómodo. Salen solas al elegir la plantilla, con la frase en la
    # que va cada una. `parametros` queda solo para los borradores de antes.
    dato_ids = fields.One2many(
        "gts.chatroom.comunicado.dato",
        "comunicado_id",
        "Datos de la plantilla",
        copy=True,
    )
    parametros = fields.Text("Datos (versión anterior)")
    vista_previa = fields.Text("Así llegará", compute="_compute_vista_previa")
    lista_ids = fields.Many2many(
        "gts.chatroom.lista",
        "gts_chatroom_comunicado_lista_rel",
        "comunicado_id",
        "lista_id",
        string="Listas",
    )
    partner_ids = fields.Many2many(
        "res.partner",
        "gts_chatroom_comunicado_partner_rel",
        "comunicado_id",
        "partner_id",
        string="Además, a estos contactos",
    )
    destinatario_ids = fields.One2many(
        "gts.chatroom.comunicado.destinatario", "comunicado_id", "Destinatarios"
    )
    state = fields.Selection(
        [
            ("borrador", "Borrador"),
            ("programado", "Programado"),
            ("enviando", "Enviando"),
            ("enviado", "Enviado"),
            ("error", "No salió"),
        ],
        "Estado",
        default="borrador",
        required=True,
        tracking=True,
        copy=False,
    )
    error = fields.Text("Por qué no salió", copy=False)
    # PROGRAMAR (David, 11-12-2026). En la pantalla sale en la hora del
    # usuario, como cualquier Datetime de Odoo; en la base, en UTC.
    programado_para = fields.Datetime(
        "Se envía el",
        copy=False,
        tracking=True,
        help="Día y hora a los que sale solo. Hasta entonces se puede cambiar "
        "todo; «Quitar de la programación» lo devuelve a borrador.",
    )
    programado_por_id = fields.Many2one(
        "res.users", "Programado por", copy=False, readonly=True
    )
    # Las ediciones de un comunicado que se repite. `edicion_dia` es el día
    # (local) que le tocaba en la serie: aunque se cambie su hora o se quite
    # de la programación, ese día ya está cubierto y la serie no lo rehace.
    serie_id = fields.Many2one(
        "gts.chatroom.comunicado.serie",
        "Se repite con",
        copy=False,
        readonly=True,
        ondelete="set null",
        index=True,
    )
    edicion_dia = fields.Date("Edición del día", copy=False, readonly=True)
    personalizada = fields.Boolean(
        "Cambiada a mano",
        copy=False,
        readonly=True,
        help="Se ha cambiado algo solo en este envío. Los cambios de la serie "
        "ya no le llegan.",
    )
    enviado_el = fields.Datetime("Enviado el", copy=False, readonly=True)
    enviado_por_id = fields.Many2one(
        "res.users", "Enviado por", copy=False, readonly=True
    )
    total = fields.Integer("Destinatarios", compute="_compute_cuentas")
    aceptados = fields.Integer("Aceptados", compute="_compute_cuentas")
    rechazados = fields.Integer("Rechazados", compute="_compute_cuentas")
    entregados = fields.Integer("Entregados", compute="_compute_cuentas")
    leidos = fields.Integer("Leídos", compute="_compute_cuentas")
    fallidos = fields.Integer("Fallidos", compute="_compute_cuentas")

    # Una edición por día y serie: si el cron y una persona que guarda la
    # serie generan a la vez, el segundo falla en vez de duplicar el envío.
    _edicion_unica = models.UniqueIndex(
        "(serie_id, edicion_dia) WHERE serie_id IS NOT NULL",
        "Ese día ya tiene su envío en la serie.",
    )

    @api.constrains("state", "programado_para")
    def _check_programado_para(self):
        for comunicado in self:
            if comunicado.state == "programado" and not comunicado.programado_para:
                raise UserError(
                    self.env._("Un comunicado programado necesita día y hora.")
                )

    @api.depends("plantilla_id.categoria")
    def _compute_es_marketing(self):
        for comunicado in self:
            comunicado.es_marketing = comunicado.plantilla_id.categoria == "MARKETING"

    def _lista_parametros(self):
        self.ensure_one()
        return [(d.valor or "").strip() for d in self.dato_ids.sorted("posicion")]

    def _datos_para(self, plantilla):
        """Los comandos para dejar una casilla por dato de la plantilla,
        guardando lo ya escrito en la misma posición."""
        return comandos_de_datos(self.dato_ids, plantilla)

    @api.onchange("plantilla_id")
    def _onchange_plantilla_datos(self):
        if len(self.dato_ids) != (self.plantilla_id.variables_cuerpo or 0):
            self.dato_ids = self._datos_para(self.plantilla_id)

    @api.depends("plantilla_id.cuerpo", "dato_ids.valor", "dato_ids.posicion")
    def _compute_vista_previa(self):
        for comunicado in self:
            texto = comunicado.plantilla_id.cuerpo or ""
            for n, valor in enumerate(comunicado._lista_parametros(), start=1):
                texto = texto.replace(f"{{{{{n}}}}}", valor)
            comunicado.vista_previa = texto or False

    @api.depends("destinatario_ids.estado")
    def _compute_cuentas(self):
        for comunicado in self:
            estados = comunicado.destinatario_ids.mapped("estado")
            comunicado.total = len(estados)
            comunicado.rechazados = sum(
                e in ("rechazado", "sin_telefono") for e in estados
            )
            comunicado.aceptados = sum(e in AVANCE or e == "fallido" for e in estados)
            comunicado.entregados = sum(e in ("entregado", "leido") for e in estados)
            comunicado.leidos = estados.count("leido")
            comunicado.fallidos = estados.count("fallido")

    # ------------------------------------------------------------------
    # Preparar: solo al guardar y al enviar (David quitó el botón)
    # ------------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        comunicados = super().create(vals_list)
        comunicados._ajustar_datos()
        comunicados.accion_preparar()
        return comunicados

    def write(self, vals):
        res = super().write(vals)
        if "plantilla_id" in vals:
            self._ajustar_datos()
        if {"lista_ids", "partner_ids"} & set(vals):
            self.filtered(
                lambda c: c.state in ("borrador", "programado")
            ).accion_preparar()
        if CAMPOS_DE_LA_EDICION & set(vals):
            programados = self.filtered(lambda c: c.state == "programado")
            # Lo programado se comprueba AL GUARDAR, no a su hora: un dato
            # vacío descubierto por el cron es un envío que no sale sin
            # nadie delante.
            for comunicado in programados:
                comunicado._comprobar_parametros()
                if (
                    "programado_para" in vals
                    and comunicado.programado_para <= fields.Datetime.now()
                ):
                    raise UserError(
                        self.env._(
                            "Esa hora ya ha pasado. Para mandarlo ya, pulsa "
                            "«Enviar ahora»."
                        )
                    )
            if "programado_para" in vals:
                programados._despertar_cron()
            if not self.env.context.get("gts_desde_serie"):
                # Tocada a mano: la serie ya no la rehace ni la pisa.
                self.filtered(
                    lambda c: c.serie_id and not c.personalizada
                ).personalizada = True
        return res

    def _ajustar_datos(self):
        """Por API o importación no hay onchange: las casillas se ajustan al
        guardar."""
        for comunicado in self.filtered(
            lambda c: c.state in ("borrador", "programado")
        ):
            if len(comunicado.dato_ids) != (comunicado.variables or 0):
                comunicado.dato_ids = comunicado._datos_para(comunicado.plantilla_id)

    def _comprobar_parametros(self):
        self.ensure_one()
        comprobar_datos(self.env, self.plantilla_id, self._lista_parametros())

    def accion_preparar(self):
        """Rehace la lista de destinatarios desde las listas y los contactos
        sueltos. Un mismo teléfono va una sola vez."""
        for comunicado in self:
            if comunicado.state not in ("borrador", "programado"):
                raise UserError(
                    self.env._("Un comunicado enviado ya no se prepara de nuevo.")
                )
            comunicado.destinatario_ids.unlink()
            vistos = set()
            lineas = []
            for partner in comunicado.lista_ids.miembro_ids | comunicado.partner_ids:
                telefono = _digitos(partner.phone_sanitized)
                if telefono and telefono in vistos:
                    continue
                vistos.add(telefono)
                lineas.append(
                    {
                        "comunicado_id": comunicado.id,
                        "partner_id": partner.id,
                        "telefono": telefono or False,
                        "estado": "pendiente" if telefono else "sin_telefono",
                    }
                )
            self.env["gts.chatroom.comunicado.destinatario"].create(lineas)
        return True

    # ------------------------------------------------------------------
    # Enviar
    # ------------------------------------------------------------------

    def accion_enviar(self):
        """El botón «Enviar» (y «Enviar ahora» de uno programado)."""
        self.ensure_one()
        if self.state not in ("borrador", "programado"):
            raise UserError(self.env._("Este comunicado ya se ha enviado."))
        self._comprobar_antes_de_enviar()
        self._lanzar_envio(self.env.uid)
        return True

    def _comprobar_antes_de_enviar(self):
        """Todo lo que tiene que cumplirse para mandar, también lo que puede
        haber cambiado desde que se programó (la plantilla, la pasarela,
        quién está en las listas). Rehace los destinatarios."""
        self.ensure_one()
        if not self.plantilla_id.se_puede_enviar:
            raise UserError(
                self.plantilla_id.por_que_no
                or self.env._("Esta plantilla no se puede enviar.")
            )
        if self.gateway_id.integrated_webhook_state != "integrated":
            raise UserError(self.env._("La pasarela no está integrada."))
        self._comprobar_parametros()
        # Siempre de nuevo: las listas son dinámicas y quien está hoy puede
        # no ser quien estaba al guardar.
        self.accion_preparar()
        if not self.destinatario_ids.filtered(lambda d: d.estado == "pendiente"):
            raise UserError(self.env._("Ningún destinatario tiene un teléfono válido."))

    def _lanzar_envio(self, enviado_por):
        """«Enviando» ahora y el POST después del commit. `enviado_por` es
        quien pulsó, o quien lo programó si lo manda el cron."""
        self.ensure_one()
        self.write(
            {
                "state": "enviando",
                "error": False,
                "enviado_el": fields.Datetime.now(),
                "enviado_por_id": enviado_por,
            }
        )
        comunicado_id = self.id
        registro = self.env.registry
        uid = self.env.uid

        @self.env.cr.postcommit.add
        def _enviar_tras_commit():
            with registro.cursor() as cr:
                env = api.Environment(cr, uid, {})
                env["gts.chatroom.comunicado"].browse(comunicado_id)._enviar_lotes()

    def _enviar_lotes(self):
        """Ya guardado: un POST por cada 300. Si el primero se rechaza entero
        (saldo, cuenta cortada) no sale nada y se dice por qué."""
        self.ensure_one()
        Alma = self.env["mail.gateway.alma"]
        pendientes = self.destinatario_ids.filtered(lambda d: d.estado == "pendiente")
        parametros = self._lista_parametros()
        errores = []
        for inicio in range(0, len(pendientes), POR_LOTE):
            trozo = pendientes[inicio : inicio + POR_LOTE]
            cuerpo = {
                "numero": _digitos(self.gateway_id.alma_numero),
                "plantilla": {"id": self.plantilla_id.alma_id},
                "destinatarios": [
                    {"a": d.telefono, "parametros": parametros} for d in trozo
                ],
            }
            try:
                respuesta = Alma._alma_peticion(
                    self.gateway_id,
                    "POST",
                    "/api/odoo/enviar/lote",
                    json=cuerpo,
                    headers={"Idempotency-Key": f"comunicado-{self.id}-{inicio}"},
                    timeout=TIMEOUT_LOTE,
                )
            except Exception as error:  # noqa: BLE001 - se ensena, no se pierde
                _logger.exception("ChatRoom: el lote del comunicado %s", self.id)
                errores.append(str(error))
                break
            datos = Alma._alma_json(respuesta)
            if not Alma._alma_ok(respuesta, datos):
                errores.append(Alma._alma_texto_error(respuesta, datos))
                break
            self._guardar_respuesta(trozo, datos)
        vals = {"state": "enviado" if not errores else "error"}
        if errores:
            vals["error"] = "\n".join(errores)
            if self.destinatario_ids.filtered(lambda d: d.estado in AVANCE):
                # Salio una parte: se dice, no se esconde detras de «error».
                vals["error"] += "\n\n" + self.env._(
                    "Una parte sí salió: mira los destinatarios."
                )
        self.write(vals)

    def _guardar_respuesta(self, trozo, datos):
        por_telefono = {d.telefono: d for d in trozo}
        Alma = self.env["mail.gateway.alma"]
        for aceptado in datos.get("aceptados") or []:
            linea = por_telefono.get(_digitos(aceptado.get("a")))
            if linea:
                linea.write(
                    {
                        "estado": "en_cola",
                        "mensaje_id": str(aceptado.get("mensaje_id") or "") or False,
                    }
                )
        for rechazado in datos.get("rechazados") or []:
            linea = por_telefono.get(_digitos(rechazado.get("a")))
            if linea:
                linea.write(
                    {
                        "estado": "rechazado",
                        "motivo": rechazado.get("alma_motivo") or False,
                        "motivo_texto": Alma._alma_texto_motivo(
                            rechazado.get("alma_motivo"), rechazado.get("error")
                        ),
                    }
                )

    # ------------------------------------------------------------------
    # Programar (David, 11-12-2026)
    # ------------------------------------------------------------------

    def accion_programar(self):
        """Lo deja en «Programado»: sale solo a su hora. Se comprueba todo
        ahora, como si se fuera a enviar, para que el fallo lo vea quien
        programa y no lo descubra el cron sin nadie delante."""
        for comunicado in self:
            if comunicado.state != "borrador":
                raise UserError(
                    self.env._("Solo se programa un comunicado en borrador.")
                )
            if not comunicado.programado_para:
                raise UserError(
                    self.env._("Pon antes el día y la hora en «Se envía el».")
                )
            if comunicado.programado_para <= fields.Datetime.now():
                raise UserError(
                    self.env._(
                        "Esa hora ya ha pasado. Para mandarlo ya, pulsa «Enviar»."
                    )
                )
            comunicado._comprobar_antes_de_enviar()
            comunicado.write(
                {
                    "state": "programado",
                    "error": False,
                    "programado_por_id": self.env.uid,
                }
            )
        self._despertar_cron()
        return True

    def accion_desprogramar(self):
        """De vuelta a borrador: no sale. En una serie, ese día queda
        cubierto y la serie no lo vuelve a crear (así se salta una semana)."""
        for comunicado in self:
            if comunicado.state != "programado":
                raise UserError(self.env._("Este comunicado no está programado."))
        self.write({"state": "borrador"})
        self.filtered("serie_id").personalizada = True
        return True

    def _despertar_cron(self):
        """El cron pasa cada 5 minutos como red; esto lo despierta a la hora
        justa de cada uno."""
        cron = self.env.ref(
            "gts_chatroom.ir_cron_comunicados_programados", raise_if_not_found=False
        )
        horas = [c.programado_para for c in self if c.programado_para]
        if cron and horas:
            # sudo: un operador no puede escribir en ir.cron.trigger, y
            # solo se pide que el cron pase a esas horas.
            cron.sudo()._trigger(at=horas)

    @api.model
    def _gts_enviar_programados(self):
        """El cron: prepara las próximas ediciones de lo que se repite y
        manda lo programado que ya toca. Un commit por comunicado: así el
        POST de cada uno sale en su postcommit, con su estado ya guardado,
        y un fallo en uno no deshace los demás."""
        if self.env["ir.config_parameter"].sudo().get_param("database.is_neutralized"):
            # Una copia neutralizada (staging) no manda WhatsApps a clientes
            # reales: comparte la clave del portal con producción.
            return
        self.env["gts.chatroom.comunicado.serie"]._generar_todas()
        Cron = self.env["ir.cron"]
        Cron._commit_progress()
        ahora = fields.Datetime.now()
        vencidos = self.search(
            [
                ("state", "=", "programado"),
                ("programado_para", "<=", ahora),
                "|",
                ("serie_id", "=", False),
                ("serie_id.state", "=", "activa"),
            ],
            order="programado_para, id",
        )
        for i, comunicado in enumerate(vencidos, start=1):
            comunicado._enviar_programado(ahora)
            if not Cron._commit_progress(1, remaining=len(vencidos) - i):
                break  # se acabó el tiempo del cron: el resto, en la siguiente

    def _enviar_programado(self, ahora):
        self.ensure_one()
        # Que nadie lo esté mandando a la vez («Enviar ahora» mientras pasa
        # el cron): si la fila está cogida o ya no está programado, se deja.
        self.flush_recordset(["state"])
        self.env.cr.execute(
            "SELECT id FROM gts_chatroom_comunicado "
            "WHERE id = %s AND state = 'programado' FOR UPDATE SKIP LOCKED",
            [self.id],
        )
        if not self.env.cr.fetchone():
            return
        self.invalidate_recordset()
        if ahora - self.programado_para > RETRASO_MAXIMO:
            self._no_salio(
                self.env._(
                    "Tenía que salir el %(hora)s y Odoo no pudo mandarlo a "
                    "tiempo. Para no avisar tarde, no se ha mandado. Si todavía "
                    "vale, vuelve a borrador y envíalo.",
                    hora=fecha_en_espanol(
                        self.env,
                        self.programado_para,
                        zona=zona_horaria(self.env, self.programado_por_id.tz),
                    ),
                )
            )
            return
        try:
            # Savepoint: si algo no cuadra, lo que haya rehecho la
            # comprobación (los destinatarios) se deshace.
            with self.env.cr.savepoint():
                self._comprobar_antes_de_enviar()
        except UserError as error:
            self._no_salio(str(error))
            return
        self._lanzar_envio(self.programado_por_id.id or self.env.uid)

    def _no_salio(self, motivo):
        """Un programado que no sale se queda en «No salió» con el motivo, y
        se avisa a quien lo programó: con el cron no hay nadie mirando."""
        self.write({"state": "error", "error": motivo})
        self.message_post(
            body=self.env._("El comunicado programado no ha salido: %s", motivo),
            message_type="comment",
            subtype_xmlid="mail.mt_note",
            partner_ids=self.programado_por_id.partner_id.ids,
        )

    def accion_volver_a_borrador(self):
        """Solo un comunicado que no salió: el que salió ya lo tiene la gente."""
        for comunicado in self:
            if comunicado.state != "error" or comunicado.destinatario_ids.filtered(
                lambda d: d.estado in AVANCE
            ):
                raise UserError(
                    self.env._(
                        "Solo vuelve a borrador un comunicado que no llegó a "
                        "salir a nadie."
                    )
                )
            comunicado.write({"state": "borrador", "error": False})
        return True


class GtsChatroomComunicadoDestinatario(models.Model):
    _name = "gts.chatroom.comunicado.destinatario"
    _description = "Destinatario de un comunicado"
    _order = "comunicado_id, id"

    comunicado_id = fields.Many2one(
        "gts.chatroom.comunicado",
        "Comunicado",
        required=True,
        ondelete="cascade",
        index=True,
    )
    partner_id = fields.Many2one("res.partner", "Contacto", ondelete="set null")
    telefono = fields.Char("Teléfono")
    estado = fields.Selection(
        ESTADOS_DESTINATARIO, "Estado", default="pendiente", required=True
    )
    motivo = fields.Char("Motivo (código)")
    motivo_texto = fields.Text("Motivo")
    mensaje_id = fields.Char("Id del mensaje en el portal", index=True)
    # LA CATEGORÍA CON LA QUE META LO COBRÓ, del acuse (Carlos, 25-11-2026).
    # NO ES UN IMPORTE: el importe no viene. Lo que vale es la diferencia con
    # la categoría de la plantilla: una «de utilidad» cobrada como marketing
    # cuesta más de tres veces y no les llega a los dados de baja.
    cobrado_como = fields.Char("Cobrado como (código)")
    facturable = fields.Boolean("Facturable")
    cobrado_texto = fields.Char("Se cobra como", compute="_compute_cobrado")
    reclasificado = fields.Boolean(
        "Meta lo cobró con otra categoría", compute="_compute_cobrado"
    )

    @api.depends("cobrado_como", "facturable", "comunicado_id.plantilla_id.categoria")
    def _compute_cobrado(self):
        for linea in self:
            if not linea.cobrado_como:
                linea.cobrado_texto = False
                linea.reclasificado = False
                continue
            texto = CATEGORIAS.get(linea.cobrado_como, linea.cobrado_como.title())
            linea.cobrado_texto = (
                texto if linea.facturable else self.env._("%s (no facturable)", texto)
            )
            plantilla = linea.comunicado_id.plantilla_id.categoria
            linea.reclasificado = bool(plantilla and plantilla != linea.cobrado_como)

    def _alma_avanzar(self, estado, motivo=False, frase=False):
        """Igual que el de un mensaje: solo hacia delante, que los acuses no
        llegan en orden."""
        for linea in self:
            actual = linea.estado
            if estado == "fallido":
                if actual in ("entregado", "leido", "fallido"):
                    continue
                linea.write(
                    {
                        "estado": "fallido",
                        "motivo": motivo or False,
                        "motivo_texto": self.env[
                            "mail.gateway.alma"
                        ]._alma_texto_motivo(motivo, frase),
                    }
                )
            elif estado in AVANCE and (
                actual not in AVANCE or AVANCE.index(estado) > AVANCE.index(actual)
            ):
                if actual == "fallido":
                    continue
                linea.estado = estado


class GtsChatroomComunicadoDato(models.Model):
    _name = "gts.chatroom.comunicado.dato"
    _description = "Dato de la plantilla de un comunicado"
    _order = "comunicado_id, posicion"

    comunicado_id = fields.Many2one(
        "gts.chatroom.comunicado",
        "Comunicado",
        required=True,
        ondelete="cascade",
        index=True,
    )
    posicion = fields.Integer("Dato", required=True)
    pista = fields.Char("Dónde va", compute="_compute_pista")
    ejemplo = fields.Char("Ejemplo", compute="_compute_pista")
    valor = fields.Char("Texto")

    @api.depends("posicion", "comunicado_id.plantilla_id.cuerpo")
    def _compute_pista(self):
        for dato in self:
            dato.pista, dato.ejemplo = pista_y_ejemplo(
                self.env, dato.comunicado_id.plantilla_id, dato.posicion
            )

    def write(self, vals):
        """Una casilla cambiada sin pasar por el comunicado (por API, por un
        agente) cuenta igual: se comprueba si está programado y, en una
        serie, el envío pasa a «Cambiado a mano»."""
        res = super().write(vals)
        if "valor" in vals:
            comunicados = self.comunicado_id
            for comunicado in comunicados.filtered(lambda c: c.state == "programado"):
                comunicado._comprobar_parametros()
            if not self.env.context.get("gts_desde_serie"):
                comunicados.filtered(
                    lambda c: c.serie_id and not c.personalizada
                ).personalizada = True
        return res
