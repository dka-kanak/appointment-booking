# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Pre-migration for WP2-E-4-X delivery deduplication index."""


def migrate(cr, version):
    """Verify no (notification_id, channel) duplicates exist and drop legacy index."""
    cr.execute(
        """
        SELECT notification_id, channel, count(*)
        FROM appointment_notification_delivery
        GROUP BY notification_id, channel
        HAVING count(*) > 1
        LIMIT 5
        """
    )
    duplicates = cr.fetchall()
    if duplicates:
        raise RuntimeError(
            "Cannot create unique index on appointment_notification_delivery "
            "(notification_id, channel): existing duplicate rows found: %r"
            % (duplicates,)
        )
    cr.execute(
        "DROP INDEX IF EXISTS "
        "appointment_notification_delivery_delivery_key_uniq"
    )
    cr.execute(
        "DELETE FROM ir_model_constraint "
        "WHERE name = 'appointment_notification_delivery_delivery_key_uniq'"
    )
