{
    "name": "Alma ChatRoom · Tickets de Helpdesk (Community)",
    "summary": "Crea un ticket desde la conversación o la vincula a uno abierto; "
    "historial copiado y horas imputadas al ticket",
    "description": """
ATENDER LOS TICKETS POR WHATSAPP.

Desde la cabecera del chat, «Vincular»: un ticket nuevo del cliente (con el
equipo y el asunto ya puestos) o uno de sus tickets abiertos. Lo hablado se
copia al historial del ticket como nota interna, sin mandarle correo al
cliente, y cada mensaje nuevo también, hasta dar la conversación por
resuelta o cerrar el ticket.

Al darla por resuelta, o con «Imputar horas», las horas van a los partes del
ticket, como si se apuntaran a mano en él.

En el ticket, un botón con sus conversaciones.

Edición: SOLO Community. Usa el servicio de asistencia de la OCA
(helpdesk_mgmt) con sus partes de horas (helpdesk_mgmt_timesheet). La pareja
para Enterprise es «Alma ChatRoom · Tickets de Helpdesk (Enterprise)»: no se
instalan las dos.
""",
    "version": "19.0.1.0.0",
    "category": "Productivity/Discuss",
    "author": "GTS Telecomunicaciones",
    "website": "https://github.com/GTSTELECOMUNICACIONES/chatroom",
    # Depende del ChatRoom, que es AGPL-3.
    "license": "AGPL-3",
    "depends": ["gts_chatroom_vinculo", "helpdesk_mgmt_timesheet"],
    "data": [
        "wizards/gts_chatroom_vincular_views.xml",
        "views/helpdesk_ticket_views.xml",
    ],
}
