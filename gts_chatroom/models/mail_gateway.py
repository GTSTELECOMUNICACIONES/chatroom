import json
import logging
import secrets
from datetime import timedelta

import requests

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .mail_gateway_alma import _digitos

_logger = logging.getLogger(__name__)

# La tienda donde se compran créditos: la manda el portal en /cuenta
# (`url_recarga`) y, si no, la de Ajustes › ChatRoom. Nunca escrita aquí: el
# repositorio es público.
PARAM_TIENDA = "gts_chatroom.url_tienda"

CAMPOS_CUENTA = (
    "saldo_bono",
    "saldo_plan",
    "consumido_periodo",
    "saldo_disponible",
    # EL SALDO DE VERDAD, NEGATIVO SI SE PASÓ (Carlos, 11-12-2026). El
    # portal deja `saldo_disponible` en 0 para su corte, pero un 0 no dice
    # cuánto recargar: GTS Racing recargó 10 estando a −79 y siguió cortada
    # sin saber por qué. Lo que se ENSEÑA es este.
    "saldo_real",
    "codigo_recarga",
    "url_recarga",
    "calculado_en",
)


def _numeros(valor):
    """Un desglose {clave: número} del portal, sin lo que no sea número."""
    if not isinstance(valor, dict):
        return {}
    return {
        str(clave): numero
        for clave, numero in valor.items()
        if isinstance(numero, int | float)
    }


def saldo_a_ensenar(cuenta):
    """El saldo que ve la persona: el real (puede ser negativo) si el portal
    lo manda; si no, el disponible de siempre. None si no se sabe."""
    for clave in ("saldo_real", "saldo_disponible"):
        if isinstance(cuenta.get(clave), int | float):
            return cuenta[clave]
    return None


def _texto_saldo(env, cuenta):
    """«Disponible 0: plan 0 + bono 1 − consumido 2.987». Vacío si el portal
    no lo sabe: un saldo desconocido no se pinta como cero."""
    numeros = [saldo_a_ensenar(cuenta)] + [
        cuenta.get(c) for c in ("saldo_plan", "saldo_bono", "consumido_periodo")
    ]
    if any(not isinstance(n, int | float) for n in numeros):
        return ""
    disponible, plan, bono, consumido = (
        f"{int(n):,}".replace(",", ".") for n in numeros
    )
    return env._(
        "Disponible %(disponible)s créditos: plan %(plan)s + bono %(bono)s − "
        "consumido este periodo %(consumido)s",
        disponible=disponible,
        plan=plan,
        bono=bono,
        consumido=consumido,
    )


