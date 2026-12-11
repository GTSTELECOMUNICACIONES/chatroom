"""Fechas para los datos de WhatsApp y para lo programado, en la hora de
quien lo lee y en español. Sin modelos: lo usan la plantilla, la conversación
nueva, el comunicado y el que se repite.
"""

from datetime import date, datetime

import pytz

# FECHAS EN LOS DATOS (David, 11-12-2026): «sábado 13/12 a las 10:00».
# Un Datetime de Odoo está guardado en UTC y sin zona; puesto «tal cual» en
# un WhatsApp sale «2026-12-13 09:00:00», una hora antes en invierno. Los
# nombres de los días van escritos aquí y no con babel: la plantilla está
# aprobada en español y el día tiene que salir en español aunque quien la
# mande tenga Odoo en otro idioma.
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
FORMATOS_FECHA = ("fecha_hora", "fecha")
ZONA_POR_DEFECTO = "Europe/Madrid"


def zona_horaria(env, nombre=None):
    """La zona que se pide; si no, la del usuario; si no, la de la empresa;
    si no, Madrid. Nunca UTC: nadie lee la hora en UTC."""
    for candidata in (
        nombre,
        env.user.tz,
        env.company.partner_id.tz,
        ZONA_POR_DEFECTO,
    ):
        if candidata:
            try:
                return pytz.timezone(candidata)
            except pytz.UnknownTimeZoneError:
                continue
    return pytz.timezone(ZONA_POR_DEFECTO)


def fecha_en_espanol(env, valor, solo_dia=False, zona=None):
    """«sábado 13/12 a las 10:00» (o «sábado 13/12» con `solo_dia`), en la
    hora local. Un Date no lleva hora: sale solo el día. Cualquier otra
    cosa da vacío."""
    if isinstance(valor, datetime):
        local = pytz.utc.localize(valor).astimezone(zona or zona_horaria(env))
        dia = f"{DIAS[local.weekday()]} {local:%d/%m}"
        return dia if solo_dia else f"{dia} a las {local:%H:%M}"
    if isinstance(valor, date):
        return f"{DIAS[valor.weekday()]} {valor:%d/%m}"
    return ""
