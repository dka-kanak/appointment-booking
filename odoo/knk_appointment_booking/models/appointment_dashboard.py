# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Owner/Manager dashboard KPI and OWL data provider (PRD §4.1, §9.2, §15).

The legacy computed fields remain available for the fallback form view.
The OWL client action consumes ``get_dashboard_data()``, which is executed
through the current user's ORM environment: business/booking record rules
always apply. No data is persisted. Booking Value is not collected revenue;
Currency totals are always returned as separate buckets.
"""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain

# Statuses whose bookings carry no booking value for KPI purposes.
_VALUE_EXCLUDED_STATUSES = ('cancelled', 'rejected', 'no_show', 'draft')
# Statuses that are no longer "upcoming" (mirrors the booking search filter).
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

    # ------------------------------------------------------------------
    # Structured OWL data contract
    # ------------------------------------------------------------------

    @staticmethod
    def _format_currency_value(amount, currency):
        if not currency:
            return '—'
        return f'{currency.name} {amount:,.2f}'

    @staticmethod
    def _summarize_currency_rows(rows, fallback_empty=True):
        """Convert read_group currency rows to JSON-safe value buckets."""
        buckets = []
        for currency, amount in rows or []:
            if not currency:
                continue
            amount = float(amount or 0.0)
            buckets.append({
                'currency_id': currency.id,
                'currency_name': currency.name,
                'symbol': currency.symbol or currency.name,
                'amount': amount,
                'formatted': AppointmentDashboard._format_currency_value(
                    amount, currency),
            })
        buckets.sort(key=lambda item: (item['currency_name'], item['currency_id']))
        return buckets if buckets or not fallback_empty else []

    def _accessible_businesses_domain(self):
        # Only businesses where the current user is an assigned manager are
        # returned. A manager of A who is merely staff of B must not see B's
        # bookings on the Dashboard. Record rules apply; no sudo() here.
        BookingService = self.env['appointment.booking.service']
        businesses = self.env['appointment.business'].search([])
        return businesses.filtered(
            lambda b: BookingService._business_actor_kind(b)
            == BookingService._ACTOR_MANAGER_ADMIN
        )

    @api.model
    def get_dashboard_data(self, filters=None):
        """Return a stable, JSON-serializable payload for the OWL Dashboard.

        Filters are deliberately narrow and validated server-side. The
        frontend cannot widen the current user's accessible businesses.
        """
        filters = filters or {}
        if not isinstance(filters, dict):
            raise ValidationError('Dashboard filters must be an object.')
        self.check_access('read')
        # Access to the Dashboard model itself is verified by the ACL. The
        # record rules on businesses/bookings are evaluated below.

        range_key = (filters.get('range') or 'today').strip().lower()
        valid_ranges = {
            'today', 'yesterday', 'last_7_days', 'last_30_days',
            'this_month', 'custom',
        }
        if range_key not in valid_ranges:
            raise ValidationError('Invalid Dashboard date range.')

        custom_start = filters.get('date_from')
        custom_end = filters.get('date_to')
        if range_key == 'custom':
            if not custom_start or not custom_end:
                raise ValidationError(
                    'Custom range requires both start and end dates.')
            try:
                custom_start = fields.Date.to_date(custom_start)
                custom_end = fields.Date.to_date(custom_end)
            except Exception as exc:
                raise ValidationError('Invalid custom date format.') from exc
            if custom_start > custom_end:
                raise ValidationError(
                    'The custom start date cannot be after the end date.')
        else:
            custom_start = custom_end = False

        selected_business_id = filters.get('business_id')
        if selected_business_id not in (None, False, '', 0, 'all'):
            try:
                selected_business_id = int(selected_business_id)
            except (TypeError, ValueError) as exc:
                raise ValidationError('Invalid business filter.') from exc
        else:
            selected_business_id = None

        businesses = self._accessible_businesses_domain()
        business_by_id = {business.id: business for business in businesses}
        if selected_business_id is not None \
                and selected_business_id not in business_by_id:
            # Do not reveal whether the ID exists globally.
            raise ValidationError(
                'The selected business is not accessible for this Dashboard.')

        scoped_businesses = (
            [business_by_id[selected_business_id]]
            if selected_business_id is not None else list(businesses)
        )
        today = datetime.now(timezone.utc).date()

        def resolve_business_range(business):
            if range_key == 'custom':
                return custom_start, custom_end
            business_today = self._business_today(business.timezone)
            if range_key == 'today':
                return business_today, business_today
            if range_key == 'yesterday':
                day = business_today - timedelta(days=1)
                return day, day
            if range_key == 'last_7_days':
                return business_today - timedelta(days=6), business_today
            if range_key == 'last_30_days':
                return business_today - timedelta(days=29), business_today
            if range_key == 'this_month':
                # Business-local calendar month in the configured timezone.
                month_start = business_today.replace(day=1)
                next_month = (month_start.replace(day=28) + timedelta(days=4))
                month_end = next_month.replace(day=1) - timedelta(days=1)
                return month_start, month_end
            return business_today, business_today

        business_domains = []
        business_ranges = {}
        for business in scoped_businesses:
            start_date, end_date = resolve_business_range(business)
            business_ranges[business.id] = (start_date, end_date)
            business_domains.append([
                ('business_id', '=', business.id),
                ('appointment_date', '>=', start_date),
                ('appointment_date', '<=', end_date),
            ])
        if business_domains:
            booking_range_domain = list(Domain.OR(business_domains))
        else:
            booking_range_domain = [('id', '=', 0)]

        Booking = self.env['appointment.booking']
        # All grouped aggregations run as current user; record rules apply.
        range_counts = Booking._read_group(
            booking_range_domain,
            ['booking_status'],
            ['id:count'],
        )
        status_counts = {
            (row[0] or 'unknown'): int(row[-1] or 0)
            for row in range_counts
        }

        def count_status(*statuses):
            return sum(status_counts.get(status, 0) for status in statuses)

        # "Upcoming" follows the existing Dashboard semantics: today-or-later
        # within the current scope, excluding terminal statuses. For a range
        # filter it is bounded to the selected date range; today's default is
        # identical to the legacy field.
        upcoming_count = 0
        for business in scoped_businesses:
            business_today = self._business_today(business.timezone)
            upcoming_domain = [
                ('business_id', '=', business.id),
                ('appointment_date', '>=', business_today),
                ('booking_status', 'not in', list(_UPCOMING_TERMINAL_STATUSES)),
            ]
            if range_key == 'custom':
                upcoming_domain = [
                    ('business_id', '=', business.id),
                    ('appointment_date', '>=', custom_start),
                    ('appointment_date', '<=', custom_end),
                    ('booking_status', 'not in', list(_UPCOMING_TERMINAL_STATUSES)),
                ]
            upcoming_count += Booking.search_count(upcoming_domain)

        total_count = sum(status_counts.values())
        confirmed_count = count_status('confirmed')
        pending_count = count_status('pending_confirmation')
        completed_count = count_status('completed')
        cancelled_count = count_status('cancelled')
        draft_count = count_status('draft')
        no_show_count = count_status('no_show')
        rejected_count = count_status('rejected')
        pending_payment_count = count_status('pending_payment')
        checked_in_count = count_status('checked_in')
        in_progress_count = count_status('in_progress')

        # Distinct customers are scoped to the selected range and accessible
        # businesses. Count distinct IDs without returning customer records.
        customer_rows = Booking._read_group(
            booking_range_domain,
            ['customer_id'],
            ['customer_id:count_distinct'],
        )
        customer_count = sum(
            int(row[1] or 0) for row in customer_rows
            if row and row[0]
        )

        eligible_value_domain = booking_range_domain + [
            ('booking_status', 'not in', list(_VALUE_EXCLUDED_STATUSES))]
        value_rows = Booking._read_group(
            eligible_value_domain,
            ['currency_id'],
            ['total_amount:sum'],
        )
        booking_value = self._summarize_currency_rows(value_rows)

        paid_value_rows = Booking._read_group(
            eligible_value_domain + [('payment_status', '=', 'paid')],
            ['currency_id'],
            ['total_amount:sum'],
        )
        paid_value = self._summarize_currency_rows(paid_value_rows)

        # Filter-aware chart data. Count charts never mix currencies.
        by_day = self._chart_by_day(
            Booking, booking_range_domain, first_business_range=business_ranges)
        by_service = self._chart_by_relation(
            Booking, booking_range_domain, 'service_id', 'appointment.service')
        by_staff = self._chart_by_relation(
            Booking, booking_range_domain, 'staff_id', 'appointment.staff')
        by_status = [
            {'id': key, 'name': self._status_label(key), 'count': value}
            for key, value in sorted(status_counts.items(), key=lambda item: item[0])
        ]

        # Bounded recent/today appointment rows. Safe snapshot fields only.
        # Today's list is ordered chronologically by start time; broader
        # ranges keep latest-first ordering.
        recent_domain = booking_range_domain
        recent_order = (
            'start_datetime asc, id asc'
            if range_key == 'today'
            else 'appointment_date desc, start_datetime desc, id desc'
        )
        recent_bookings = Booking.search(
            recent_domain,
            order=recent_order,
            limit=50,
        )
        BookingService = self.env['appointment.booking.service']
        can_manage_by_business = {
            business.id: (
                BookingService._business_actor_kind(business)
                == BookingService._ACTOR_MANAGER_ADMIN
            )
            for business in scoped_businesses
        }
        recent = []
        for booking in recent_bookings:
            currency = booking.currency_id
            can_manage = can_manage_by_business.get(
                booking.business_id.id, False)
            status = booking.booking_status
            actions = {
                'can_view': True,
                'can_confirm': (
                    can_manage and status == 'pending_confirmation'
                ),
                'can_reject': (
                    can_manage and status == 'pending_confirmation'
                ),
                'can_check_in': can_manage and status == 'confirmed',
                'can_start': can_manage and status == 'checked_in',
                'can_complete': can_manage and status == 'in_progress',
                'can_reschedule': (
                    can_manage and status in booking._RESCHEDULABLE_STATUSES
                ),
                'can_cancel': (
                    can_manage and status in (
                        'draft', 'pending_confirmation', 'confirmed',
                        'pending_payment')
                ),
                'can_mark_paid': (
                    can_manage
                    and status == 'completed'
                    and booking.payment_option == 'pay_at_business'
                    and booking.payment_status == 'unpaid'
                ),
            }
            recent.append({
                'id': booking.id,
                'name': booking.name,
                'customer_name': booking.customer_name or '',
                'customer_phone': booking.customer_phone or '',
                'service_name': booking.service_name or '',
                'staff_name': booking.staff_name or '',
                'appointment_date': fields.Date.to_string(booking.appointment_date),
                'start_datetime': fields.Datetime.to_string(booking.start_datetime),
                'end_datetime': fields.Datetime.to_string(booking.end_datetime),
                'booking_status': status,
                'payment_status': booking.payment_status,
                'payment_option': booking.payment_option or '',
                'currency_name': currency.name if currency else '',
                'currency_symbol': (currency.symbol if currency else ''),
                'total_amount': float(booking.total_amount or 0.0),
                'formatted_amount': (
                    self._format_currency_value(booking.total_amount, currency)
                ),
                'business_id': booking.business_id.id,
                'business_name': booking.business_id.display_name,
                'actions': actions,
            })

        business_options = [{
            'id': business.id,
            'name': business.display_name,
            'timezone': business.timezone or 'UTC',
            'currency_name': business.currency_id.name if business.currency_id else '',
        } for business in scoped_businesses]

        scope_timezone = (
            business_options[0]['timezone']
            if len(business_options) == 1 else 'Business-local'
        )
        selected_range_label = self._range_label(
            range_key, custom_start, custom_end, business_ranges, today)

        return {
            'filters': {
                'range': range_key,
                'date_from': fields.Date.to_string(custom_start) if custom_start else False,
                'date_to': fields.Date.to_string(custom_end) if custom_end else False,
                'business_id': selected_business_id,
                'selected_range_label': selected_range_label,
            },
            'available_ranges': [
                {'key': 'today', 'label': 'Today'},
                {'key': 'yesterday', 'label': 'Yesterday'},
                {'key': 'last_7_days', 'label': 'Last 7 Days'},
                {'key': 'last_30_days', 'label': 'Last 30 Days'},
                {'key': 'this_month', 'label': 'This Month'},
                {'key': 'custom', 'label': 'Custom Date Range'},
            ],
            'businesses': business_options,
            'selected_business_id': selected_business_id,
            'kpis': {
                'total': total_count,
                'confirmed': confirmed_count,
                'pending': pending_count,
                'completed': completed_count,
                'cancelled': cancelled_count,
                'upcoming': upcoming_count,
                'customers': customer_count,
                'draft': draft_count,
                'no_show': no_show_count,
                'rejected': rejected_count,
                'pending_payment': pending_payment_count,
                'checked_in': checked_in_count,
                'in_progress': in_progress_count,
            },
            'booking_value': booking_value,
            'recorded_paid_value': paid_value,
            'financial_note': (
                'Booking Value is not collected revenue. Recorded Paid '
                'Booking Value is paid booking value, not independently '
                'verified cash collection. Currencies are never combined.'
            ),
            'charts': {
                'by_day': by_day,
                'by_service': by_service,
                'by_staff': by_staff,
                'status': by_status,
            },
            'recent_appointments': recent,
            'recent_limit': 50,
            'scope': {
                'business_count': len(business_options),
                'timezone': scope_timezone,
                'today_utc': fields.Date.to_string(today),
            },
            'navigation': self._navigation_links(),
        }

    @staticmethod
    def _status_label(status):
        labels = {
            'draft': 'Draft',
            'pending_confirmation': 'Pending Confirmation',
            'pending_payment': 'Pending Payment',
            'confirmed': 'Confirmed',
            'checked_in': 'Checked In',
            'in_progress': 'In Progress',
            'completed': 'Completed',
            'cancelled': 'Cancelled',
            'no_show': 'No Show',
            'rejected': 'Rejected',
        }
        return labels.get(status, status.replace('_', ' ').title())

    def _range_label(self, range_key, custom_start, custom_end,
                     business_ranges, today):
        if range_key == 'custom':
            return f'{custom_start} to {custom_end}'
        if range_key == 'today':
            starts = {value[0] for value in business_ranges.values()}
            return 'Today' if len(starts) <= 1 else 'Today (business-local)'
        if range_key == 'yesterday':
            return 'Yesterday'
        if range_key == 'last_7_days':
            return 'Last 7 Days'
        if range_key == 'last_30_days':
            return 'Last 30 Days'
        if range_key == 'this_month':
            return 'This Month'
        return today.isoformat()

    def _chart_by_day(self, Booking, domain, first_business_range=None):
        rows = Booking._read_group(
            domain,
            ['appointment_date:day'],
            ['id:count'],
        )
        values = []
        for row in rows:
            day = row[0]
            if not day:
                continue
            values.append({
                'id': fields.Date.to_string(day),
                'name': fields.Date.to_string(day),
                'count': int(row[-1] or 0),
            })
        values.sort(key=lambda item: item['id'])
        return values

    def _chart_by_relation(self, Booking, domain, field_name, comodel_name):
        rows = Booking._read_group(
            domain,
            [field_name],
            ['id:count'],
        )
        parsed = []
        relation_ids = set()
        for row in rows:
            value = row[0]
            record_id = None
            name = None
            if isinstance(value, (list, tuple)):
                record_id = value[0] if value else None
                name = value[1] if value and len(value) > 1 else None
            elif hasattr(value, 'id'):
                record_id = value.id
                name = getattr(value, 'display_name', None)
            else:
                record_id = value
            if record_id:
                relation_ids.add(record_id)
            parsed.append({
                'id': record_id if record_id else 0,
                'name': name,
                'count': int(row[-1] or 0),
            })
        names = {}
        if relation_ids:
            records = self.env[comodel_name].browse(sorted(relation_ids))
            names = {
                record.id: record.display_name or 'Unassigned'
                for record in records
            }
        values = []
        for item in parsed:
            values.append({
                'id': item['id'],
                'name': item['name'] or names.get(item['id']) or 'Unassigned',
                'count': item['count'],
            })
        values.sort(key=lambda item: (-item['count'], item['name']))
        return values

    def _navigation_links(self):
        return [
            {'key': 'appointments', 'label': 'Appointments',
             'xmlid': 'knk_appointment_booking.appointment_booking_action',
             'icon': 'fa-calendar-check-o'},
            {'key': 'calendar', 'label': 'Calendar',
             'xmlid': 'knk_appointment_booking.appointment_booking_calendar_action',
             'icon': 'fa-calendar'},
            {'key': 'services', 'label': 'Services',
             'xmlid': 'knk_appointment_booking.appointment_service_action',
             'icon': 'fa-scissors'},
            {'key': 'staff', 'label': 'Staff',
             'xmlid': 'knk_appointment_booking.appointment_staff_action',
             'icon': 'fa-user'},
            {'key': 'reports', 'label': 'Reports',
             'xmlid': 'knk_appointment_booking.appointment_reports_action',
             'icon': 'fa-bar-chart'},
        ]