class MailGateway(models.Model):
    # Actividades en el canal: el aviso de «reconectar» va al responsable.
    # Sin `_name`: el primero de la lista es el modelo que se extiende.
    # mail.thread hace falta para las actividades de «Reconectar»: al crear
    # una con responsable, mail.activity llama a `message_subscribe` del
    # registro, y al cerrarla `action_feedback` publica en su historial. Sin
    # él, el primer `reconectar: true` del portal rompía el webhook.
    _inherit = ["mail.gateway", "mail.thread", "mail.activity.mixin"]

    gateway_type = fields.Selection(
        selection_add=[("alma", "Alma (portal)")], ondelete={"alma": "cascade"}
    )
    # LA URL DE SALIDA VA EN UN CAMPO, NUNCA EN EL CODIGO. Decision de David:
    # el repositorio es publico, y un modulo que se lleven no sirve de nada sin
    # saber contra que conecta.
    alma_url = fields.Char(
        string="URL del portal",
        help="Direccion base del portal de Alma, sin la ruta. "
        "Ejemplo: https://portal.ejemplo.com",
    )
    # El portal identifica la cuenta POR EL NUMERO EMISOR, no por la clave: la
    # clave autentica, el numero identifica. Si lo que identifica viajara en lo
    # que manda el cliente, un error de configuracion le cobraria a otro.
    alma_numero = fields.Char(
        string="Número o identificador",
        help="WhatsApp: el número emisor tal y como lo tiene el portal, con "
        "prefijo y sin +. Messenger: el id de la Página. Instagram: el id de la "
        "cuenta. Lo deja el portal al conectar.",
    )
    alma_url_entrada = fields.Char(
        string="URL de entrada",
        related="webhook_url",
        help="La que hay que dar de alta en el portal para que mande aqui "
        "los mensajes.",
    )
    # CANAL DESCONECTADO (Carlos, 04-12-2026): el portal lo detecta (el
    # acceso de Meta caducó o se retiró) y lo manda en `estado`. Ninguno de
    # los proveedores mirados avisa por su cuenta: aquí sale una actividad.
    alma_reconectar = fields.Boolean(string="Hay que reconectar", readonly=True)
    alma_motivo_reconectar = fields.Char(string="Por qué reconectar", readonly=True)
    alma_responsable_id = fields.Many2one(
        "res.users",
        string="Responsable del canal",
        default=lambda self: self.env.user,
        help="Recibe el aviso cuando el canal se desconecta y hay que volver a "
        "conectarlo en el portal.",
    )
    alma_ultimo_evento = fields.Datetime(
        string="Ultimo evento recibido",
        readonly=True,
        help="Fecha de emision del ultimo evento procesado. Al recuperar se "
        "pide desde cinco minutos antes.",
    )

    @api.model_create_multi
    def create(self, mvals):
        for vals in mvals:
            if vals.get("gateway_type") == "alma":
                self._alma_completar_claves(vals)
        return super().create(mvals)

    # CUENTA CORTADA (David y Carlos, 04-12-2026): la prueba de GTS Racing
    # caducó y el portal rechazó todo lo que salía durante cuatro días sin que
    # nadie lo viera. El corte es de la cuenta, no de una conversación: va por
    # pasarela, y la pantalla pone una banda roja y no deja escribir.
    # En un parámetro y no en un campo: sin columna nueva, una instancia que
    # se trae el código sin actualizar el módulo no se rompe (gts.es, esta
    # misma mañana, con `alma_reconectar`).

    def _gts_clave_corte(self):
        return f"gts_chatroom.corte.{self.id}"

    def _gts_corte(self):
        self.ensure_one()
        crudo = (
            self.env["ir.config_parameter"].sudo().get_param(self._gts_clave_corte())
        )
        try:
            datos = json.loads(crudo) if crudo else {}
        except ValueError:
            datos = {}
        return datos if isinstance(datos, dict) else {}

    def _gts_datos_corte(self):
        """Lo que pinta la banda roja; vacío si no hay pasarela."""
        corte = self[:1]._gts_corte() if self else {}
        cuenta = self[:1]._gts_cuenta() if self else {}
        return {
            "gts_cortada": bool(corte.get("cortada")),
            "gts_corte_titulo": corte.get("titulo") or False,
            "gts_corte_explicacion": corte.get("explicacion") or False,
            "gts_codigo_recarga": cuenta.get("codigo_recarga") or False,
            "gts_saldo_texto": _texto_saldo(self.env, cuenta) or False,
        }

    # EL ESTADO DE LA CUENTA, PREGUNTADO (David y Carlos, 10-12-2026). El
    # corte llegaba solo con el `estado` de una conversación o con el 402 de
    # /enviar: tras recargar, si nadie escribía, la banda roja no se iba
    # nunca. GET /api/odoo/cuenta lo dice en cualquier momento; lo pregunta un
    # cron cada 5 minutos (la autoridad: un trial que caduca o un periodo que
    # se cierra no generan ningún evento) y el botón «Ya he recargado,
    # comprobar» de la banda, como el de la licencia de Odoo. Trae también el
    # código de recarga y los saldos. Los saldos pueden venir `null` si el
    # portal no pudo leer el monedero: eso es «no se sabe», nunca un cero.

    def _gts_clave_cuenta(self):
        return f"gts_chatroom.cuenta.{self.id}"

    def _gts_cuenta(self):
        self.ensure_one()
        crudo = (
            self.env["ir.config_parameter"].sudo().get_param(self._gts_clave_cuenta())
        )
        try:
            datos = json.loads(crudo) if crudo else {}
        except ValueError:
            datos = {}
        return datos if isinstance(datos, dict) else {}

    def _gts_comprobar_cuenta(self):
        """Pregunta al portal y aplica el corte. Lanza UserError si falla."""
        self.ensure_one()
        alma = self.env["mail.gateway.alma"].with_company(
            self.company_id or self.env.company
        )
        params = {"numero": _digitos(self.alma_numero)} if self.alma_numero else {}
        try:
            respuesta = alma._alma_peticion(
                self, "GET", "/api/odoo/cuenta", params=params
            )
        except requests.RequestException as error:
            raise UserError(
                self.env._(
                    "El servidor de ChatRoom no contesta (%s).", type(error).__name__
                )
            ) from None
        datos = alma._alma_json(respuesta)
        if not alma._alma_ok(respuesta, datos) or "cortada" not in datos:
            raise UserError(alma._alma_texto_error(respuesta, datos))
        cuenta = {clave: datos.get(clave) for clave in CAMPOS_CUENTA}
        cambia_cuenta = cuenta != self._gts_cuenta()
        if cambia_cuenta:
            self.env["ir.config_parameter"].sudo().set_param(
                self._gts_clave_cuenta(), json.dumps(cuenta)
            )
        antes = self._gts_corte()
        self._alma_aplicar_corte(datos)
        if cambia_cuenta and antes == self._gts_corte():
            # El corte no cambió (no avisa él) pero sí el código o los saldos.
            self.env["discuss.channel"].sudo().search(
                [("gateway_id", "=", self.id)]
            )._gts_avisar_cola()
        return datos

    @api.model
    def gts_comprobar_cuentas(self):
        """El botón de la banda roja: todas las cuentas del ChatRoom."""
        if not self.env.user.has_group("mail_gateway.gateway_user"):
            raise AccessError(self.env._("No tienes acceso al ChatRoom."))
        resultado = []
        for pasarela in self._gts_pasarelas_alma():
            try:
                datos = pasarela._gts_comprobar_cuenta()
            except UserError as error:
                resultado.append({"nombre": pasarela.name, "error": str(error)})
                continue
            resultado.append(
                {
                    "nombre": pasarela.name,
                    "cortada": bool(datos.get("cortada")),
                    "titulo": datos.get("corte_titulo") or False,
                    "saldo": _texto_saldo(self.env, datos) or False,
                }
            )
        return resultado

    @api.model
    def gts_url_recarga(self):
        """Adónde lleva «Recargar» del cartel rojo de la conversación: la
        tienda que dice el portal para la cuenta o, si no, la de Ajustes.
        Sin llamar al portal: lo guardado de la última consulta."""
        if not self.env.user.has_group("mail_gateway.gateway_user"):
            raise AccessError(self.env._("No tienes acceso al ChatRoom."))
        for pasarela in self._gts_pasarelas_alma():
            url = pasarela._gts_cuenta().get("url_recarga")
            if url:
                return url
        return self.env["ir.config_parameter"].sudo().get_param(PARAM_TIENDA) or False

    @api.model
    def gts_saldo(self, comprobar=False):
        """La pantalla «Saldo» del ChatRoom (David, 10-12-2026): el saldo a la
        vista, «Recargar» y el consumo por día y por mes, sin entrar en
        Ajustes. Con `comprobar` pregunta antes al servidor de ChatRoom."""
        if not self.env.user.has_group("mail_gateway.gateway_user"):
            raise AccessError(self.env._("No tienes acceso al ChatRoom."))
        cuentas = []
        consumo = False
        for pasarela in self._gts_pasarelas_alma():
            error = False
            if comprobar:
                try:
                    pasarela._gts_comprobar_cuenta()
                except UserError as fallo:
                    error = str(fallo)
            cuenta = pasarela._gts_cuenta()
            corte = pasarela._gts_corte()
            cuentas.append(
                {
                    "id": pasarela.id,
                    "nombre": pasarela.name,
                    "cortada": bool(corte.get("cortada")),
                    "titulo": corte.get("titulo") or False,
                    "explicacion": corte.get("explicacion") or False,
                    "error": error,
                    **{clave: cuenta.get(clave) for clave in CAMPOS_CUENTA},
                    "saldo_mostrar": saldo_a_ensenar(cuenta),
                }
            )
            if consumo is False:
                consumo = pasarela._gts_consumo()
        url = next((c["url_recarga"] for c in cuentas if c.get("url_recarga")), False)
        url = url or self.env["ir.config_parameter"].sudo().get_param(PARAM_TIENDA)
        return {"cuentas": cuentas, "consumo": consumo, "url_tienda": url or False}

    def _gts_consumo(self):
        """GET /api/odoo/consumo (Carlos): por día (30 días) y por mes (12).
        Si el portal todavía no lo tiene, False: la pantalla lo dice."""
        self.ensure_one()
        alma = self.env["mail.gateway.alma"].with_company(
            self.company_id or self.env.company
        )
        hoy = fields.Date.context_today(self)
        resultado = {}
        for agrupar, desde in (
            ("dia", hoy - timedelta(days=29)),
            ("mes", (hoy - timedelta(days=330)).replace(day=1)),
        ):
            try:
                respuesta = alma._alma_peticion(
                    self,
                    "GET",
                    "/api/odoo/consumo",
                    params={
                        "desde": desde.isoformat(),
                        "hasta": hoy.isoformat(),
                        "agrupar": agrupar,
                    },
                )
            except requests.RequestException:
                return False
            datos = alma._alma_json(respuesta)
            if not alma._alma_ok(respuesta, datos) or not isinstance(
                datos.get("filas"), list
            ):
                return False
            # Los desgloses (por_tipo: ia/humano/plantilla/voz; por_canal) y el
            # importe en € solo si el portal los manda (David, 10-12-2026: la
            # IA por un lado y las personas por otro, también para finanzas).
            resultado[agrupar] = [
                {
                    "fecha": fila.get("fecha"),
                    "creditos": fila.get("creditos") or 0,
                    "por_tipo": _numeros(fila.get("por_tipo")),
                    "por_canal": _numeros(fila.get("por_canal")),
                    "importe": (
                        fila.get("importe")
                        if isinstance(fila.get("importe"), int | float)
                        else None
                    ),
                }
                for fila in datos["filas"]
                if isinstance(fila, dict)
            ]
            resultado.setdefault("recargas", datos.get("recargas") or [])
            # Avisos de Carlos (10-12-2026): un total incompleto no se pinta
            # como bueno. `completo` false = la lectura se quedó corta;
            # `atribucion_completa` false = parte del desglose sin atribuir por
            # un fallo del portal; `eventos_sin_tarifar` = consumo sin pasar a
            # créditos (falta tarifa), NO consumo cero.
            resultado[f"avisos_{agrupar}"] = {
                "incompleto": datos.get("completo") is False,
                "sin_atribuir": datos.get("atribucion_completa") is False,
                "sin_tarifar": datos.get("eventos_sin_tarifar") or 0,
            }
        return resultado

    @api.model
    def _gts_comprobar_cuentas_cron(self):
        for pasarela in self._gts_pasarelas_alma():
            try:
                with self.env.cr.savepoint():
                    pasarela._gts_comprobar_cuenta()
            except UserError as error:
                _logger.info(
                    "ChatRoom: no se pudo comprobar la cuenta de la pasarela %s: %s",
                    pasarela.id,
                    error,
                )

    @api.model
    def _gts_pasarelas_alma(self):
        return self.sudo().search(
            [
                ("gateway_type", "=", "alma"),
                ("integrated_webhook_state", "=", "integrated"),
                ("alma_url", "!=", False),
            ]
        )

    # EL ORIGEN QUE EL PORTAL TIENE REGISTRADO (09-12-2026). El portal solo
    # descarga un adjunto si la URL es del Odoo enlazado a esa cuenta (la
    # condición de Carlos del 04-12). `webhook_url` NO sirve para saberlo: en
    # la OCA es un compute sin guardar que sale de `web.base.url`
    # (`mail_gateway.py`, `_get_webhook_url`), y `web.base.url` lo reescribe
    # Odoo cada vez que entra un administrador por otro dominio. El único
    # dato fiable es el dominio al que el portal LLAMA: se guarda de cada
    # evento firmado. En un parámetro, como el corte: sin columna nueva.

    def _gts_clave_origen(self):
        return f"gts_chatroom.origen.{self.id}"

    def _gts_origen_registrado(self):
        self.ensure_one()
        return (
            self.env["ir.config_parameter"].sudo().get_param(self._gts_clave_origen())
            or False
        )

    def _gts_recordar_origen(self, origen):
        """Solo escribe si cambia: entra un evento por mensaje y no hay que
        escribir una fila en cada uno."""
        self.ensure_one()
        if origen and origen != self._gts_origen_registrado():
            self.env["ir.config_parameter"].sudo().set_param(
                self._gts_clave_origen(), origen
            )

    def _alma_aplicar_corte(self, datos):
        """Copia el corte que manda el portal (en el `estado` de una
        conversación o en el 402 de /enviar) y avisa a las pantallas."""
        self.ensure_one()
        if not isinstance(datos, dict) or "cortada" not in datos:
            return
        nuevo = {}
        if datos.get("cortada"):
            nuevo = {
                "cortada": True,
                "motivo": datos.get("corte_motivo") or False,
                "titulo": datos.get("corte_titulo")
                or self.env._("El envío está cortado"),
                "explicacion": datos.get("corte_explicacion") or False,
            }
        if nuevo == self._gts_corte():
            return
        self.env["ir.config_parameter"].sudo().set_param(
            self._gts_clave_corte(), json.dumps(nuevo) if nuevo else False
        )
        self.env["discuss.channel"].sudo().search(
            [("gateway_id", "=", self.id)]
        )._gts_avisar_cola()

    def _alma_aplicar_reconectar(self, reconectar, motivo):
        """Una actividad por canal, sin repetir; se cierra sola al volver
        `reconectar: false`."""
        self.ensure_one()
        reconectar = bool(reconectar)
        if (self.alma_reconectar, self.alma_motivo_reconectar or False) == (
            reconectar,
            (motivo or False) if reconectar else False,
        ):
            return
        self.sudo().write(
            {
                "alma_reconectar": reconectar,
                "alma_motivo_reconectar": (motivo or False) if reconectar else False,
            }
        )
        tipo = self.env.ref("mail.mail_activity_data_todo")
        abiertas = self.sudo().activity_ids.filtered(
            lambda a: a.activity_type_id == tipo
        )
        if not reconectar:
            abiertas.action_feedback(feedback=self.env._("El canal ya está conectado."))
            return
        if abiertas:
            return
        responsable = self.alma_responsable_id or self.create_uid
        self.sudo().activity_schedule(
            "mail.mail_activity_data_todo",
            summary=self.env._("Reconectar %s", self.name),
            note=motivo
            or self.env._(
                "El portal dice que este canal se ha desconectado. Hay que volver "
                "a conectarlo desde el portal."
            ),
            user_id=responsable.id,
        )

    @api.model
    def _alma_completar_claves(self, vals):
        # Las claves de entrada las inventa Odoo y se copian al portal. Una
        # clave puesta a mano acaba siendo «1234» o la misma en dos clientes.
        vals.setdefault("webhook_key", secrets.token_urlsafe(24))
        vals.setdefault("webhook_secret", secrets.token_urlsafe(32))

    def action_alma_regenerar_claves(self):
        """Cambia la URL de entrada y el secreto. El portal deja de poder
        entrar hasta que se le copien los nuevos: es lo que se quiere si se ha
        filtrado alguno."""
        for gateway in self.filtered(lambda g: g.gateway_type == "alma"):
            gateway.write(
                {
                    "webhook_key": secrets.token_urlsafe(24),
                    "webhook_secret": secrets.token_urlsafe(32),
                }
            )

    def action_alma_recuperar(self):
        """Pide al portal lo que se haya perdido. Los repetidos no duelen —se
        descartan por el id del mensaje— y un hueco si."""
        self.ensure_one()
        if self.gateway_type != "alma":
            raise UserError(self.env._("Esta pasarela no es del portal de Alma."))
        procesados = self.env["mail.gateway.alma"]._alma_recuperar(self)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("ChatRoom"),
                "type": "success",
                "message": self.env._(
                    "Recuperados %(n)s eventos del portal.", n=procesados
                ),
            },
        }
