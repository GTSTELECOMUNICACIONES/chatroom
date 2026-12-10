"""El bucle de eco del 21-11-2026: lo que entra del portal no vuelve a salir.

Sin red: `requests.request` se sustituye por un doble que cuenta las llamadas.
En las pruebas no hay commit, asi que `_send` envia en el acto en vez de en
`postcommit` (igual que `mail.mail`).
"""

from unittest.mock import MagicMock, patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.gts_chatroom.models.mail_gateway_alma import _fecha

REQUEST = "odoo.addons.gts_chatroom.models.mail_gateway_alma.requests.request"
NUMERO = "15555550100"
TELEFONO = "15555550123"


def _respuesta(codigo, datos):
    respuesta = MagicMock()
    respuesta.status_code = codigo
    respuesta.json.return_value = datos
    respuesta.headers = {}
    respuesta.text = ""
    return respuesta


@tagged("post_install", "-at_install")
class TestEco(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.gateway = cls.env["mail.gateway"].create(
            {
                "name": "Alma de prueba",
                "token": "token-de-prueba-eco",
                "gateway_type": "alma",
                "alma_url": "https://portal.invalid",
                "alma_numero": NUMERO,
            }
        )
        cls.gateway.integrated_webhook_state = "integrated"
        cls.Alma = cls.env["mail.gateway.alma"]
        cls.canal = cls.Alma._get_channel(
            cls.gateway,
            TELEFONO,
            {"telefono": TELEFONO, "nombre": "Cliente de prueba"},
            force_create=True,
        )

    def _evento_mensaje(self, mensaje_id, de="operador", texto="Hola"):
        return {
            "tipo": "mensaje",
            "emitido_en": "2026-11-21T21:43:29Z",
            "numero": NUMERO,
            "conversacion": {
                "id": "conv-prueba",
                "contacto": {"telefono": TELEFONO, "nombre": "Cliente de prueba"},
            },
            "mensaje": {"id": mensaje_id, "de": de, "texto": texto, "adjuntos": []},
        }

    def _mensajes(self):
        return self.env["mail.message"].search(
            [
                ("model", "=", "discuss.channel"),
                ("res_id", "=", self.canal.id),
                ("message_type", "=", "comment"),
            ]
        )

    def test_operador_del_portal_se_publica_y_no_sale(self):
        """El caso del bucle: un `mensaje` con de=operador entra y NO llama a
        /enviar, aunque se procese sin el contexto del controlador."""
        with patch(REQUEST) as peticion:
            self.Alma._alma_procesar(self.gateway, self._evento_mensaje("p-1"))
        peticion.assert_not_called()
        nuevo = self._mensajes().filtered(lambda m: m.alma_mensaje_id == "p-1")
        self.assertEqual(len(nuevo), 1)
        self.assertEqual(nuevo.alma_origen, "operador")
        self.assertFalse(nuevo.gateway_notification_ids)

    def test_red_de_seguridad_en_send(self):
        """Si un mensaje del portal llega a `_send` por otro camino, no sale."""
        with patch(REQUEST) as peticion:
            self.Alma._alma_procesar(self.gateway, self._evento_mensaje("p-2"))
            entrado = self._mensajes().filtered(lambda m: m.alma_mensaje_id == "p-2")
            notificacion = self.env["mail.notification"].create(
                {
                    "mail_message_id": entrado.id,
                    "gateway_channel_id": self.canal.id,
                    "notification_type": "gateway",
                    "gateway_type": "alma",
                }
            )
            notificacion.send_gateway()
        peticion.assert_not_called()
        self.assertEqual(notificacion.notification_status, "canceled")

    def test_eco_de_lo_que_mando_odoo_no_se_duplica(self):
        """Odoo envia, el portal devuelve el eco con el mismo id: no se publica
        otra vez. El ACUSE con ese id si llega a su notificacion."""
        with patch(
            REQUEST,
            return_value=_respuesta(202, {"mensaje_id": "o-1", "estado": "en_cola"}),
        ) as peticion:
            self.canal.message_post(
                body="Hola en que podemos ayudarte", message_type="comment"
            )
            self.assertEqual(peticion.call_count, 1)
            antes = len(self._mensajes())
            self.Alma._alma_procesar(self.gateway, self._evento_mensaje("o-1"))
            self.assertEqual(len(self._mensajes()), antes)
            self.Alma._alma_procesar(
                self.gateway,
                {
                    "tipo": "acuse",
                    "emitido_en": "2026-11-21T21:43:40Z",
                    "numero": NUMERO,
                    "acuse": {"mensaje_id": "o-1", "estado": "entregado"},
                },
            )
            # Ni el eco ni el acuse vuelven a llamar al portal.
            self.assertEqual(peticion.call_count, 1)
        notificacion = self.env["mail.notification"].search(
            [("gateway_message_id", "=", "o-1")]
        )
        self.assertEqual(notificacion.alma_estado, "entregado")

    def test_desintegrada_no_envia(self):
        self.gateway.integrated_webhook_state = False
        with patch(REQUEST) as peticion:
            mensaje = self.canal.message_post(
                body="No debe salir", message_type="comment"
            )
        peticion.assert_not_called()
        self.assertEqual(
            mensaje.gateway_notification_ids.notification_status, "exception"
        )

    def test_posible_bucle_tiene_texto(self):
        with patch(
            REQUEST,
            return_value=_respuesta(
                429, {"alma_motivo": "posible_bucle", "error": "Frase del portal"}
            ),
        ):
            mensaje = self.canal.message_post(body="Otra vez", message_type="comment")
        notificacion = mensaje.gateway_notification_ids
        self.assertEqual(notificacion.alma_motivo, "posible_bucle")
        self.assertIn("parece un bucle", notificacion.failure_reason)

    def test_estado_de_desde_desatasca_un_envio(self):
        """/desde devuelve nuestro mensaje con su ultimo `mensaje.estado`: no
        se publica otra vez, pero su notificacion avanza."""
        with patch(
            REQUEST,
            return_value=_respuesta(202, {"mensaje_id": "o-2", "estado": "en_cola"}),
        ):
            self.canal.message_post(body="Hola", message_type="comment")
        antes = len(self._mensajes())
        evento = self._evento_mensaje("o-2")
        evento["mensaje"]["estado"] = "leido"
        with patch(REQUEST) as peticion:
            self.Alma._alma_procesar(self.gateway, evento)
        peticion.assert_not_called()
        self.assertEqual(len(self._mensajes()), antes)
        notificacion = self.env["mail.notification"].search(
            [("gateway_message_id", "=", "o-2")]
        )
        self.assertEqual(notificacion.alma_estado, "leido")


@tagged("post_install", "-at_install")
class TestAvisoEspera(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.gateway = cls.env["mail.gateway"].create(
            {
                "name": "Alma de prueba aviso",
                "token": "token-de-prueba-aviso",
                "gateway_type": "alma",
                "alma_url": "https://portal.invalid",
                "alma_numero": NUMERO,
                "member_ids": [(6, 0, [cls.env.ref("base.user_admin").id])],
            }
        )
        cls.canal = cls.env["mail.gateway.alma"]._get_channel(
            cls.gateway, TELEFONO, {"telefono": TELEFONO}, force_create=True
        )

    def test_avisa_solo_al_entrar_en_espera(self):
        Usuarios = type(self.env["res.users"])
        espera = {"relevo": "humano", "asignado_a": None, "espera": True}
        with patch.object(Usuarios, "_bus_send") as aviso:
            self.canal._alma_aplicar_estado(espera, _fecha("2026-11-21T22:00:00Z"))
            self.assertEqual(aviso.call_count, 1)
            self.assertEqual(aviso.call_args.args[0], "simple_notification")
            # Otro evento que sigue en espera: no vuelve a avisar.
            self.canal._alma_aplicar_estado(espera, _fecha("2026-11-21T22:01:00Z"))
            self.assertEqual(aviso.call_count, 1)


@tagged("post_install", "-at_install")
class TestOrigenDeLosAdjuntos(TransactionCase):
    """El enlace de un adjunto sale del dominio por el que llama el portal,
    no de `web.base.url`: el portal solo descarga del Odoo registrado."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.gateway = cls.env["mail.gateway"].create(
            {
                "name": "Alma de prueba origen",
                "token": "token-de-prueba-origen",
                "gateway_type": "alma",
                "alma_url": "https://portal.invalid",
                "alma_numero": NUMERO,
            }
        )
        cls.fichero = cls.env["ir.attachment"].create(
            {"name": "presupuesto.pdf", "raw": b"%PDF-1.4 prueba"}
        )
        cls.canal = cls.env["mail.gateway.alma"]._get_channel(
            cls.gateway,
            TELEFONO,
            {"telefono": TELEFONO, "nombre": "Cliente de prueba"},
            force_create=True,
        )

    def test_manda_el_origen_registrado(self):
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("web.base.url", "https://otro-dominio.invalid")
        self.gateway._gts_recordar_origen("https://odoo-registrado.invalid")
        adjuntos = self.env["mail.gateway.alma"]._alma_adjuntos(
            self.gateway, self.fichero
        )
        self.assertEqual(len(adjuntos), 1)
        self.assertEqual(adjuntos[0]["mime"], "application/pdf")
        self.assertTrue(
            adjuntos[0]["url"].startswith(
                f"https://odoo-registrado.invalid/web/content/{self.fichero.id}?"
            )
        )

    def test_sin_evento_usa_la_url_de_entrada(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "web.base.url", "https://base.invalid"
        )
        adjuntos = self.env["mail.gateway.alma"]._alma_adjuntos(
            self.gateway, self.fichero
        )
        self.assertTrue(adjuntos[0]["url"].startswith("https://base.invalid/"))

    def test_nota_interna_no_sale(self):
        """«/nota» se queda en Odoo: sin notificación de pasarela, sin
        llamar al portal, como nota y con el aviso de que el cliente no la
        ve. Un compañero mencionado entra en la conversación."""
        companero = self.env["res.users"].create(
            {"name": "Técnico de prueba", "login": "tecnico-nota@example.com"}
        )
        with patch(REQUEST) as peticion:
            nota = self.canal.message_post(
                body="<p>/nota mira esto</p>",
                message_type="comment",
                partner_ids=companero.partner_id.ids,
            )
        peticion.assert_not_called()
        self.assertFalse(nota.gateway_notification_ids)
        self.assertEqual(nota.subtype_id, self.env.ref("mail.mt_note"))
        self.assertIn("Nota interna", str(nota.body))
        self.assertNotIn("/nota", str(nota.body))
        self.assertIn(companero.partner_id, self.canal.channel_member_ids.partner_id)
        self.assertIn(companero.partner_id, nota.partner_ids)

    def test_la_de_un_companero_no_se_contesta(self):
        """Asignada a otra persona: escribir al cliente da error y no llama
        al portal; una nota interna sí se puede."""
        self.canal.sudo().write(
            {"alma_relevo": "humano", "alma_asignado_a": "otra@example.com"}
        )
        self.assertEqual(self.canal.alma_cola, "asignada")
        with patch(REQUEST) as peticion:
            with self.assertRaises(UserError):
                self.canal.message_post(body="<p>Hola</p>", message_type="comment")
            nota = self.canal.message_post(
                body="<p>/nota te escribe otra vez</p>", message_type="comment"
            )
        peticion.assert_not_called()
        self.assertIn("Nota interna", str(nota.body))

    def test_la_banda_roja_se_va_al_comprobar_la_cuenta(self):
        """Tras recargar, si nadie escribe, el corte no se iba nunca
        (GTS Racing, 10-12-2026). Ahora se pregunta GET /api/odoo/cuenta."""
        self.gateway._alma_aplicar_corte(
            {"cortada": True, "corte_motivo": "sin_creditos", "corte_titulo": "Sin"}
        )
        self.assertTrue(self.gateway._gts_datos_corte()["gts_cortada"])
        cuenta = {
            "cortada": False,
            "saldo_bono": 6,
            "saldo_plan": 0,
            "consumido_periodo": 0,
            "saldo_disponible": 6,
            "codigo_recarga": "REC-LD8L-94MJ",
        }
        with patch(REQUEST, return_value=_respuesta(200, cuenta)) as peticion:
            self.gateway._gts_comprobar_cuenta()
        self.assertIn("/api/odoo/cuenta", peticion.call_args.args[1])
        datos = self.gateway._gts_datos_corte()
        self.assertFalse(datos["gts_cortada"])
        self.assertEqual(datos["gts_codigo_recarga"], "REC-LD8L-94MJ")
        self.assertIn("Disponible 6", datos["gts_saldo_texto"])

    def test_un_saldo_desconocido_no_se_pinta_como_cero(self):
        cuenta = {"cortada": True, "saldo_bono": None, "saldo_disponible": None}
        with patch(REQUEST, return_value=_respuesta(200, cuenta)):
            self.gateway._gts_comprobar_cuenta()
        self.assertFalse(self.gateway._gts_datos_corte()["gts_saldo_texto"])

    def test_saldo_sin_historico_de_consumo(self):
        """La pantalla Saldo sale aunque el portal aún no tenga /consumo."""
        cuenta = {
            "cortada": False,
            "saldo_disponible": 6,
            "codigo_recarga": "REC-LD8L-94MJ",
            "url_recarga": "https://tienda.invalid/creditos",
        }
        respuestas = [_respuesta(200, cuenta), _respuesta(404, {"error": "no"})]
        with patch(REQUEST, side_effect=respuestas):
            datos = self.env["mail.gateway"].gts_saldo(comprobar=True)
        mia = next(c for c in datos["cuentas"] if c["id"] == self.gateway.id)
        self.assertEqual(mia["saldo_disponible"], 6)
        self.assertFalse(datos["consumo"])
        self.assertEqual(datos["url_tienda"], "https://tienda.invalid/creditos")

    def test_sin_asignado_a_se_conserva_el_dueno(self):
        """Sin la clave, el portal no sabe quién es: se conserva el dueño.
        Con `null`, no la lleva nadie (Carlos, 10-12-2026)."""
        canal = self.canal
        canal._alma_aplicar_estado(
            {"relevo": "humano", "asignado_a": "david@example.com"},
            _fecha("2026-12-10T13:53:00Z"),
        )
        canal._alma_aplicar_estado(
            {"relevo": "humano", "espera": True}, _fecha("2026-12-10T16:28:53Z")
        )
        self.assertEqual(canal.alma_asignado_a, "david@example.com")
        canal._alma_aplicar_estado(
            {"relevo": "humano", "asignado_a": None, "espera": True},
            _fecha("2026-12-10T16:30:00Z"),
        )
        self.assertFalse(canal.alma_asignado_a)

    def test_reconectar_crea_y_cierra_la_actividad(self):
        """El primer `reconectar: true` rompía: mail.gateway no tenía
        mail.thread y mail.activity llama a `message_subscribe`."""
        self.gateway.alma_responsable_id = self.env.ref("base.user_admin")
        self.gateway._alma_aplicar_reconectar(True, "Token caducado")
        self.assertEqual(len(self.gateway.activity_ids), 1)
        self.gateway._alma_aplicar_reconectar(False, False)
        self.assertFalse(self.gateway.activity_ids)
