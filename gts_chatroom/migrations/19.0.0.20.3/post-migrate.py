from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """El «NONE» de Meta (= sin rechazo) que se guardó como motivo."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["gts.chatroom.plantilla"].with_context(active_test=False).search(
        [("motivo", "=ilike", "none")]
    ).write({"motivo": False})
