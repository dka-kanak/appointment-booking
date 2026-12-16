# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Appointment Booking global settings.

Exposes operational configuration through Odoo Settings so administrators can
tune reminder offsets, delivery retry behavior and cron intervals without code
changes. All values are stored in ir.config_parameter and consumed at runtime
by the corresponding service models.
"""

import logging
import math
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    # ------------------------------------------------------------------
    # Booking reminders
    # ------------------------------------------------------------------
    reminder_offset_hours = fields.Char(
        string='Reminder Offsets (hours)',
        config_parameter='knk_appointment_booking.reminder_offset_hours',
        default='24,2,0.5',
        help="Comma-separated list of hour offsets before an appointment when "
             "reminder notifications are created (e.g. 24,2,0.5). Offsets must "
             "be positive, unique, and listed in descending order.",
    )
    reminder_cron_interval_minutes = fields.Integer(
        string='Reminder Cron Interval (minutes)',
        config_parameter='knk_appointment_booking.reminder_cron_interval_minutes',
        default=15,
        help="How often the reminder processing cron runs, in minutes.",
    )

    # ------------------------------------------------------------------
    # Notification delivery
    # ------------------------------------------------------------------
    delivery_max_attempts = fields.Integer(
        string='Delivery Max Attempts',
        config_parameter='knk_appointment_booking.delivery_max_attempts',
        default=5,
        help="Maximum number of delivery attempts before a notification "
             "delivery is marked terminally failed.",
    )
    delivery_max_backoff_seconds = fields.Integer(
        string='Delivery Max Backoff (seconds)',
        config_parameter='knk_appointment_booking.delivery_max_backoff_seconds',
        default=3600,
        help="Maximum backoff delay between delivery retry attempts, in "
             "seconds.",
    )
    delivery_cron_interval_minutes = fields.Integer(
        string='Delivery Cron Interval (minutes)',
        config_parameter='knk_appointment_booking.delivery_cron_interval_minutes',
        default=5,
        help="How often the delivery processing cron runs, in minutes.",
    )

    # ------------------------------------------------------------------
    # Payment hold (PRD §9.6, Group B)
    # ------------------------------------------------------------------
    payment_hold_minutes = fields.Integer(
        string='Payment Hold Duration (minutes)',
        config_parameter='knk_appointment_booking.payment_hold_minutes',
        default=10,
        help="Default hold duration for online (pending_payment) bookings. "
             "The hold stops blocking availability at expiry without changing "
             "the booking status. Configurable default 10 minutes (PRD §9.6).")

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------
    @api.constrains('reminder_offset_hours')
    def _check_reminder_offsets(self):
        for record in self:
            if not record.reminder_offset_hours or \
                    not record.reminder_offset_hours.strip():
                raise ValidationError(
                    _('Reminder offsets must not be empty.'))
            parts = [p.strip() for p in record.reminder_offset_hours.split(',')]
            if not parts or any(not p for p in parts):
                raise ValidationError(
                    _('Reminder offsets must not contain empty entries.'))
            offsets = []
            for p in parts:
                try:
                    val = float(p)
                except ValueError:
                    raise ValidationError(
                        _('Reminder offset "%s" is not a valid number.') % p)
                if not math.isfinite(val):
                    raise ValidationError(
                        _('Reminder offsets must be finite (got %s).') % p)
                if val <= 0:
                    raise ValidationError(
                        _('Reminder offsets must be positive (got %s).') % p)
                offsets.append(val)
            if len(offsets) != len(set(offsets)):
                raise ValidationError(
                    _('Reminder offsets must be unique.'))
            if offsets != sorted(offsets, reverse=True):
                raise ValidationError(
                    _('Reminder offsets must be in descending order.'))

    @api.constrains('reminder_cron_interval_minutes')
    def _check_reminder_cron_interval(self):
        for record in self:
            value = record.reminder_cron_interval_minutes
            if value is not None and (value < 1 or value > 1440):
                raise ValidationError(
                    _('Reminder cron interval must be between 1 and 1440 '
                      'minutes.'))

    @api.constrains('delivery_max_attempts')
    def _check_delivery_max_attempts(self):
        for record in self:
            value = record.delivery_max_attempts
            if value is not None and (value < 1 or value > 20):
                raise ValidationError(
                    _('Delivery max attempts must be between 1 and 20.'))

    @api.constrains('delivery_max_backoff_seconds')
    def _check_delivery_max_backoff(self):
        for record in self:
            value = record.delivery_max_backoff_seconds
            if value is not None and (value < 60 or value > 86400):
                raise ValidationError(
                    _('Delivery max backoff must be between 60 and 86400 '
                      'seconds.'))

    @api.constrains('delivery_cron_interval_minutes')
    def _check_delivery_cron_interval(self):
        for record in self:
            value = record.delivery_cron_interval_minutes
            if value is not None and (value < 1 or value > 60):
                raise ValidationError(
                    _('Delivery cron interval must be between 1 and 60 '
                      'minutes.'))

    @api.constrains('payment_hold_minutes')
    def _check_payment_hold_minutes(self):
        for record in self:
            value = record.payment_hold_minutes
            if value is not None and (value < 1 or value > 10080):
                raise ValidationError(
                    _('Payment hold duration must be between 1 and 10080 '
                      'minutes (7 days).'))

    # ------------------------------------------------------------------
    # Cron synchronization
    # ------------------------------------------------------------------
    def set_values(self):
        super().set_values()
        self._sync_cron_intervals()

    def _sync_cron_intervals(self):
        """Synchronize configured cron intervals to ir.cron records.

        Identifies cron records by their external ID and updates only the
        interval_number and interval_type fields. Preserves active state and
        avoids unnecessary writes.
        """
        IrCron = self.env['ir.cron'].sudo()

        cron_specs = [
            ('knk_appointment_booking.ir_cron_process_notification_reminders',
             'reminder_cron_interval_minutes'),
            ('knk_appointment_booking.ir_cron_process_notification_deliveries',
             'delivery_cron_interval_minutes'),
        ]

        for xml_id, field_name in cron_specs:
            cron = self.env.ref(xml_id, raise_if_not_found=False)
            if not cron:
                _logger.warning(
                    'Cannot update cron interval for %s: XML id not found.',
                    xml_id)
                continue
            cron = IrCron.browse(cron.id)
            field_value = getattr(self, field_name)
            if field_value is None:
                continue
            new_interval = int(field_value)
            if cron.interval_number == new_interval and \
                    cron.interval_type == 'minutes':
                continue
            cron.write({
                'interval_number': new_interval,
                'interval_type': 'minutes',
            })
