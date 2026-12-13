{
    "name": "Alma ChatRoom · Vínculos",
    "summary": "Pieza común de los módulos puente: ata una conversación a una "
    "ficha de Odoo y copia allí lo hablado",
    "description": """
LO COMÚN A LOS MÓDULOS PUENTE (Tickets, Proyectos, y los que vengan).

No se instala sola: la trae el módulo puente que se instale. El ChatRoom base
no sabe nada de esto, y desinstalar los puentes lo deja como estaba.

- Ata una conversación a una ficha (un ticket, una tarea) y, mientras esté
  activo, copia cada mensaje a su historial como nota interna, sin mandar
  correo a nadie.
- Deja de copiar al dar la conversación por resuelta o al cerrar la ficha.
- «Vincular» e «Imputar horas» en la cabecera del chat; al dar por resuelta
  una conversación vinculada, pregunta si se imputan horas.
""",
    "version": "19.0.1.0.0",
    "category": "Productivity/Discuss",
    "author": "GTS Telecomunicaciones",
    "website": "https://github.com/GTSTELECOMUNICACIONES/chatroom",
    # Depende del ChatRoom, que es AGPL-3.
    "license": "AGPL-3",
    "depends": ["gts_chatroom"],
    "data": [
        "security/ir.model.access.csv",
        "views/vinculos_views.xml",
        "wizards/gts_chatroom_vincular_views.xml",
        "wizards/gts_chatroom_imputar_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "gts_chatroom_vinculo/static/src/vinculo.js",
        ],
    },
}
