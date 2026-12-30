# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Staff Utilization backend tests (Batch 2.3B.2-A provider/run lifecycle).

Fixtures mirror test_cancellation_rate_report conventions. Calendar:
Mon-Fri 09:00-17:00 (480 min/day). Reference week Mon 2026-01-05 ..
Fri 2026-01-09.
"""

from datetime import date, datetime, time, timedelta

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user


class TestStaffUtilizationReport(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Report = cls.env['appointment.staff_utilization_report']
        cls.Booking = cls.env['appointment.booking']
        cls.manager = new_test_user(
            cls.env, login='sur_manager',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.manager2 = new_test_user(
            cls.env, login='sur_manager2',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.staff_user = new_test_user(
            cls.env, login='sur_staff',
            groups='knk_appointment_booking.group_appointment_user')
        cls.portal = new_test_user(
            cls.env, login='sur_portal', groups='base.group_portal')
        cls.admin = cls.env.ref('base.user_admin')

        cls.calendar = cls._make_calendar('SUR Fixed Calendar')
        cls.flexible = cls.env['resource.calendar'].create({
            'name': 'SUR Flexible', 'calendar_type': 'undefined',
        })
        cls.business = cls.env['appointment.business'].create({
            'name': 'SUR Business',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'timezone': 'Asia/Kolkata',
            'working_schedule_id': cls.calendar.id,
        })
        cls.business2 = cls.env['appointment.business'].create({
            'name': 'SUR Business 2',
            'manager_user_ids': [(6, 0, [cls.manager2.id])],
            'timezone': 'Asia/Kolkata',
            'working_schedule_id': cls.calendar.id,
        })
        cls.service = cls.env['appointment.service'].create({
            'name': 'SUR Service', 'business_id': cls.business.id,
            'duration': 60, 'price': 100.0, 'booking_enabled': True,
            'currency_id': cls.business.currency_id.id,
        })
        cls.service2 = cls.env['appointment.service'].create({
            'name': 'SUR Service 2', 'business_id': cls.business2.id,
            'duration': 60, 'price': 100.0, 'booking_enabled': True,
            'currency_id': cls.business2.currency_id.id,
        })
        cls.resource1 = cls._make_resource(
            'SUR Resource 1', cls.calendar)
        cls.resource_flex = cls._make_resource(
            'SUR Resource Flex', cls.flexible)
        cls.staff1 = cls.env['appointment.staff'].create({
            'name': 'SUR Staff 1', 'business_id': cls.business.id,
            'user_id': cls.staff_user.id,
            'resource_id': cls.resource1.id,
            'working_schedule_id': cls.calendar.id,
        })
        cls.staff_fallback = cls.env['appointment.staff'].create({
            'name': 'SUR Staff Fallback',
            'business_id': cls.business.id,
        })
        cls.staff_flex_eff = cls.env['appointment.staff'].create({
            'name': 'SUR Staff FlexEff',
            'business_id': cls.business.id,
            'resource_id': cls.resource_flex.id,
            'working_schedule_id': cls.calendar.id,
        })
        cls.staff_flex_resolved = cls.env['appointment.staff'].create({
            'name': 'SUR Staff FlexResolved',
            'business_id': cls.business.id,
            'working_schedule_id': cls.flexible.id,
        })
        cls.staff2 = cls.env['appointment.staff'].create({
            'name': 'SUR Staff 2', 'business_id': cls.business2.id,
        })
        cls.service.write({'staff_ids': [(6, 0, [
            cls.staff1.id, cls.staff_fallback.id,
            cls.staff_flex_eff.id, cls.staff_flex_resolved.id])]})
        cls.service2.write({'staff_ids': [(6, 0, [cls.staff2.id])]})
        cls.cust = cls.env['res.partner'].create(
            {'name': 'SUR Customer'})
        cls.confirmed = cls._make(
            cls.staff1, '2026-01-05', 'confirmed', duration=60)

    @classmethod
    def _make_calendar(cls, name):
        vals = [(0, 0, {
            'dayofweek': str(day),
            'hour_from': 9, 'hour_to': 17,
        }) for day in range(5)]
        return cls.env['resource.calendar'].create({
            'name': name, 'calendar_type': 'fixed',
            'attendance_ids': vals,
        })

    @classmethod
    def _make_resource(cls, name, calendar):
        return cls.env['resource.resource'].create({
            'name': name, 'calendar_id': calendar.id,
            'tz': 'Asia/Kolkata',
        })

    @classmethod
    def _make(cls, staff, day, status, duration=60, service=None,
              business=None, buffers=(0, 0)):
        service = service or cls.service
        business = business or cls.business
        start = '%s 09:00:00' % day
        end_dt = datetime.fromisoformat(start) + timedelta(minutes=duration)
        booking = cls.Booking.create({
            'business_id': business.id, 'service_id': service.id,
            'staff_id': staff.id, 'customer_id': cls.cust.id,
            'start_datetime': start,
            'end_datetime': end_dt.strftime('%Y-%m-%d %H:%M:%S'),
            'appointment_date': date.fromisoformat(day),
            'service_price': 100.0,
            'currency_id': business.currency_id.id,
            'duration': duration,
        })
        cls.env.cr.execute(
            "UPDATE appointment_booking SET booking_status = %s, "
            "buffer_before_snapshot = %s, buffer_after_snapshot = %s "
            "WHERE id = %s",
            [status, buffers[0], buffers[1], booking.id])
        booking.invalidate_recordset()
        return booking

    def _data(self, user, **filters):
        filters.setdefault('date_from', '2026-01-05')
        filters.setdefault('date_to', '2026-01-09')
        return self.Report.with_user(user).get_staff_utilization_data(
            filters)

    def test_provider_basic_and_kpi(self):
        data = self._data(self.manager)
        self.assertEqual(data['report'], 'staff_utilization')
        self.assertTrue(data['wizard_id'])
        rows = {r['staff_id']: r for r in data['rows']}
        self.assertEqual(rows[self.staff1.id]['booked_minutes'], 60)
        # Mon-Fri 09-17 = 5 * 480 = 2400 available.
        self.assertEqual(rows[self.staff1.id]['available_minutes'], 2400)
        self.assertEqual(rows[self.staff1.id]['utilization'], 2.5)
        # Business-calendar fallback staff: same capacity, no bookings.
        self.assertEqual(
            rows[self.staff_fallback.id]['available_minutes'], 2400)
        self.assertEqual(rows[self.staff_fallback.id]['booked_minutes'], 0)
        self.assertEqual(rows[self.staff_fallback.id]['utilization'], 0.0)

    def test_provider_line_domain_scoped_to_run(self):
        data = self._data(self.manager)
        self.assertEqual(
            data['line_domain'], [('wizard_id', '=', data['wizard_id'])])
        lines = self.env['appointment.staff_utilization_report.line'] \
            .with_user(self.manager).search(data['line_domain'])
        self.assertEqual(
            {ln.staff_id.id for ln in lines},
            {self.staff1.id, self.staff_fallback.id,
             self.staff_flex_eff.id, self.staff_flex_resolved.id})

    def test_booked_statuses_and_buffers_excluded(self):
        self._make(self.staff1, '2026-01-06', 'pending_confirmation')
        self._make(self.staff1, '2026-01-06', 'cancelled')
        self._make(self.staff1, '2026-01-07', 'completed', buffers=(15, 15))
        data = self._data(self.manager)
        rows = {r['staff_id']: r for r in data['rows']}
        # 60 (confirmed) + 60 (completed, buffers excluded) only.
        self.assertEqual(rows[self.staff1.id]['booked_minutes'], 120)

    def test_resource_specific_leave_reduces_capacity(self):
        # Leaves store naive UTC: 03:30-11:30 UTC == 09:00-17:00 IST.
        self.env['resource.calendar.leaves'].create({
            'name': 'SUR Leave', 'resource_id': self.resource1.id,
            'calendar_id': self.calendar.id,
            'date_from': datetime(2026, 1, 7, 3, 30),
            'date_to': datetime(2026, 1, 7, 11, 30),
            'count_as': 'absence',
        })
        data = self._data(self.manager)
        rows = {r['staff_id']: r for r in data['rows']}
        self.assertEqual(rows[self.staff1.id]['available_minutes'], 1920)
        # Fallback staff (calendar-level) unaffected by resource leave.
        self.assertEqual(
            rows[self.staff_fallback.id]['available_minutes'], 2400)

    def test_flexible_calendars_no_capacity(self):
        data = self._data(self.manager)
        rows = {r['staff_id']: r for r in data['rows']}
        self.assertTrue(rows[self.staff_flex_resolved.id]['no_capacity'])
        self.assertIsNone(rows[self.staff_flex_resolved.id]['utilization'])
        self.assertTrue(rows[self.staff_flex_eff.id]['no_capacity'])
        self.assertIsNone(rows[self.staff_flex_eff.id]['utilization'])

    def test_over_capacity_preserved(self):
        # One long confirmed booking (3000m) exceeds weekly capacity
        # (2400m) — avoids availability conflicts of repeated creates.
        self._make(self.staff_fallback, '2026-01-05', 'confirmed',
                   duration=3000)
        data = self._data(self.manager, staff_id=self.staff_fallback.id)
        rows = {r['staff_id']: r for r in data['rows']}
        row = rows[self.staff_fallback.id]
        self.assertEqual(row['booked_minutes'], 3000)
        self.assertTrue(row['over_capacity'])
        self.assertGreater(row['utilization'], 100)

    def test_provider_validation(self):
        with self.assertRaises(ValidationError):
            self._data(self.manager, date_from='2026-01-09',
                       date_to='2026-01-05')
        with self.assertRaises(ValidationError):
            self._data(self.manager, date_from='2026-01-01',
                       date_to='2027-01-03')
        with self.assertRaises(ValidationError):
            # Direct provider call (bypass _data defaults injecting date_to).
            self.Report.with_user(self.manager) \
                .get_staff_utilization_data(
                    {'date_from': '2026-01-05'})
        with self.assertRaises(AccessError):
            self._data(self.manager, business_id=self.business2.id)
        with self.assertRaises(AccessError):
            self._data(self.manager, staff_id=self.staff2.id)
        with self.assertRaises(AccessError):
            self._data(self.manager, service_id=self.service2.id)

    def test_provider_security(self):
        for user in (self.staff_user, self.portal):
            with self.assertRaises(AccessError):
                self._data(user)
        # Manager2 (other business) sees only own business rows.
        data = self._data(self.manager2)
        self.assertEqual({r['staff_id'] for r in data['rows']},
                         {self.staff2.id})

    def test_run_isolation_and_missing_run(self):
        data = self._data(self.manager)
        line = self.env['appointment.staff_utilization_report.line'] \
            .search(data['line_domain'])[0]
        # Other manager cannot drill into this run (business scope).
        with self.assertRaises(AccessError):
            line.with_user(self.manager2).action_open_bookings()
        # Missing run handled fail-closed, no silent empty action.
        ghost = self.env['appointment.staff_utilization_report.line'] \
            .browse(999999)
        with self.assertRaises(ValidationError):
            ghost.action_open_bookings()

    def test_line_drilldown_d1_only(self):
        data = self._data(self.manager)
        line = self.env['appointment.staff_utilization_report.line'] \
            .with_user(self.manager).search(data['line_domain']).filtered(
                lambda ln: ln.staff_id == self.staff1)
        domain = line.action_open_bookings()['domain']
        found = self.Booking.with_user(self.manager).search(domain)
        self.assertTrue(set(found.mapped('booking_status')) <= {
            'confirmed', 'checked_in', 'in_progress', 'completed'})
        self.assertIn(self.confirmed.id, found.ids)

    def test_lines_action_domain_sync_and_default_list(self):
        # Batch B.1: lines action carries wizard_id domain (view
        # switching preserves the run) and defaults to List view.
        data = self._data(self.manager)
        run = self.env['appointment.staff_utilization_report'] \
            .browse(data['wizard_id'])
        action = run.action_open_lines()
        self.assertEqual(
            action['res_model'],
            'appointment.staff_utilization_report.line')
        self.assertEqual(
            action['domain'], [('wizard_id', '=', run.id)])
        self.assertEqual(action['view_mode'], 'list,graph,pivot')
        list_view = self.env.ref(
            'knk_appointment_booking.'
            'appointment_staff_utilization_line_list')
        self.assertEqual(action['view_id'], list_view.id)
        # Menu server action creates a fresh default run.
        menu_action = self.env.ref(
            'knk_appointment_booking.'
            'appointment_staff_utilization_default_action')
        result = menu_action.sudo().run()
        self.assertEqual(result['view_mode'], 'list,graph,pivot')
        self.assertTrue(result['domain'][0][2])
        # Missing run fails closed.
        ghost = self.env['appointment.staff_utilization_report'] \
            .browse(999999)
        with self.assertRaises(ValidationError):
            ghost.action_open_lines()

    def test_repeated_apply_isolates_runs(self):
        first = self._data(self.manager)
        second = self._data(
            self.manager, date_from='2026-01-05', date_to='2026-01-06')
        self.assertNotEqual(first['wizard_id'], second['wizard_id'])
        first_lines = self.env[
            'appointment.staff_utilization_report.line'].search(
                first['line_domain'])
        self.assertTrue(first_lines)
        self.assertTrue(all(
            ln.wizard_id.id == first['wizard_id'] for ln in first_lines))


class TestStaffUtilizationReportGaps(TransactionCase):
    """Approved test completion: U24, U27-U34, U38-U45 (tests only)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Report = cls.env['appointment.staff_utilization_report']
        cls.Booking = cls.env['appointment.booking']
        cls.manager = new_test_user(
            cls.env, login='surg_manager',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.manager_both = new_test_user(
            cls.env, login='surg_both',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.staff_user = new_test_user(
            cls.env, login='surg_staff',
            groups='knk_appointment_booking.group_appointment_user')
        cls.portal = new_test_user(
            cls.env, login='surg_portal', groups='base.group_portal')
        cls.admin = cls.env.ref('base.user_admin')
        vals = [(0, 0, {
            'dayofweek': str(day), 'hour_from': 9, 'hour_to': 17,
        }) for day in range(7)]
        cls.calendar = cls.env['resource.calendar'].create({
            'name': 'SURG Allweek', 'calendar_type': 'fixed',
            'attendance_ids': vals,
        })
        cls.calendar_b = cls.env['resource.calendar'].create({
            'name': 'SURG Allweek B', 'calendar_type': 'fixed',
            'attendance_ids': vals,
        })
        cls.flexible = cls.env['resource.calendar'].create({
            'name': 'SURG Flexible', 'calendar_type': 'undefined',
        })
        cls.biz_k = cls.env['appointment.business'].create({
            'name': 'SURG Kolkata',
            'manager_user_ids': [(6, 0, [cls.manager.id,
                                          cls.manager_both.id])],
            'timezone': 'Asia/Kolkata',
            'working_schedule_id': cls.calendar.id,
        })
        cls.biz_ny = cls.env['appointment.business'].create({
            'name': 'SURG New York',
            'manager_user_ids': [(6, 0, [cls.manager_both.id])],
            'timezone': 'America/New_York',
            'working_schedule_id': cls.calendar.id,
        })
        cls.svc_k = cls.env['appointment.service'].create({
            'name': 'SURG Service K', 'business_id': cls.biz_k.id,
            'duration': 60, 'price': 100.0, 'booking_enabled': True,
            'currency_id': cls.biz_k.currency_id.id,
        })
        cls.svc_ny = cls.env['appointment.service'].create({
            'name': 'SURG Service NY', 'business_id': cls.biz_ny.id,
            'duration': 60, 'price': 100.0, 'booking_enabled': True,
            'currency_id': cls.biz_ny.currency_id.id,
        })
        cls.cust = cls.env['res.partner'].create({'name': 'SURG Cust'})
        cls._gap_staff = []

    def _resource(self, name, calendar, tz):
        return self.env['resource.resource'].create({
            'name': name, 'calendar_id': calendar.id, 'tz': tz,
        })

    def _staff(self, name, biz, resource=None, schedule=None, user=None):
        vals = {'name': name, 'business_id': biz.id}
        if resource:
            vals['resource_id'] = resource.id
        if schedule:
            vals['working_schedule_id'] = schedule.id
        if user:
            vals['user_id'] = user.id
        staff = self.env['appointment.staff'].create(vals)
        # Link to the business service (booking constraint).
        svc = self.svc_k if biz == self.biz_k else self.svc_ny
        svc.write({'staff_ids': [(4, staff.id)]})
        return staff

    def _make(self, staff, service, business, day, status, duration=60):
        start = '%s 09:00:00' % day
        end_dt = datetime.fromisoformat(start) + timedelta(minutes=duration)
        booking = self.Booking.create({
            'business_id': business.id, 'service_id': service.id,
            'staff_id': staff.id, 'customer_id': self.cust.id,
            'start_datetime': start,
            'end_datetime': end_dt.strftime('%Y-%m-%d %H:%M:%S'),
            'appointment_date': date.fromisoformat(
                day.isoformat() if hasattr(day, 'isoformat') else day),
            'service_price': 100.0,
            'currency_id': business.currency_id.id,
            'duration': duration,
        })
        self.env.cr.execute(
            "UPDATE appointment_booking SET booking_status = %s "
            "WHERE id = %s", [status, booking.id])
        booking.invalidate_recordset()
        return booking

    def _data(self, user, **filters):
        filters.setdefault('date_from', '2026-01-05')
        filters.setdefault('date_to', '2026-01-09')
        return self.Report.with_user(user).get_staff_utilization_data(
            filters)

    # --- U28-U34: local_boundary + UTC elapsed ---
    def test_u28_u34_local_boundary_cases(self):
        from zoneinfo import ZoneInfo
        from odoo.addons.knk_appointment_booking.models.\
            appointment_staff_utilization_report import _local_boundary, \
            _elapsed_minutes
        cases = [
            ('Asia/Kolkata', datetime(2026, 6, 15),
             '2026-06-15T00:00:00+05:30'),
            ('America/Havana', datetime(2026, 3, 8),
             '2026-03-08T01:00:00-04:00'),
            ('America/New_York', datetime(2026, 11, 1),
             '2026-11-01T00:00:00-04:00'),
            ('America/Havana', datetime(1998, 10, 25),
             '1998-10-25T00:00:00-04:00'),
            ('America/Sao_Paulo', datetime(2018, 11, 4),
             '2018-11-04T01:00:00-02:00'),
            ('Pacific/Apia', datetime(2011, 12, 30),
             '2011-12-31T00:00:00+14:00'),
            ('Pacific/Apia', datetime(2011, 12, 31),
             '2011-12-31T00:00:00+14:00'),
        ]
        for tz_name, naive, expected in cases:
            got = _local_boundary(naive, ZoneInfo(tz_name))
            self.assertEqual(got.isoformat(), expected,
                             '%s %s' % (tz_name, naive))
        # Skipped date interval collapses to empty; UTC elapsed.
        tz = ZoneInfo('Pacific/Apia')
        start = _local_boundary(datetime(2011, 12, 30), tz)
        end = _local_boundary(datetime(2011, 12, 31), tz)
        self.assertEqual(start, end)
        self.assertEqual(_elapsed_minutes([(start, end, None)]), 0)
        # Spring-forward day is 23h elapsed, not 24h wall-clock.
        tz = ZoneInfo('America/Havana')
        s = _local_boundary(datetime(2026, 3, 8), tz)
        e = _local_boundary(datetime(2026, 3, 9), tz)
        self.assertEqual(_elapsed_minutes([(s, e, None)]), 23 * 60)

    # --- U27/U42: resource tz mismatch + invalid fallback ---
    def test_u27_resource_timezone_mismatch(self):
        res_ny = self._resource('SURG Res NY', self.calendar,
                                'America/New_York')
        staff = self._staff('SURG Staff NYRes', self.biz_k,
                            resource=res_ny, schedule=self.calendar)
        data = self._data(self.manager, staff_id=staff.id)
        rows = {r['staff_id']: r for r in data['rows']}
        # 7-day calendar, resource tz NY, business tz Kolkata: still
        # 5 weekdays * 480 within Mon-Fri window in resource tz shift
        # is tolerated by range clipping; capacity must be > 0 and
        # booked counted.
        self.assertGreater(
            rows[staff.id]['available_minutes'], 0)
        self.assertFalse(rows[staff.id]['no_capacity'])

    def test_u42_invalid_resource_timezone_fallback(self):
        res = self._resource('SURG Res BadTZ', self.calendar,
                             'Asia/Kolkata')
        self.env.cr.execute(
            "UPDATE resource_resource SET tz = 'Not/AZone' WHERE id = %s",
            [res.id])
        res.invalidate_recordset()
        staff = self._staff('SURG Staff BadTZ', self.biz_k,
                            resource=res, schedule=self.calendar)
        data = self._data(self.manager, staff_id=staff.id)  # no crash
        rows = {r['staff_id']: r for r in data['rows']}
        self.assertEqual(rows[staff.id]['available_minutes'], 2400)

    # --- U24: half-open end boundary ---
    def test_u24_half_open_end_boundary(self):
        res = self._resource('SURG Res Bnd', self.calendar,
                             'Asia/Kolkata')
        staff = self._staff('SURG Staff Bnd', self.biz_k,
                            resource=res, schedule=self.calendar)
        monday_only = self._data(
            self.manager, staff_id=staff.id,
            date_from='2026-01-05', date_to='2026-01-05')
        rows = {r['staff_id']: r for r in monday_only['rows']}
        # Exactly Monday 09-17 (480), NOT including Tue midnight.
        self.assertEqual(rows[staff.id]['available_minutes'], 480)

    # --- U39: batching by resolved calendar ---
    def test_u39_batching_group_key_resolved_calendar(self):
        from unittest.mock import patch
        res = self._resource('SURG Res Batch', self.calendar,
                             'Asia/Kolkata')
        staff_explicit = self._staff(
            'SURG Staff Explicit', self.biz_k, resource=res,
            schedule=self.calendar)
        staff_fallback = self._staff(
            'SURG Staff Fallback2', self.biz_k)
        calls = []
        orig = type(self.env['resource.calendar'])._work_intervals_batch

        def spy(self_cal, *args, **kwargs):
            calls.append((self_cal.id, kwargs.get('resources_per_tz')))
            return orig(self_cal, *args, **kwargs)

        with patch.object(
                type(self.env['resource.calendar']), '_work_intervals_batch', spy):
            self._data(self.manager,
                       staff_id=staff_explicit.id)
            explicit_calls = list(calls)
            calls.clear()
            self._data(self.manager,
                       staff_id=staff_fallback.id)
            fallback_calls = list(calls)
        self.assertTrue(explicit_calls)
        self.assertTrue(fallback_calls)
        # Same resolved calendar id used for both staff kinds.
        self.assertEqual(explicit_calls[0][0], self.calendar.id)
        self.assertEqual(fallback_calls[0][0], self.calendar.id)

    # --- U40: effective-flexible exclusion (call-arg spy) ---
    def test_u40_effective_flexible_excluded_before_call(self):
        from unittest.mock import patch
        res_flex = self._resource('SURG Res FlexEff', self.flexible,
                                  'Asia/Kolkata')
        staff = self._staff('SURG Staff FlexEff2', self.biz_k,
                            resource=res_flex,
                            schedule=self.calendar)
        seen = {'resources': None}
        orig = type(self.env['resource.calendar'])._work_intervals_batch

        def spy(self_cal, *args, **kwargs):
            seen['resources'] = kwargs.get('resources_per_tz')
            return orig(self_cal, *args, **kwargs)

        with patch.object(
                type(self.env['resource.calendar']), '_work_intervals_batch', spy):
            data = self._data(self.manager, staff_id=staff.id)
        rows = {r['staff_id']: r for r in data['rows']}
        self.assertTrue(rows[staff.id]['no_capacity'])
        self.assertIsNone(rows[staff.id]['utilization'])
        per_tz = seen['resources'] or {}
        all_res_ids = set()
        for recs in per_tz.values():
            all_res_ids.update(recs.ids)
        self.assertNotIn(res_flex.id, all_res_ids)

    # --- U41: fixed-but-different effective calendar ---
    def test_u41_fixed_but_different_effective_calendar(self):
        res_b = self._resource('SURG Res CalB', self.calendar_b,
                               'Asia/Kolkata')
        # Resolved (staff schedule) = calendar A; resource own = B.
        staff = self._staff('SURG Staff CalB', self.biz_k,
                            resource=res_b, schedule=self.calendar)
        data = self._data(self.manager, staff_id=staff.id)
        rows = {r['staff_id']: r for r in data['rows']}
        # Capacity derives from resolved A (Mon-Fri 2400), not B.
        self.assertEqual(rows[staff.id]['available_minutes'], 2400)

    # --- U38/U43: cross-timezone defaults + drill parity ---
    def test_u38_u43_multibiz_defaults_and_drill(self):
        dashboard = self.env['appointment.dashboard']
        today_k = dashboard._business_today(self.biz_k.timezone)
        today_ny = dashboard._business_today(self.biz_ny.timezone)
        res_k = self._resource('SURG Res K43', self.calendar,
                               'Asia/Kolkata')
        staff_k = self._staff('SURG Staff K43', self.biz_k,
                              resource=res_k, schedule=self.calendar)
        res_ny = self._resource('SURG Res NY43', self.calendar,
                                'America/New_York')
        staff_ny = self._staff('SURG Staff NY43', self.biz_ny,
                               resource=res_ny, schedule=self.calendar)
        edge_k = self._make(staff_k, self.svc_k, self.biz_k,
                            today_k - timedelta(days=29), 'confirmed')
        edge_ny = self._make(staff_ny, self.svc_ny, self.biz_ny,
                             today_ny - timedelta(days=29), 'confirmed')
        old_k = self._make(staff_k, self.svc_k, self.biz_k,
                           today_k - timedelta(days=30), 'confirmed')
        data = self.Report.with_user(self.manager_both) \
            .get_staff_utilization_data({})
        ranges = {
            int(b): (date.fromisoformat(r[0]), date.fromisoformat(r[1]))
            for b, r in data['business_ranges'].items()}
        self.assertEqual(ranges[self.biz_k.id],
                         (today_k - timedelta(days=29), today_k))
        self.assertEqual(ranges[self.biz_ny.id],
                         (today_ny - timedelta(days=29), today_ny))
        rows = {r['staff_id']: r for r in data['rows']}
        self.assertEqual(rows[staff_k.id]['booked_minutes'], 60)
        self.assertEqual(rows[staff_ny.id]['booked_minutes'], 60)
        line_k = self.env['appointment.staff_utilization_report.line'] \
            .search(data['line_domain']).filtered(
                lambda ln: ln.staff_id == staff_k)
        found = self.Booking.with_user(self.manager_both).search(
            line_k.action_open_bookings()['domain'])
        self.assertIn(edge_k.id, found.ids)
        self.assertNotIn(old_k.id, found.ids)
        self.assertNotIn(edge_ny.id, found.ids)

    # --- U44/U45: fail-closed + leaves-only scope ---
    def test_u44_unrelated_access_error_not_retried(self):
        from unittest.mock import patch
        from odoo.exceptions import AccessError as _AE

        def boom(self_cal, *args, **kwargs):
            raise _AE('forced unrelated denial')

        # Patch the concrete calendar class used by _generate_run.
        # Fixture needs a resource-linked staff so the attendance
        # branch (and thus the patched method) actually executes.
        res = self._resource('SURG Res U44', self.calendar,
                             'Asia/Kolkata')
        staff = self._staff('SURG Staff U44', self.biz_k,
                            resource=res, schedule=self.calendar)
        cal_cls = type(self.env['resource.calendar'])
        with patch.object(cal_cls, '_work_intervals_batch', boom):
            with self.assertRaises(_AE):
                self._data(self.manager, staff_id=staff.id)

    def test_u45_leaves_only_privileged_scope(self):
        from unittest.mock import patch
        res = self._resource('SURG Res Scope', self.calendar,
                             'Asia/Kolkata')
        staff = self._staff('SURG Staff Scope', self.biz_k,
                            resource=res, schedule=self.calendar)
        seen = {}
        orig_search = type(
            self.env['appointment.availability'])._search_leaves

        def spy(self_avail, business, candidates, calendars,
                range_start_utc, range_end_utc):
            seen['business'] = business.id
            seen['candidates'] = candidates.ids
            seen['calendars'] = {c.id for c in calendars}
            return orig_search(
                self_avail, business, candidates, calendars,
                range_start_utc, range_end_utc)

        with patch.object(
                type(self.env['appointment.availability']),
                '_search_leaves', spy):
            data = self._data(self.manager, staff_id=staff.id)
        self.assertEqual(seen.get('business'), self.biz_k.id)
        self.assertEqual(seen.get('candidates'), [staff.id])
        self.assertEqual(seen.get('calendars'), {self.calendar.id})
        # No raw leave records in provider output.
        self.assertNotIn('leaves', data)
        self.assertNotIn('leave_ids', data)
