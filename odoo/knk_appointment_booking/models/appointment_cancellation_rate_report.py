# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Cancellation Rate report (Batch 2.3B.1 native re-implementation).

Architecture K (Rev5): transient wizard + generated transient result
lines presented by native Odoo views. All computation/security runs
server-side as the current user; no ``sudo()`` is used.

Cancellation Rate (D5-D8): ``cancelled / (all non-draft) * 100`` over
business-local ``appointment_date`` ranges resolved per business
(Dashboard ``_business_today`` convention). Draft-origin cancellations
are indistinguishable from other cancellations (no prior status is
retained) and are counted identically (D7, documented limitation).
"""

import calendar as _calendar
from datetime import date, timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.fields import Domain
from odoo.tools import get_lang

MAX_RANGE_DAYS = 366
VALID_GROUPINGS = ('day', 'week', 'month')


class AppointmentCancellationRateReport(models.TransientModel):
    _name = 'appointment.cancellation_rate_report'
    _description = 'Appointment Cancellation Rate Report'

    date_from = fields.Date(string='Date From')
    date_to = fields.Date(string='Date To')
    business_id = fields.Many2one(
        'appointment.business', string='Business')
    staff_id = fields.Many2one('appointment.staff', string='Staff')
    service_id = fields.Many2one('appointment.service', string='Service')
    grouping = fields.Selection(
        [('day', 'Day'), ('week', 'Week'), ('month', 'Month')],
        string='Grouping', default='day')

    cancelled_count = fields.Integer(
        string='Cancelled Bookings', readonly=True)
    total_count = fields.Integer(
        string='Eligible Bookings', readonly=True)
    rate = fields.Float(string='Cancellation Rate (%)', readonly=True)
    rate_display = fields.Char(
        string='Cancellation Rate', readonly=True)
    line_ids = fields.One2many(
        'appointment.cancellation_rate_report.line', 'wizard_id',
        string='Periods')

    # ------------------------------------------------------------------
    # Scope helpers (reused from the former JSON provider)
    # ------------------------------------------------------------------
    def _authorized_businesses(self):
        """Businesses the caller may report on (Revision 5 §6.3).

        Administrators see all businesses. Managers are restricted by an
        explicit ``manager_user_ids`` domain search — never a plain
        ``search([])``, which the reader ACL row would widen to
        businesses where the manager is merely staff.
        """
        user = self.env.user
        Business = self.env['appointment.business']
        if user.has_group('base.group_system'):
            return Business.search([], order='id')
        return Business.search(
            [('manager_user_ids', 'in', [user.id])], order='id')

    def _scoped_businesses(self):
        """Validate stored filters; return (scoped, ranges)."""
        self.ensure_one()
        authorized = self._authorized_businesses()
        authorized_ids = authorized.ids
        if self.business_id and self.business_id.id not in authorized_ids:
            raise AccessError(
                'The selected business is not accessible for this report.')
        for record, label in ((self.staff_id, 'staff'),
                              (self.service_id, 'service')):
            if record and record.business_id.id not in authorized_ids:
                raise AccessError(
                    'The selected %s is not accessible for this report.'
                    % label)
        scoped = [self.business_id] if self.business_id else authorized
        return scoped, self._resolve_business_ranges(scoped)

    def _resolve_business_ranges(self, scoped_businesses):
        """Per-business (start, end) ranges (Revision 5 §7.2/§10.1)."""
        self.ensure_one()
        ranges = {}
        if self.date_from and self.date_to:
            for business in scoped_businesses:
                ranges[business.id] = (self.date_from, self.date_to)
            return ranges
        dashboard = self.env['appointment.dashboard']
        for business in scoped_businesses:
            today = dashboard._business_today(business.timezone)
            ranges[business.id] = (today - timedelta(days=29), today)
        return ranges

    @staticmethod
    def _scope_domain(business_ranges):
        """OR of per-business [business = b AND date in own range]."""
        domains = [[
            ('business_id', '=', business_id),
            ('appointment_date', '>=', start),
            ('appointment_date', '<=', end),
        ] for business_id, (start, end) in business_ranges.items()]
        if not domains:
            return [('id', '=', 0)]
        return list(Domain.OR(domains))

    def _validate_filters(self):
        if self.grouping not in VALID_GROUPINGS:
            raise ValidationError('Invalid grouping.')
        if bool(self.date_from) != bool(self.date_to):
            raise ValidationError('Both start and end dates are required.')
        if self.date_from and self.date_to:
            if self.date_from > self.date_to:
                raise ValidationError(
                    'The custom start date cannot be after the end date.')
            if (self.date_to - self.date_from).days + 1 > MAX_RANGE_DAYS:
                raise ValidationError(
                    'The selected range exceeds the 366-day limit.')

    # ------------------------------------------------------------------
    # Expected-period generation (Revision 5 §7.3)
    # ------------------------------------------------------------------
    def _expected_period_starts(self, span_start, span_end, grouping):
        if grouping == 'week':
            # Same week-start rule as SQL date_trunc('week')
            # (odoo/orm/fields_temporal.py): the user language decides.
            first_week_day = int(get_lang(self.env).week_start) - 1
            offset = (span_start.weekday() - first_week_day) % 7
            current = span_start - timedelta(days=offset)
            starts = []
            while current <= span_end:
                starts.append(current)
                current += timedelta(days=7)
            return starts
        if grouping == 'month':
            starts = []
            current = span_start.replace(day=1)
            last = span_end.replace(day=1)
            while current <= last:
                starts.append(current)
                year = current.year + (current.month // 12)
                month = current.month % 12 + 1
                current = current.replace(year=year, month=month)
            return starts
        starts = []
        current = span_start
        while current <= span_end:
            starts.append(current)
            current += timedelta(days=1)
        return starts

    @staticmethod
    def _group_counts(rows):
        """Normalize _read_group rows to {date: count}."""
        counts = {}
        for row in rows or []:
            raw = row[0] if row else None
            if isinstance(raw, (list, tuple)):
                raw = raw[0] if raw else None
            if raw in (None, False):
                continue
            day = fields.Date.to_date(raw)
            if day:
                counts[day] = int(row[-1] or 0)
        return counts

    # ------------------------------------------------------------------
    # Generation + drill-down actions (standard wizard pattern)
    # ------------------------------------------------------------------
    def _common_leaves(self):
        leaves = []
        if self.staff_id:
            leaves.append(('staff_id', '=', self.staff_id.id))
        if self.service_id:
            leaves.append(('service_id', '=', self.service_id.id))
        return leaves

    def _drill_domain(self, business_ranges, period=None,
                      limit_business_id=None):
        domains = []
        for business_id, (start, end) in business_ranges.items():
            if limit_business_id and business_id != limit_business_id:
                continue
            if period:
                start = max(start, period[0])
                end = min(end, period[1])
                if start > end:
                    continue
            domains.append([
                ('business_id', '=', business_id),
                ('appointment_date', '>=', start),
                ('appointment_date', '<=', end),
            ])
        if not domains:
            return [('id', '=', 0)]
        scope = list(Domain.OR(domains)) if len(domains) > 1 else domains[0]
        return scope + [('booking_status', '=', 'cancelled')] \
            + self._common_leaves()

    def _bookings_action(self, domain):
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'appointment.booking',
            'name': 'Appointments',
            'view_mode': 'list',
            'target': 'current',
            'domain': domain,
            'context': {
                'search_default_group_by_status': False,
            },
        }

    def action_open_bookings(self):
        """Headline drill-down: numerator semantics exactly (§12.1)."""
        self.ensure_one()
        if not self.exists():
            raise ValidationError(
                'This report run no longer exists. '
                'Please generate the report again.')
        self.check_access('read')
        self._validate_filters()
        _scoped, ranges = self._scoped_businesses()
        return self._bookings_action(self._drill_domain(ranges))

    def _generate_run(self):
        """Compute KPIs + period lines on this (hidden) run record.

        Internal generation core shared by ``action_generate`` and the
        ``get_cancellation_rate_data`` provider (Batch A). Caller must
        have validated filters/scope. Days are business-local Dates.
        """
        _scoped, business_ranges = self._scoped_businesses()

        scope_domain = self._scope_domain(business_ranges)
        common = self._common_leaves()
        numerator_domain = scope_domain + [
            ('booking_status', '=', 'cancelled')] + common
        denominator_domain = scope_domain + [
            ('booking_status', '!=', 'draft')] + common

        Booking = self.env['appointment.booking']
        cancelled = Booking.search_count(numerator_domain)
        total = Booking.search_count(denominator_domain)
        rate = round(cancelled / total * 100, 2) if total else False

        groupby = ['appointment_date:%s' % self.grouping]
        cancelled_by_period = self._group_counts(Booking._read_group(
            numerator_domain, groupby, ['id:count']))
        total_by_period = self._group_counts(Booking._read_group(
            denominator_domain, groupby, ['id:count']))
        if business_ranges:
            span_start = min(s for s, _e in business_ranges.values())
            span_end = max(e for _s, e in business_ranges.values())
            expected = self._expected_period_starts(
                span_start, span_end, self.grouping)
        else:
            expected = []

        # Replace this wizard's previous lines (own transient records
        # only; scoped sudo housekeeping — never user data).
        if self.line_ids:
            self.line_ids.sudo().unlink()
        line_vals = []
        for period_start in expected:
            p_cancelled = cancelled_by_period.get(period_start, 0)
            p_total = total_by_period.get(period_start, 0)
            line_vals.append((0, 0, {
                'period_start': period_start,
                'cancelled': p_cancelled,
                'total': p_total,
                # total==0 carries null-semantics (§11.2); counts and
                # rate are stored values set here, at period grain.
                'rate': round(p_cancelled / p_total * 100, 2)
                if p_total else 0.0,
            }))
        self.write({
            'cancelled_count': cancelled,
            'total_count': total,
            'rate': rate,
            'rate_display': ('%s%%' % rate) if rate is not False else '—',
            'line_ids': line_vals,
        })

        return self

    def action_generate(self):
        """Validate + generate this run; return its lines action.

        Batch B (Option E): no wizard form exists anymore — internal
        callers (provider/tests) use the run record directly; the
        returned action opens the generated lines natively.
        """
        self.ensure_one()
        self.check_access('read')
        self._validate_filters()
        self._generate_run()
        return self.action_open_lines()

    @api.model
    def get_cancellation_rate_data(self, filters=None):
        """Provider for the future report list controller (Batch A).

        Validates untrusted filter values, creates a hidden transient
        run server-side (current user, §6.3 business scope), generates
        lines via the shared core, and returns JSON-serializable
        metadata only — no recordsets, no client-supplied domains.
        """
        self.check_access('read')
        filters = filters or {}
        if not isinstance(filters, dict):
            raise ValidationError('Report filters must be an object.')
        grouping = filters.get('grouping') or 'day'
        if grouping not in VALID_GROUPINGS:
            raise ValidationError('Invalid grouping.')
        raw_from = filters.get('date_from')
        raw_to = filters.get('date_to')
        has_from = raw_from not in (None, False, '')
        has_to = raw_to not in (None, False, '')
        if has_from != has_to:
            raise ValidationError('Both start and end dates are required.')
        vals = {'grouping': grouping}
        if has_from:
            try:
                vals['date_from'] = fields.Date.to_date(raw_from)
                vals['date_to'] = fields.Date.to_date(raw_to)
            except Exception as exc:
                raise ValidationError(
                    'Invalid custom date format.') from exc
            if vals['date_from'] > vals['date_to']:
                raise ValidationError(
                    'The custom start date cannot be after the end date.')
            if (vals['date_to'] - vals['date_from']).days + 1 \
                    > MAX_RANGE_DAYS:
                raise ValidationError(
                    'The selected range exceeds the 366-day limit.')
        for key in ('business_id', 'staff_id', 'service_id'):
            raw = filters.get(key)
            if raw in (None, False, '', 0, 'all'):
                continue
            try:
                vals[key] = int(raw)
            except (TypeError, ValueError) as exc:
                raise ValidationError(
                    'Invalid %s filter.' % key) from exc
        run = self.create(vals)
        # _generate_run re-validates business scope (AccessError) and
        # computes KPIs+lines from the stored run filters.
        run._validate_filters()
        run._generate_run()
        _scoped, ranges = run._scoped_businesses()
        scoped_ids = [b.id for b in _scoped]
        return {
            'report': 'cancellation_rate',
            'wizard_id': run.id,
            'run_id': run.id,
            'filters': {
                'date_from': fields.Date.to_string(run.date_from)
                if run.date_from else False,
                'date_to': fields.Date.to_string(run.date_to)
                if run.date_to else False,
                'business_id': run.business_id.id or False,
                'staff_id': run.staff_id.id or False,
                'service_id': run.service_id.id or False,
                'grouping': run.grouping,
            },
            'business_ranges': {
                str(bid): [fields.Date.to_string(s),
                           fields.Date.to_string(e)]
                for bid, (s, e) in ranges.items()
            },
            'line_domain': [('wizard_id', '=', run.id)],
            'businesses': [{
                'id': b.id, 'name': b.display_name,
                'timezone': b.timezone or 'UTC',
            } for b in _scoped],
            'staffs': [{
                'id': s.id, 'name': s.display_name,
                'business_id': s.business_id.id,
            } for s in self.env['appointment.staff'].search(
                [('business_id', 'in', scoped_ids)], order='id')],
            'services': [{
                'id': s.id, 'name': s.display_name,
                'business_id': s.business_id.id,
            } for s in self.env['appointment.service'].search(
                [('business_id', 'in', scoped_ids)], order='id')],
            'kpis': {
                'cancelled': run.cancelled_count,
                'total': run.total_count,
                'rate': run.rate if run.total_count else None,
                'rate_display': run.rate_display,
            },
            'periods': [{
                'period': ln.period_start.isoformat(),
                'cancelled': ln.cancelled,
                'total': ln.total,
                'rate': ln.rate if ln.total else None,
            } for ln in run.line_ids],
        }

    def action_open_lines(self):
        """Open generated lines (List first) for this wizard run.

        The returned action carries domain ``wizard_id = this.id`` so
        native List/Graph/Pivot switching preserves the active run
        (view switching rebuilds props from ``action.domain``).
        """
        self.ensure_one()
        if not self.exists():
            raise ValidationError(
                'This report run no longer exists. '
                'Please generate the report again.')
        self.check_access('read')
        grouping = self.grouping or 'day'
        graph = self.env.ref(
            'knk_appointment_booking.'
            'appointment_cancellation_rate_graph_%s' % grouping)
        pivot = self.env.ref(
            'knk_appointment_booking.'
            'appointment_cancellation_rate_pivot_%s' % grouping)
        list_view = self.env.ref(
            'knk_appointment_booking.'
            'appointment_cancellation_rate_line_list')
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'appointment.cancellation_rate_report.line',
            'name': 'Cancellation Rate',
            'view_mode': 'list,graph,pivot',
            'views': [[list_view.id, 'list'], [graph.id, 'graph'],
                      [pivot.id, 'pivot']],
            'view_id': list_view.id,
            'domain': [('wizard_id', '=', self.id)],
            'target': 'current',
            'context': {'search_default_group_by_period': False},
        }

    @api.model
    def action_open_default_report(self):
        """Menu entry (server action): create the default run with
        the provider, then return its lines action (List first,
        domain = the new run) so all view switches share the run."""
        data = self.get_cancellation_rate_data({})
        run = self.browse(data['wizard_id'])
        return run.action_open_lines()


class AppointmentCancellationRateReportLine(models.TransientModel):
    _name = 'appointment.cancellation_rate_report.line'
    _description = 'Cancellation Rate Report Period Line'
    _order = 'period_start'

    wizard_id = fields.Many2one(
        'appointment.cancellation_rate_report', string='Report',
        required=True, ondelete='cascade')
    period_start = fields.Date(string='Period', required=True)
    cancelled = fields.Integer(string='Cancelled', required=True)
    total = fields.Integer(string='Eligible', required=True)
    rate = fields.Float(string='Cancellation Rate (%)', required=True)

    def action_open_bookings(self):
        """Period drill-down: period ∩ per-business ranges (§12.1)."""
        self.ensure_one()
        if not self.exists() or not self.wizard_id.exists():
            raise ValidationError(
                'This report run no longer exists. '
                'Please generate the report again.')
        self.check_access('read')
        wizard = self.wizard_id
        wizard._validate_filters()
        _scoped, ranges = wizard._scoped_businesses()
        grouping = wizard.grouping or 'day'
        if grouping == 'day':
            period_end = self.period_start
        elif grouping == 'week':
            period_end = self.period_start + timedelta(days=6)
        else:
            last_day = _calendar.monthrange(
                self.period_start.year, self.period_start.month)[1]
            period_end = date(
                self.period_start.year, self.period_start.month, last_day)
        domain = wizard._drill_domain(
            ranges, period=(self.period_start, period_end))
        return wizard._bookings_action(domain)
