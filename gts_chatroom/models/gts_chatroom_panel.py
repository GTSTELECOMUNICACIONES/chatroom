"""EL PANEL DEL CHATROOM, como el de un call center (David, 04-12-2026): de un
vistazo, lo que espera a una persona, lo que lleva cada operador, lo que
tiene la IA y lo resuelto hoy, en colores y en vivo. Las listas de
Conversaciones y Esperando siguen; esto es para mirar, y desde aquí se abre
la conversación en Chats.

Solo los buzones del usuario; el administrador que no está en ninguno los ve
todos."""

from datetime import datetime, time

import pytz

from odoo import api, fields, models

# Hasta cuántas conversaciones se enseñan en cada columna.
TOPE = 30


class DiscussChannel(models.Model):
    _inherit = "discuss.channel"

    @api.model
    def gts_panel(self, buzon_id=False):
        if not self.env.user.has_group("mail_gateway.gateway_user"):
            return {}
        Buzon = self.env["gts.chatroom.buzon"].sudo()
        mios = Buzon.search([("usuario_ids", "in", self.env.uid)])
        if not mios and not self.env.user.has_group("base.group_system"):
            return {}
        buzones = mios or Buzon.search([])
        if buzon_id:
            buzones = buzones.filtered(lambda b: b.id == buzon_id)
        pasarelas = buzones.canal_ids.filtered(lambda g: g.gateway_type == "alma")
        canales = self.sudo().search(
            [
                ("channel_type", "=", "gateway"),
                ("gateway_id", "in", pasarelas.ids),
                ("alma_cola", "!=", False),
            ]
        )
        ahora = fields.Datetime.now()
        zona = pytz.timezone(self.env.user.tz or "Europe/Madrid")
        hoy = (
            zona.localize(datetime.combine(fields.Date.context_today(self), time.min))
            .astimezone(pytz.UTC)
            .replace(tzinfo=None)
        )
        minutos_aviso = self._alma_minutos_aviso()
        operadores = self._gts_panel_operadores(canales)

        def fila(canal):
            desde = canal.alma_esperando_desde or canal.alma_ultimo_mensaje
            espera = int((ahora - desde).total_seconds() // 60) if desde else 0
            return {
                "id": canal.id,
                "nombre": canal.name,
                "buzon": canal.gateway_id.gts_buzon_id.name or "",
                "icono": canal.gateway_id.gts_buzon_id.icono or "",
                "canal": canal.gateway_id.canal_etiqueta or "",
                "minutos": espera,
                "tarde": canal.alma_cola == "esperando" and espera >= minutos_aviso,
                "operador": operadores.get(
                    (canal.alma_asignado_a or "").lower(), canal.alma_asignado_a or ""
                ),
                "ultimo": (
                    fields.Datetime.to_string(canal.alma_ultimo_mensaje)
                    if canal.alma_ultimo_mensaje
                    else False
                ),
            }

        def de(cola, orden):
            return canales.filtered(lambda c: c.alma_cola == cola).sorted(orden)

        esperando = de(
            "esperando",
            lambda c: c.alma_esperando_desde or c.alma_ultimo_mensaje or ahora,
        )
        contestadas = de("contestada", lambda c: c.alma_ultimo_mensaje or ahora)
        asignadas = de("asignada", lambda c: c.alma_ultimo_mensaje or ahora)
        ia = canales.filtered(lambda c: c.alma_cola == "ia").sorted(
            lambda c: c.alma_ultimo_mensaje or ahora, reverse=True
        )
        resueltas = canales.filtered(
            lambda c: c.alma_cola == "resuelta"
            and (c.alma_estado_en or datetime.min) >= hoy
        ).sorted(lambda c: c.alma_estado_en, reverse=True)

        por_operador = {}
        for canal in asignadas:
            nombre = fila(canal)["operador"] or self.env._("Sin nombre")
            por_operador.setdefault(nombre, []).append(fila(canal))

        return {
            "buzones": [
                {"id": b.id, "nombre": b.name, "icono": b.icono}
                for b in mios or buzones
            ],
            "minutos_aviso": minutos_aviso,
            "cifras": {
                "esperando": len(esperando),
                "tarde": sum(1 for c in esperando if fila(c)["tarde"]),
                "espera_maxima": max(
                    (fila(c)["minutos"] for c in esperando), default=0
                ),
                "contestadas": len(contestadas),
                "asignadas": len(asignadas),
                "ia": len(ia),
                "resueltas_hoy": len(resueltas),
            },
            "esperando": [fila(c) for c in esperando[:TOPE]],
            "contestadas": [fila(c) for c in contestadas[:TOPE]],
            "operadores": [
                {"nombre": nombre, "conversaciones": filas[:TOPE], "total": len(filas)}
                for nombre, filas in sorted(
                    por_operador.items(), key=lambda par: -len(par[1])
                )
            ],
            "ia": [fila(c) for c in ia[:TOPE]],
            "resueltas": [fila(c) for c in resueltas[:TOPE]],
            "actualizado": fields.Datetime.to_string(ahora),
        }

    @api.model
    def _gts_panel_operadores(self, canales):
        """El nombre de cada correo asignado: el portal asigna por correo."""
        correos = {(c.alma_asignado_a or "").lower() for c in canales} - {""}
        if not correos:
            return {}
        usuarios = (
            self.env["res.users"]
            .sudo()
            .search(
                ["|", ("email", "in", list(correos)), ("login", "in", list(correos))]
            )
        )
        nombres = {}
        for usuario in usuarios:
            for correo in (usuario.email, usuario.login):
                if correo and correo.lower() in correos:
                    nombres.setdefault(correo.lower(), usuario.name)
        return nombres
