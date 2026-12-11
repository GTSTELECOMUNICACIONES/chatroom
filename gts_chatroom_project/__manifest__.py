{
    "name": "Alma ChatRoom · Proyectos",
    "summary": "Vincula una conversación a una tarea de un proyecto e imputa "
    "allí las horas de la atención",
    "description": """
UNA CONVERSACIÓN DEL CHATROOM, ATADA A UNA TAREA.

Desde la cabecera del chat, «Vincular»: se elige el proyecto del cliente y la
tarea (o se crea una). Lo hablado se copia al historial de la tarea, y cada
mensaje nuevo también, hasta que la conversación se da por resuelta.

Al darla por resuelta, o con «Imputar horas», se apuntan las horas en el
parte de esa tarea. Odoo enseña una estimación del tiempo de conversación,
pero la cifra la pone quien atendió: no se imputa nada sin confirmar.

En la tarea y en el proyecto, un botón con todas sus conversaciones.

Es también la base de «Alma ChatRoom · Tickets»: en Odoo los partes de horas
de los tickets cuelgan de un proyecto.
""",
    "version": "19.0.1.0.0",
    "category": "Discuss",
    "author": "GTS Telecomunicaciones",
    "website": "https://github.com/GTSTELECOMUNICACIONES/chatroom",
    # Depende del ChatRoom, que es AGPL-3.
    "license": "AGPL-3",
    "depends": ["gts_chatroom", "hr_timesheet"],
    "data": [
        "security/ir.model.access.csv",
        "wizards/gts_chatroom_vincular_views.xml",
        "wizards/gts_chatroom_imputar_views.xml",
        "views/project_views.xml",
    ],
}
