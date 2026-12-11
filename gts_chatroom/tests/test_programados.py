"""Comunicados programados y los que se repiten (David, 11-12-2026), y las
fechas en los datos de una plantilla.

Sin red y sin commit: el POST va en `postcommit` y en una prueba no hay
commit, así que aquí se comprueba hasta «Enviando», que es lo que decide si
sale. Lo que comprueba los teléfonos se sustituye donde estorba: el
teléfono de prueba es ficticio y no pasa la validación.
"""

from datetime import date, datetime, timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.gts_chatroom.models.fechas import fecha_en_espanol
from odoo.addons.gts_chatroom.models.gts_chatroom_comunicado import (
    GtsChatroomComunicado,
)
from odoo.addons.gts_chatroom.models.gts_chatroom_plantilla_alta import (
    valor_de_campo,
)

NUMERO = "15555550100"


@tagged("post_install", "-at_install")
class TestProgramados(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.tz = "Europe/Madrid"
        cls.gateway = cls.env["mail.gateway"].create(
            {
                "name": "Alma de prueba (programados)",
                "token": "token-de-prueba-programados",
                "gateway_type": "alma",
                "alma_url": "https://portal.invalid",
                "alma_numero": NUMERO,
            }
        )
        cls.gateway.integrated_webhook_state = "integrated"
        cls.plantilla = cls.env["gts.chatroom.plantilla"].create(
            {
                "name": "plazas_reservadas",
                "alma_id": "plantilla-prueba-1",
                "gateway_id": cls.gateway.id,
                "cuerpo": "Hola, tus plazas están reservadas. {{1}} Gracias.",
                "variables_cuerpo": 1,
                "se_puede_enviar": True,
            }
        )
        cls.cliente = cls.env["res.partner"].create({"name": "Cliente de prueba"})
        cls.serie = cls.env["gts.chatroom.comunicado.serie"].create(
            {
                "name": "Plazas",
                "gateway_id": cls.gateway.id,
                "plantilla_id": cls.plantilla.id,
                "partner_ids": [(6, 0, cls.cliente.ids)],
                "martes": True,
                "hora": 17.0,
                "tz": "Europe/Madrid",
                "fecha_inicio": date(2026, 12, 1),
                "por_delante": 3,
            }
        )
        cls.serie.dato_ids.valor = "Nos vemos el fin de semana."

    # -- fechas ---------------------------------------------------------

    def test_fecha_en_espanol(self):
        # 09:00 UTC del 13-12-2026 son las 10:00 en Madrid, y es domingo.
        self.assertEqual(
            fecha_en_espanol(self.env, datetime(2026, 12, 13, 9, 0)),
            "domingo 13/12 a las 10:00",
        )
        self.assertEqual(
            fecha_en_espanol(self.env, datetime(2026, 12, 13, 9, 0), solo_dia=True),
            "domingo 13/12",
        )
        # Un Date no tiene hora: solo el día.
        self.assertEqual(fecha_en_espanol(self.env, date(2026, 12, 12)), "sábado 12/12")

    def test_valor_de_campo_formatos(self):
        cuando = datetime(2026, 7, 4, 8, 30)  # verano: UTC+2
        socio = self.cliente
        socio.env.cr.execute(
            "UPDATE res_partner SET write_date = %s WHERE id = %s", [cuando, socio.id]
        )
        socio.invalidate_recordset(["write_date"])
        self.assertEqual(
            valor_de_campo(socio, "write_date", "fecha_hora"),
            "sábado 04/07 a las 10:30",
        )
        self.assertEqual(valor_de_campo(socio, "write_date", "fecha"), "sábado 04/07")
        # Los formatos de antes no cambian.
        self.assertEqual(valor_de_campo(socio, "write_date"), str(cuando))
        self.assertEqual(valor_de_campo(socio, "name", "nombre_pila"), socio.name)

    # -- la serie -------------------------------------------------------

    def test_proximas_en_hora_local(self):
        desde = datetime(2026, 12, 11, 12, 0)  # viernes
        proximas = self.serie._proximas(2, desde)
        # Martes 15 y 22 a las 17:00 de Madrid = 16:00 UTC en invierno.
        self.assertEqual(
            proximas,
            [
                (date(2026, 12, 15), datetime(2026, 12, 15, 16, 0)),
                (date(2026, 12, 22), datetime(2026, 12, 22, 16, 0)),
            ],
        )

    def test_activar_prepara_y_no_duplica(self):
        self.serie.accion_activar()
        programadas = self.serie.edicion_ids.filtered(lambda c: c.state == "programado")
        self.assertEqual(len(programadas), 3)
        self.assertEqual(
            programadas.mapped("dato_ids.valor"), ["Nos vemos el fin de semana."] * 3
        )
        self.assertFalse(any(programadas.mapped("personalizada")))
        # Volver a generar no crea otra edición para el mismo día.
        self.serie._generar()
        self.assertEqual(len(self.serie.edicion_ids), 3)

    def test_tocar_una_edicion_no_toca_las_demas(self):
        self.serie.accion_activar()
        primera, *resto = self.serie.edicion_ids.sorted("programado_para")
        primera.dato_ids.valor = "¡Y feliz Navidad!"
        self.assertTrue(primera.personalizada)
        # Cambiar la serie rehace las que nadie tocó, no la de Navidad.
        self.serie.write(
            {"dato_ids": [(1, self.serie.dato_ids.id, {"valor": "Os esperamos."})]}
        )
        self.serie.invalidate_recordset(["edicion_ids"])
        self.assertTrue(primera.exists())
        self.assertEqual(primera.dato_ids.valor, "¡Y feliz Navidad!")
        otras = self.serie.edicion_ids - primera
        self.assertEqual(len(otras), 2)
        self.assertEqual(set(otras.mapped("dato_ids.valor")), {"Os esperamos."})
        self.assertFalse(any(r.exists() for r in resto))

    def test_dato_invalido_no_se_guarda_en_una_programada(self):
        self.serie.accion_activar()
        edicion = self.serie.edicion_ids[:1]
        with self.assertRaises(UserError):
            edicion.dato_ids.valor = "dos\tcolumnas"

    def test_saltar_una_semana(self):
        self.serie.accion_activar()
        primera = self.serie.edicion_ids.sorted("programado_para")[:1]
        primera.accion_desprogramar()
        self.assertEqual(primera.state, "borrador")
        self.serie._generar()
        dias = self.serie.edicion_ids.mapped("edicion_dia")
        self.assertEqual(len(dias), len(set(dias)), "un día no se repite")

    def test_pausar(self):
        self.serie.accion_activar()
        tocada = self.serie.edicion_ids[:1]
        tocada.dato_ids.valor = "Solo esta."
        self.serie.accion_pausar()
        self.serie.invalidate_recordset(["edicion_ids"])
        self.assertEqual(self.serie.edicion_ids, tocada)
        self.assertEqual(tocada.state, "programado")

    # -- el envío programado ---------------------------------------------

    def _programado(self, hace):
        return self.env["gts.chatroom.comunicado"].create(
            {
                "name": "Programado de prueba",
                "gateway_id": self.gateway.id,
                "plantilla_id": self.plantilla.id,
                "partner_ids": [(6, 0, self.cliente.ids)],
                "dato_ids": [(0, 0, {"posicion": 1, "valor": "Hasta luego."})],
                "state": "programado",
                "programado_para": fields.Datetime.now() - hace,
                "programado_por_id": self.env.uid,
            }
        )

    def test_programado_a_su_hora_pasa_a_enviando(self):
        comunicado = self._programado(timedelta(minutes=1))
        with patch.object(GtsChatroomComunicado, "_comprobar_antes_de_enviar"):
            comunicado._enviar_programado(fields.Datetime.now())
        self.assertEqual(comunicado.state, "enviando")
        self.assertEqual(comunicado.enviado_por_id, self.env.user)

    def test_programado_con_retraso_no_sale(self):
        comunicado = self._programado(timedelta(hours=5))
        comunicado._enviar_programado(fields.Datetime.now())
        self.assertEqual(comunicado.state, "error")

    def test_plantilla_retirada_no_sale(self):
        comunicado = self._programado(timedelta(minutes=1))
        self.plantilla.se_puede_enviar = False
        comunicado._enviar_programado(fields.Datetime.now())
        self.assertEqual(comunicado.state, "error")
