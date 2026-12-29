# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Owner/Manager dashboard KPIs (Batch 2.1, PRD §4.1).

A transient, read-only aggregation model. Every figure is computed
through the ORM as the current user, so the existing business-level
record rules (and the staff-level booking restriction) apply to all
counts and sums: a manager aggregates only assigned businesses, a
staff reader only their own appointments. No data is stored; opening
the dashboard recomputes from live bookings.

Accounting semantics (PRD §9.2/§15): ``today_booking_value`` is the
sum of ``total_amount`` over today's eligible bookings -- booking
value, **not** collected revenue. ``today_paid_value`` sums bookings
whose ``payment_status`` is ``paid`` (online-verified or confirmed
via the controlled Mark as Paid transition) and is labelled
"Recorded Paid Booking Value"; it does not imply independently
verified cash collection. Monetary sums are always grouped by
currency and never combined across currencies.
"""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from odoo import api, fields, models
from odoo.fields import Domain

# Statuses whose bookings carry no booking value for KPI purposes.
_VALUE_EXCLUDED_STATUSES = ('cancelled', 'rejected', 'no_show', 'draft')
# Statuses that are no longer "upcoming" (mirrors the existing
# booking search-view upcoming filter).
_UPCOMING_TERMINAL_STATUSES = ('completed', 'cancelled', 'no_show', 'rejected')


class AppointmentDashboard(models.TransientModel):
    _name = 'appointment.dashboard'
    _description = 'Appointment Booking Dashboard'

    today_total = fields.Integer(
        string='Total Appointments Today',
        compute='_compute_kpis', readonly=True)
    today_confirmed = fields.Integer(
        string='Confirmed Today', compute='_compute_kpis', readonly=True)
    today_pending = fields.Integer(
        string='Pending Today', compute='_compute_kpis', readonly=True)
    today_completed = fields.Integer(
        string='Completed Today', compute='_compute_kpis', readonly=True)
    today_cancelled = fields.Integer(
        string='Cancelled Today', compute='_compute_kpis', readonly=True)
    today_upcoming = fields.Integer(
        string='Upcoming Appointments',
        compute='_compute_kpis', readonly=True)
    total_customers = fields.Integer(
        string='Total Customers',
        help='Exact count of distinct customers with at least one '
             'booking in the businesses accessible to the current user.',
        compute='_compute_kpis', readonly=True)
    today_booking_value = fields.Char(
        string="Today's Booking Value (not collected revenue)",
        compute='_compute_kpis', readonly=True)
    today_paid_value = fields.Char(
        string='Recorded Paid Booking Value Today',
        compute='_compute_kpis', readonly=True)

    @staticmethod
    def _business_today(tz_name, now=None):
        try:
            tz = ZoneInfo(tz_name or 'UTC')
        except Exception:
            tz = ZoneInfo('UTC')
        base = now or datetime.now(timezone.utc)
        return base.astimezone(tz).date()

    def _today_domain(self, date_operator='=', statuses_in=None,
                      statuses_not_in=None):
        """Domain matching the business-local today per accessible business."""
        businesses = self.env['appointment.business'].search([])
        domains = []
        for business in businesses:
            today = self._business_today(business.timezone)
            domain = [('business_id', '=', business.id),
                      ('appointment_date', date_operator, today)]
            if statuses_in:
                domain.append(('booking_status', 'in', statuses_in))
            if statuses_not_in:
                domain.append(('booking_status', 'not in', statuses_not_in))
            domains.append(domain)
        if not domains:
            return [('id', '=', 0)]
        # Proper OR-of-ANDs composition (a flat '|' prefix fold would
        # mis-parse as ((a OR b) AND c AND d) for >1 business).
        return list(Domain.OR(domains))

    def _sum_by_currency(self, domain):
        # Search (record rules apply) and sum per currency in Python:
        # currencies are never combined into a single total.
        bookings = self.env['appointment.booking'].search(domain)
        totals = {}
        for booking in bookings:
            currency = booking.currency_id
            key = currency.id if currency else None
            name = currency.name if currency else '-'
            amount, _label = totals.get(key, (0.0, name))
            totals[key] = (amount + (booking.total_amount or 0.0), name)
        if not totals:
            return '—'
        parts = sorted(totals.values(), key=lambda item: item[1])
        return ' · '.join(f'{name} {amount:,.2f}' for amount, name in parts)

    @api.depends()
    def _compute_kpis(self):
        Booking = self.env['appointment.booking']
        today = self._today_domain('=')
        for dashboard in self:
            dashboard.today_total = Booking.search_count(today)
            dashboard.today_confirmed = Booking.search_count(
                today + [('booking_status', '=', 'confirmed')])
            dashboard.today_pending = Booking.search_count(
                today + [('booking_status', '=', 'pending_confirmation')])
            dashboard.today_completed = Booking.search_count(
                today + [('booking_status', '=', 'completed')])
            dashboard.today_cancelled = Booking.search_count(
                today + [('booking_status', '=', 'cancelled')])
            dashboard.today_upcoming = Booking.search_count(
                self._today_domain(
                    '>=', statuses_not_in=_UPCOMING_TERMINAL_STATUSES))
            # Exact distinct customers across accessible bookings.
            customer_ids = Booking.search([]).mapped('customer_id').ids
            dashboard.total_customers = len(set(customer_ids))
            value_domain = today + [
                ('booking_status', 'not in', _VALUE_EXCLUDED_STATUSES)]
            dashboard.today_booking_value = self._sum_by_currency(value_domain)
            dashboard.today_paid_value = self._sum_by_currency(
                value_domain + [('payment_status', '=', 'paid')])
