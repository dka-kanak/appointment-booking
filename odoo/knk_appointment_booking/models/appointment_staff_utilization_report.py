# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Staff Utilization report backend (Batch 2.3B.2-A, PRD §15).

Hidden transient run + stored lines behind a JSON provider (Option E
Batch A; no wizard UI in this batch). All queries run as the current
user scoped to authorized businesses (Revision 5 §6.3); the sole
privileged operation is the existing constrained
``appointment.availability._search_leaves`` helper (§6.3-J).

Utilization (D1-D4): booked = sum of ``duration`` for D1 statuses
(``confirmed``, ``checked_in``, ``in_progress``, ``completed``;
buffers excluded), available = resolved working-calendar attendance
minus leaves (staff schedule authoritative, business fallback via
``_resolve_calendar``; effective-flexible resources excluded
fail-closed to "No capacity"). Raw % preserved above 100%.
"""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.fields import Domain
from odoo.tools.intervals import Intervals

MAX_RANGE_DAYS = 366
BOOKED_STATUSES = (
    'confirmed', 'checked_in', 'in_progress', 'completed')


def _local_boundary(local_naive, tz):
    """First instant whose local wall clock is >= local_naive (§10.2)."""
    cand = local_naive.replace(tzinfo=tz, fold=0)
    return cand.astimezone(UTC).astimezone(tz)


def _elapsed_minutes(intervals):
    return sum(
        (stop.astimezone(UTC) - start.astimezone(UTC)).total_seconds() / 60
        for start, stop, *_rest in intervals)


class AppointmentStaffUtilizationReport(models.TransientModel):
    _name = 'appointment.staff_utilization_report'
    _description = 'Appointment Staff Utilization Report'

    date_from = fields.Date(string='Date From')
    date_to = fields.Date(string='Date To')
    business_id = fields.Many2one(
        'appointment.business', string='Business')
    staff_id = fields.Many2one('appointment.staff', string='Staff')
    service_id = fields.Many2one('appointment.service', string='Service')

    booked_minutes_total = fields.Integer(
        string='Booked Minutes', readonly=True)
    available_minutes_total = fields.Integer(
        string='Available Minutes', readonly=True)
    rate = fields.Float(string='Utilization (%)', readonly=True)
    rate_display = fields.Char(
        string='Utilization', readonly=True)
    line_ids = fields.One2many(
        'appointment.staff_utilization_report.line', 'wizard_id',
        string='Staff')

    # ------------------------------------------------------------------
    # Scope helpers (same pattern as Cancellation Rate, §6.3)
    # ------------------------------------------------------------------
    def _authorized_businesses(self):
        user = self.env.user
        Business = self.env['appointment.business']
        if user.has_group('base.group_system'):
            return Business.search([], order='id')
        return Business.search(
            [('manager_user_ids', 'in', [user.id])], order='id')

    def _scoped_businesses(self):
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
        domains = [[
            ('business_id', '=', business_id),
            ('appointment_date', '>=', start),
            ('appointment_date', '<=', end),
        ] for business_id, (start, end) in business_ranges.items()]
        if not domains:
            return [('id', '=', 0)]
        return list(Domain.OR(domains))

    def _validate_filters(self):
        if bool(self.date_from) != bool(self.date_to):
            raise ValidationError('Both start and end dates are required.')
        if self.date_from and self.date_to:
            if self.date_from > self.date_to:
                raise ValidationError(
                    'The custom start date cannot be after the end date.')
            if (self.date_to - self.date_from).days + 1 > MAX_RANGE_DAYS:
                raise ValidationError(
                    'The selected range exceeds the 366-day limit.')

    @staticmethod
    def _safe_resource_tz(resource, business):
        """ZoneInfo(resource.tz) with business-tz fallback (§9.1 3c)."""
        try:
            return ZoneInfo(resource.tz)
        except (TypeError, ValueError, ZoneInfoNotFoundError):
            pass
        try:
            return ZoneInfo(business.timezone or 'UTC')
        except (TypeError, ValueError, ZoneInfoNotFoundError):
            return ZoneInfo('UTC')

    @staticmethod
    def _business_tz(business):
        try:
            return ZoneInfo(business.timezone or 'UTC')
        except (TypeError, ValueError, ZoneInfoNotFoundError):
            return ZoneInfo('UTC')

    # ------------------------------------------------------------------
    # Generation core (shared by provider; no UI in Batch A)
    # ------------------------------------------------------------------
    def _generate_run(self):
        self.ensure_one()
        scoped, business_ranges = self._scoped_businesses()
        scoped_ids = [b.id for b in scoped]

        staff_domain = [('business_id', 'in', scoped_ids)]
        if self.staff_id:
            staff_domain.append(('id', '=', self.staff_id.id))
        staff_records = self.env['appointment.staff'].search(
            staff_domain, order='id')

        # Booked minutes: one _read_group (D1, duration only, D2).
        booked_domain = self._scope_domain(business_ranges) + [
            ('booking_status', 'in', list(BOOKED_STATUSES))]
        if self.service_id:
            booked_domain.append(('service_id', '=', self.service_id.id))
        booked_by_staff = {}
        for row in self.env['appointment.booking']._read_group(
                booked_domain, ['staff_id'], ['duration:sum']):
            staff_ref = row[0] if row else None
            if isinstance(staff_ref, (list, tuple)):
                staff_ref = staff_ref[0] if staff_ref else None
            if staff_ref:
                booked_by_staff[staff_ref.id if hasattr(
                    staff_ref, 'id') else int(staff_ref)] = int(
                    row[-1] or 0)

        availability = self.env['appointment.availability']
        available_by_staff = {}
        no_capacity_staff = set()
        for business in scoped:
            start_date, end_date = business_ranges[business.id]
            biz_tz = self._business_tz(business)
            range_start = _local_boundary(
                datetime.combine(start_date, time.min), biz_tz)
            range_end = _local_boundary(
                datetime.combine(end_date + timedelta(days=1), time.min),
                biz_tz)
            biz_staff = staff_records.filtered(
                lambda s: s.business_id == business)
            if not biz_staff:
                continue
            # Resolve calendar first (§9.1 step 1) + flexible guard.
            groups = {}
            for staff in biz_staff:
                calendar = availability._resolve_calendar(
                    business, staff)
                if not calendar:
                    no_capacity_staff.add(staff.id)
                    continue
                if staff.resource_id:
                    data = staff.resource_id._get_calendar_data_at(
                        range_start,
                        self._safe_resource_tz(
                            staff.resource_id, business))
                    effective = data.get(
                        staff.resource_id, {}).get(
                            'resource_calendar_id')
                    if effective and effective._is_flexible():
                        no_capacity_staff.add(staff.id)
                        continue
                groups.setdefault(calendar.id, (calendar, []))[1].append(
                    staff)

            # Leaves for this business (sole privileged operation).
            all_candidates = biz_staff.filtered(
                lambda s: s.id not in no_capacity_staff)
            leaves = availability._search_leaves(
                business, all_candidates,
                {cal for cal, _members in groups.values()},
                range_start.astimezone(UTC), range_end.astimezone(UTC))

            for calendar, members in groups.values():
                with_resource = [s for s in members if s.resource_id]
                without_resource = [s for s in members
                                    if not s.resource_id]
                attendance = {}
                if with_resource:
                    per_tz = {}
                    for staff in with_resource:
                        tz = self._safe_resource_tz(
                            staff.resource_id, business)
                        per_tz.setdefault(
                            tz, self.env['resource.resource'])
                        per_tz[tz] |= staff.resource_id
                    attendance = calendar._work_intervals_batch(
                        range_start, range_end,
                        resources_per_tz=per_tz, compute_leaves=False)
                calendar_level = None
                if without_resource:
                    calendar_level = calendar._work_intervals_batch(
                        range_start, range_end, resources_per_tz=None,
                        compute_leaves=False).get(False)

                for staff in members:
                    if staff.resource_id:
                        base = attendance.get(staff.resource_id.id)
                        if base is None:
                            no_capacity_staff.add(staff.id)
                            continue
                        staff_tz = self._safe_resource_tz(
                            staff.resource_id, business)
                        staff_leaves = []
                        for leave in leaves:
                            if leave.resource_id == staff.resource_id \
                                    or not leave.resource_id:
                                staff_leaves.append(leave)
                        leave_intervals = Intervals([
                            (max(range_start.astimezone(staff_tz),
                                 leave.date_from.replace(
                                     tzinfo=UTC).astimezone(staff_tz)),
                             min(range_end.astimezone(staff_tz),
                                 leave.date_to.replace(
                                     tzinfo=UTC).astimezone(staff_tz)),
                             leave)
                            for leave in staff_leaves
                            if leave.date_to.replace(tzinfo=UTC)
                            > range_start
                            and leave.date_from.replace(tzinfo=UTC)
                            < range_end
                        ], keep_distinct=True)
                        minutes = _elapsed_minutes(
                            base - leave_intervals)
                    else:
                        if calendar_level is None:
                            no_capacity_staff.add(staff.id)
                            continue
                        global_leaves = [
                            leave for leave in leaves
                            if not leave.resource_id]
                        leave_intervals = Intervals([
                            (max(range_start,
                                 leave.date_from.replace(tzinfo=UTC)
                                 .astimezone(biz_tz)),
                             min(range_end,
                                 leave.date_to.replace(tzinfo=UTC)
                                 .astimezone(biz_tz)),
                             leave)
                            for leave in global_leaves
                        ], keep_distinct=True) \
                            if global_leaves else Intervals([])
                        minutes = _elapsed_minutes(
                            calendar_level - leave_intervals) \
                            if global_leaves else _elapsed_minutes(
                                calendar_level)
                    available_by_staff[staff.id] = int(round(minutes))

        if self.line_ids:
            self.line_ids.sudo().unlink()
        line_vals = []
        total_booked = 0
        total_available = 0
        for staff in staff_records:
            booked = booked_by_staff.get(staff.id, 0)
            available = available_by_staff.get(staff.id, 0)
            no_capacity = staff.id in no_capacity_staff \
                or available == 0
            utilization = (round(booked / available * 100, 2)
                           if available else 0.0)
            total_booked += booked
            total_available += available
            line_vals.append((0, 0, {
                'staff_id': staff.id,
                'business_id': staff.business_id.id,
                'booked_minutes': booked,
                'available_minutes': available,
                'utilization': utilization,
                'over_capacity': bool(
                    available and booked > available),
                'no_capacity': bool(no_capacity),
            }))
        rate = (round(total_booked / total_available * 100, 2)
                if total_available else False)
        self.write({
            'booked_minutes_total': total_booked,
            'available_minutes_total': total_available,
            'rate': rate,
            'rate_display': ('%s%%' % rate) if rate is not False else '—',
            'line_ids': line_vals,
        })
        return self

    def action_generate(self):
        self.ensure_one()
        self.check_access('read')
        self._validate_filters()
        return self._generate_run()

    def action_open_lines(self):
        """Open generated staff lines (List first) for this run."""
        self.ensure_one()
        if not self.exists():
            raise ValidationError(
                'This report run no longer exists. '
                'Please generate the report again.')
        self.check_access('read')
        list_view = self.env.ref(
            'knk_appointment_booking.'
            'appointment_staff_utilization_line_list')
        graph = self.env.ref(
            'knk_appointment_booking.'
            'appointment_staff_utilization_graph')
        pivot = self.env.ref(
            'knk_appointment_booking.'
            'appointment_staff_utilization_pivot')
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'appointment.staff_utilization_report.line',
            'name': 'Staff Utilization',
            'view_mode': 'list,graph,pivot',
            'views': [[list_view.id, 'list'], [graph.id, 'graph'],
                      [pivot.id, 'pivot']],
            'view_id': list_view.id,
            'domain': [('wizard_id', '=', self.id)],
            'target': 'current',
            'context': {},
        }

    @api.model
    def action_open_default_report(self):
        """Menu entry (server action): create default run, return
        its lines action (List first, domain = the new run)."""
        data = self.get_staff_utilization_data({})
        run = self.browse(data['wizard_id'])
        return run.action_open_lines()

    # ------------------------------------------------------------------
    # Provider (Batch B contract)
    # ------------------------------------------------------------------
    @api.model
    def get_staff_utilization_data(self, filters=None):
        """Create a hidden run and return JSON KPI/rows metadata."""
        self.check_access('read')
        filters = filters or {}
        if not isinstance(filters, dict):
            raise ValidationError('Report filters must be an object.')
        raw_from = filters.get('date_from')
        raw_to = filters.get('date_to')
        has_from = raw_from not in (None, False, '')
        has_to = raw_to not in (None, False, '')
        if has_from != has_to:
            raise ValidationError('Both start and end dates are required.')
        vals = {}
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
        run._validate_filters()
        run._generate_run()
        _scoped, ranges = run._scoped_businesses()
        scoped_ids = [b.id for b in _scoped]
        return {
            'report': 'staff_utilization',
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
                'booked': run.booked_minutes_total,
                'available': run.available_minutes_total,
                'rate': run.rate if run.available_minutes_total else None,
                'rate_display': run.rate_display,
            },
            'rows': [{
                'staff_id': ln.staff_id.id,
                'staff_name': ln.staff_id.display_name,
                'business_id': ln.business_id.id,
                'booked_minutes': ln.booked_minutes,
                'available_minutes': ln.available_minutes,
                'utilization': (
                    None if ln.no_capacity else ln.utilization),
                'over_capacity': ln.over_capacity,
                'no_capacity': ln.no_capacity,
            } for ln in run.line_ids],
        }


class AppointmentStaffUtilizationReportLine(models.TransientModel):
    _name = 'appointment.staff_utilization_report.line'
    _description = 'Staff Utilization Report Line'
    _order = 'business_id, staff_id, id'

    wizard_id = fields.Many2one(
        'appointment.staff_utilization_report', string='Report',
        required=True, ondelete='cascade')
    staff_id = fields.Many2one(
        'appointment.staff', string='Staff', required=True,
        ondelete='cascade')
    business_id = fields.Many2one(
        'appointment.business', string='Business', required=True,
        ondelete='cascade')
    booked_minutes = fields.Integer(
        string='Booked Minutes', required=True)
    available_minutes = fields.Integer(
        string='Available Minutes', required=True)
    utilization = fields.Float(
        string='Utilization (%)', required=True, default=0.0)
    over_capacity = fields.Boolean(string='Over Capacity')
    no_capacity = fields.Boolean(string='No Capacity')

    def action_open_bookings(self):
        """Staff drill-down: D1 statuses only (§12.2)."""
        self.ensure_one()
        if not self.exists() or not self.wizard_id.exists():
            raise ValidationError(
                'This report run no longer exists. '
                'Please generate the report again.')
        self.check_access('read')
        wizard = self.wizard_id
        wizard._validate_filters()
        _scoped, ranges = wizard._scoped_businesses()
        if self.business_id.id not in ranges:
            raise AccessError(
                'This report run is not accessible for your businesses.')
        start, end = ranges[self.business_id.id]
        domain = [
            ('business_id', '=', self.business_id.id),
            ('appointment_date', '>=', start),
            ('appointment_date', '<=', end),
            ('staff_id', '=', self.staff_id.id),
            ('booking_status', 'in', list(BOOKED_STATUSES)),
        ]
        if wizard.service_id:
            domain.append(('service_id', '=', wizard.service_id.id))
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'appointment.booking',
            'name': 'Appointments',
            'view_mode': 'list',
            'target': 'current',
            'domain': domain,
            'context': {},
        }
