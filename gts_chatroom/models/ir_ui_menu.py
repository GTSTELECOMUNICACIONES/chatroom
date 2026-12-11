import logging

from odoo import models

from .mail_gateway import saldo_a_ensenar

_logger = logging.getLogger(__name__)

MENU_ESPERANDO = "gts_chatroom.menu_chatroom_esperando"
# La versión va en un menú propio al final de la barra, visible para todo el
# que usa el ChatRoom, y no en el nombre de la aplicación: en el icono del
# inicio quedaba feo (David, 26-11-2026).
MENU_VERSION = "gts_chatroom.menu_chatroom_version"
# «Saldo: 1.234 CR» en la barra del ChatRoom (David, 10-12-2026). Sale de lo
# guardado en la última comprobación: aquí nunca se llama al portal.
MENU_SALDO = "gts_chatroom.menu_chatroom_saldo"
# No existe como registro: solo marca el menú para pintarlo en rojo.
MENU_RAIZ = "gts_chatroom.menu_chatroom_root"
NOMBRE_APP = "Alma ChatRoom"
MENU_SALDO_AGOTADO = "gts_chatroom.menu_chatroom_saldo_agotado"


class IrUiMenu(models.Model):
    _inherit = "ir.ui.menu"

    def load_web_menus(self, debug):
        """El contador de «Esperando» en el menu, sin una linea de JS.

        Se calcula en el servidor cada vez que el navegador pide los menus
        (`/web/webclient/load_menus`, sin cache, en cada carga de pagina): no
        es en vivo, se actualiza al recargar. Un contador en la barra superior
        si lo seria, pero un fallo ahi deja el backend entero en blanco y ya
        nos paso una vez.

        `load_menus` esta en ormcache; este no, y construye diccionarios
        nuevos, asi que tocar el nombre aqui no ensucia la cache."""
        menus = super().load_web_menus(debug)
        self._alma_version_en_el_menu(menus)
        self._gts_contadores_de_bandejas(menus)
        self._gts_saldo_en_el_menu(menus)
        menu = next(
            (m for m in menus.values() if m.get("xmlid") == MENU_ESPERANDO), None
        )
        if not menu:
            return menus
        # UN CONTADOR NO PUEDE ROMPER LOS MENUS: si falla, el menu sale sin
        # numero. El savepoint, porque un error de base de datos sin el deja
        # la transaccion abortada para todo lo que venga detras.
        try:
            with self.env.cr.savepoint():
                total = self.env["discuss.channel"].search_count(
                    [("alma_es", "=", True), ("alma_cola", "=", "esperando")]
                )
        except Exception:
            _logger.exception("ChatRoom: no se pudo contar las esperas")
            return menus
        if total:
            menu["name"] = f"{menu['name']} ({total})"
        return menus

    def _alma_version_en_el_menu(self, menus):
        """La version dentro del modulo, en un menu «v0.11.7» al final de la
        barra que ve cualquier operador. Cuando un cliente llama con un
        problema, se le pregunta y
        la ve sin entrar en Aplicaciones (David, 21-11-2026). Antes iba en el
        nombre de la aplicacion y salia tambien en el icono del inicio, que
        quedaba feo (26-11-2026). Sale de la version INSTALADA, no del
        fichero: es la que de verdad corre."""
        raiz = next((m for m in menus.values() if m.get("xmlid") == MENU_VERSION), None)
        if not raiz:
            return
        try:
            with self.env.cr.savepoint():
                version = (
                    self.env["ir.module.module"]
                    .sudo()
                    .search([("name", "=", "gts_chatroom")], limit=1)
                    .latest_version
                )
        except Exception:
            _logger.exception("ChatRoom: no se pudo leer la version")
            return
        if version:
            raiz["name"] = f"v{self._gts_version_corta(version)}"

    def _gts_saldo_en_el_menu(self, menus):
        menu = next((m for m in menus.values() if m.get("xmlid") == MENU_SALDO), None)
        if not menu:
            return
        try:
            with self.env.cr.savepoint():
                pasarela = self.env["mail.gateway"].sudo()._gts_pasarelas_alma()[:1]
                cuenta = pasarela._gts_cuenta() if pasarela else {}
                cortada = pasarela._gts_corte().get("cortada") if pasarela else False
        except Exception:
            _logger.exception("ChatRoom: no se pudo leer el saldo")
            return
        # «Saldo: 124.833 CR», en negrita, verde y rojo al acabarse (David,
        # 11-12-2026): con el número solo no se sabía si eran euros, dólares
        # o qué. CR = créditos; lo explica la pantalla de Saldo al pulsarlo.
        # El color lo pone saldo.css por el `data-menu-xmlid` que pinta la
        # barra: para el rojo se cambia el xmlid SOLO en este diccionario,
        # sin JS en la barra (un fallo ahí deja el backend en blanco).
        disponible = saldo_a_ensenar(cuenta)
        conocido = disponible is not None
        if not (cortada or conocido):
            return
        cifra = f"{int(disponible):,}".replace(",", ".") if conocido else "0"
        menu["name"] = self.env._("Saldo: %s CR", cifra)
        if cortada or disponible <= 0:
            menu["xmlid"] = MENU_SALDO_AGOTADO

    def _gts_nombre_de_la_app(self):
        """«Alma ChatRoom» en TODOS los idiomas (David, 11-12-2026). El
        nombre del menú es traducible: al actualizar, Odoo solo reescribe el
        en_US y una instancia en español seguiría con el viejo. Lo llama
        data/rotulos_data.xml en cada actualización."""
        raiz = self.env.ref(MENU_RAIZ, raise_if_not_found=False)
        if not raiz:
            return True
        for idioma in {"en_US", *self.env["res.lang"].search([]).mapped("code")}:
            if raiz.with_context(lang=idioma).name != NOMBRE_APP:
                raiz.with_context(lang=idioma).name = NOMBRE_APP
        return True

    def _gts_version_corta(self, version):
        """«19.0.0.11.7» → «0.11.7»."""
        return version.split(".", 2)[2] if version.count(".") >= 3 else version

    def _gts_aviso_de_version(self):
        """Al pulsar el menú de la versión: lo que hay que decir al reportar."""
        version = (
            self.env["ir.module.module"]
            .sudo()
            .search([("name", "=", "gts_chatroom")], limit=1)
            .latest_version
        )
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._(
                    "Alma ChatRoom v%s", self._gts_version_corta(version or "?")
                ),
                "message": self.env._(
                    "Si vas a reportar un problema, indica esta versión y, si "
                    "puedes, una captura de lo que ves."
                ),
                "type": "info",
            },
        }

    def _gts_contadores_de_bandejas(self, menus):
        """«Sin atender (3)» en la bandeja de cada canal, y el total en el
        título del canal. Mismas reglas que el de «Esperando»: si falla, los
        menús salen sin número."""
        try:
            with self.env.cr.savepoint():
                Gateway = self.env["mail.gateway"].sudo()
                por_canal = Gateway._gts_esperando_por_canal()
                canales = Gateway.search(
                    [("gateway_type", "=", "alma"), ("bandeja_menu_id", "!=", False)]
                )
                for gateway in canales:
                    total = por_canal.get(gateway.id)
                    if not total:
                        continue
                    seccion = gateway.bandeja_menu_id
                    sin_atender = seccion.child_id.filtered(lambda m: m.sequence == 10)[
                        :1
                    ]
                    for menu in (seccion, sin_atender):
                        datos = menus.get(menu.id)
                        if datos:
                            datos["name"] = f"{datos['name']} ({total})"
        except Exception:
            _logger.exception("ChatRoom: no se pudo contar las bandejas")
