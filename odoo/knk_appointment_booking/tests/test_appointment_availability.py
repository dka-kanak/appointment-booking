# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase, new_test_user


class TestAppointmentAvailability(TransactionCase):
    """Availability engine and slot generation (STEP 9C-B).

    Tests exercise ``appointment.availability`` against real
    ``resource.calendar`` attendances/leaves and ``appointment.booking``
    records. ``now`` is injected so "today", the horizon and minimum
    notice are deterministic regardless of when the suite runs.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Business = cls.env['appointment.business']
        cls.Service = cls.env['appointment.service']
        cls.Staff = cls.env['appointment.staff']
        cls.Booking = cls.env['appointment.booking']
        cls.Availability = cls.env['appointment.availability']
        cls.Calendar = cls.env['resource.calendar']
        cls.Resource = cls.env['resource.resource']
        cls.Partner = cls.env['res.partner']

        cls.manager_1 = new_test_user(
            cls.env, login='avail_manager_1',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.admin = cls.env.ref('base.user_admin')

        cls.now_utc = datetime(2026, 12, 15, 10, 0, 0, tzinfo=UTC)
        # Business-local "today" (UTC tz) = 2026-12-15 (Tuesday); test date
        # = tomorrow 2026-12-16 (Wednesday). Leave date = Monday 2026-12-21.
        cls.today = date(2026, 12, 15)
        cls.test_date = date(2026, 12, 16)
        cls.leave_date = date(2026, 12, 21)

        cls.business_utc = cls.Business.create({
            'name': 'UTC Business',
            'manager_user_ids': [(6, 0, [cls.manager_1.id])],
            'timezone': 'UTC',
            'advance_booking_limit': 30,
            'minimum_booking_notice': 0,
            'default_buffer': 0,
        })
        cls.business_kolkata = cls.Business.create({
            'name': 'Kolkata Business',
            'manager_user_ids': [(6, 0, [cls.manager_1.id])],
            'timezone': 'Asia/Kolkata',
            'advance_booking_limit': 30,
            'minimum_booking_notice': 0,
            'default_buffer': 0,
        })

        cls.service_30 = cls.Service.create({
            'name': 'Half Hour',
            'business_id': cls.business_utc.id,
            'duration': 30,
            'price': 500.0,
            'slot_interval': 30,
        })
        cls.service_60 = cls.Service.create({
            'name': 'One Hour',
            'business_id': cls.business_utc.id,
            'duration': 60,
            'price': 800.0,
            'slot_interval': 0,  # effective interval == duration
        })

        cls.customer = cls.Partner.create({
            'name': 'Availability Customer',
            'phone': '+91 90000 00002',
            'email': 'avail@example.com',
        })

        cls.staff_1 = cls.Staff.create({
            'name': 'Priya',
            'business_id': cls.business_utc.id,
        })
        cls.staff_2 = cls.Staff.create({
            'name': 'Rahul',
            'business_id': cls.business_utc.id,
        })
        cls.service_30.write({
            'staff_ids': [(6, 0, [cls.staff_1.id, cls.staff_2.id])]})
        cls.service_60.write({
            'staff_ids': [(6, 0, [cls.staff_1.id])]})

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _naive_utc(self, dt):
        """Return an aware datetime as a naive UTC datetime for Odoo fields."""
        if dt.tzinfo is not None:
            dt = dt.astimezone(UTC).replace(tzinfo=None)
        return dt

    def _make_schedule(self, name, intervals, company=None):
        """Create a fixed calendar with the given (dayofweek, from, to)."""
        return self.Calendar.create({
            'name': name,
            'company_id': (company or self.env.company).id,
            'attendance_ids': [
                (0, 0, {
                    'dayofweek': str(dow),
                    'hour_from': hour_from,
                    'hour_to': hour_to,
                }) for dow, hour_from, hour_to in intervals
            ],
        })

    def _work_week_schedule(self, name='Work Week'):
        # Mon-Fri 09:00-18:00.
        return self._make_schedule(
            name, [(d, 9, 18) for d in range(0, 5)])

    def _make_booking(self, staff, start, end, status='confirmed',
                      business=None, service=None, buffer_before=0,
                      buffer_after=0, hold_expires_at=None):
        return self.Booking.create({
            'business_id': (business or self.business_utc).id,
            'service_id': (service or self.service_30).id,
            'staff_id': staff.id,
            'customer_id': self.customer.id,
            'start_datetime': self._naive_utc(start),
            'end_datetime': self._naive_utc(end),
            'booking_status': status,
            'buffer_before_snapshot': buffer_before,
            'buffer_after_snapshot': buffer_after,
            'hold_expires_at': self._naive_utc(hold_expires_at)
            if hold_expires_at else None,
            'booking_timezone': 'UTC',
        })

    def _slots(self, business, service, local_date, staff=None,
               exclude_booking=None, now=None):
        return self.Availability.get_available_slots(
            business, service, local_date, staff=staff,
            exclude_booking=exclude_booking, now=now)

    def _slot_starts(self, business, service, local_date, staff=None,
                     exclude_booking=None, now=None):
        return {
            slot['start'] for slot in self._slots(
                business, service, local_date, staff=staff,
                exclude_booking=exclude_booking, now=now)
        }

    # ------------------------------------------------------------------
    # schedule resolution
    # ------------------------------------------------------------------
    def test_staff_schedule_used_when_configured(self):
        calendar = self._work_week_schedule('Priya Schedule')
        self.staff_1.write({'working_schedule_id': calendar.id})
        slots = self._slots(
            self.business_utc, self.service_30, self.test_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertTrue(slots)
        self.assertEqual(slots[0]['local_start'], '09:00')
        self.assertEqual(slots[-1]['local_end'], '18:00')

    def test_business_schedule_fallback(self):
        # staff_1 has no schedule; business_utc has one.
        business_calendar = self._work_week_schedule('Business Schedule')
        self.business_utc.write({'working_schedule_id': business_calendar.id})
        slots = self._slots(
            self.business_utc, self.service_30, self.test_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertTrue(slots)
        self.assertEqual(slots[0]['local_start'], '09:00')

    def test_no_schedule_means_no_availability(self):
        # Neither staff nor business has a schedule.
        slots = self._slots(
            self.business_utc, self.service_30, self.test_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertEqual(slots, [])

    def test_undefined_flexible_calendar_rejected(self):
        flex = self.Calendar.create({
            'name': 'Flexible', 'calendar_type': 'undefined',
            'company_id': self.env.company.id,
        })
        self.business_utc.write({'working_schedule_id': flex.id})
        slots = self._slots(
            self.business_utc, self.service_30, self.test_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertEqual(slots, [])

    def test_inactive_business_no_slots(self):
        self.business_utc.write({'active': False})
        self.assertEqual(
            self._slots(self.business_utc, self.service_30, self.test_date,
                        staff=self.staff_1, now=self.now_utc), [])

    def test_inactive_service_no_slots(self):
        self.service_30.write({'active': False})
        self.assertEqual(
            self._slots(self.business_utc, self.service_30, self.test_date,
                        staff=self.staff_1, now=self.now_utc), [])

    def test_booking_disabled_no_slots(self):
        self.business_utc.write({'booking_enabled': False})
        self.assertEqual(
            self._slots(self.business_utc, self.service_30, self.test_date,
                        staff=self.staff_1, now=self.now_utc), [])

    def test_staff_not_assigned_to_service_no_slots(self):
        # staff_2 is not assigned to service_60.
        calendar = self._work_week_schedule()
        self.staff_2.write({'working_schedule_id': calendar.id})
        self.assertEqual(
            self._slots(self.business_utc, self.service_60, self.test_date,
                        staff=self.staff_2, now=self.now_utc), [])

    # ------------------------------------------------------------------
    # leaves
    # ------------------------------------------------------------------
    def test_calendar_leave_removes_slots(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        self.Calendar.env['resource.calendar.leaves'].create({
            'name': 'Public Holiday',
            'calendar_id': calendar.id,
            'date_from': datetime.combine(
                self.leave_date, time.min).replace(tzinfo=UTC).replace(
                tzinfo=None),
            'date_to': datetime.combine(
                self.leave_date + timedelta(days=1), time.min).replace(
                tzinfo=UTC).replace(tzinfo=None),
            'count_as': 'absence',
        })
        slots = self._slots(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertEqual(slots, [])

    def test_calendar_leave_removes_only_its_partial_interval(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        self.Calendar.env['resource.calendar.leaves'].create({
            'name': 'Partial Calendar Leave',
            'calendar_id': calendar.id,
            'date_from': self._naive_utc(datetime.combine(
                self.leave_date, time(10)).replace(tzinfo=UTC)),
            'date_to': self._naive_utc(datetime.combine(
                self.leave_date, time(11)).replace(tzinfo=UTC)),
            'count_as': 'absence',
        })

        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertIn(datetime.combine(
            self.leave_date, time(9, 30)).replace(tzinfo=UTC), starts)
        self.assertNotIn(datetime.combine(
            self.leave_date, time(10)).replace(tzinfo=UTC), starts)
        self.assertIn(datetime.combine(
            self.leave_date, time(11)).replace(tzinfo=UTC), starts)

    def test_resource_leave_on_unrelated_calendar_does_not_block(self):
        staff_calendar = self._work_week_schedule('Staff Schedule')
        resource_calendar = self._work_week_schedule('Resource Schedule')
        self.staff_1.write({'working_schedule_id': staff_calendar.id})
        resource = self.Resource.create({
            'name': 'Different Calendar Resource',
            'calendar_id': resource_calendar.id,
        })
        self.staff_1.write({'resource_id': resource.id})
        self.Calendar.env['resource.calendar.leaves'].create({
            'name': 'Resource Calendar Leave',
            'resource_id': resource.id,
            'date_from': self._naive_utc(datetime.combine(
                self.leave_date, time(9)).replace(tzinfo=UTC)),
            'date_to': self._naive_utc(datetime.combine(
                self.leave_date, time(17)).replace(tzinfo=UTC)),
            'count_as': 'absence',
        })

        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertIn(datetime.combine(
            self.leave_date, time(9)).replace(tzinfo=UTC), starts)

    def test_company_global_leave_blocks_matching_resource_company(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        resource = self.Resource.create({
            'name': 'Company Leave Resource', 'calendar_id': calendar.id,
        })
        self.staff_1.write({'resource_id': resource.id})
        self.Calendar.env['resource.calendar.leaves'].create({
            'name': 'Company Holiday',
            'company_id': self.env.company.id,
            'date_from': self._naive_utc(datetime.combine(
                self.leave_date, time(9)).replace(tzinfo=UTC)),
            'date_to': self._naive_utc(datetime.combine(
                self.leave_date, time(18)).replace(tzinfo=UTC)),
            'count_as': 'absence',
        })

        slots = self._slots(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertEqual(slots, [])

    def test_companyless_global_leave_does_not_apply_to_company_resource(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        resource = self.Resource.create({
            'name': 'Company-less Leave Resource', 'calendar_id': calendar.id,
        })
        self.staff_1.write({'resource_id': resource.id})
        # Odoo 20 only applies a global leave to a real resource when
        # leave.company_id matches resource.company_id. Exercise the helper
        # directly because the core leave model normally computes a company
        # for newly created leave records.
        leave = SimpleNamespace(
            resource_id=self.Resource,
            calendar_id=self.Calendar,
            company_id=self.env['res.company'],
            date_from=self._naive_utc(datetime.combine(
                self.leave_date, time(9)).replace(tzinfo=UTC)),
            date_to=self._naive_utc(datetime.combine(
                self.leave_date, time(18)).replace(tzinfo=UTC)),
        )
        day_start, day_end = self.Availability._day_bounds(
            self.leave_date, ZoneInfo('UTC'))

        leaves = self.Availability._staff_leaves(
            [leave], self.staff_1, calendar, day_start, day_end)
        self.assertFalse(leaves)

    def test_global_leave_from_unrelated_company_does_not_leak(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        resource = self.Resource.create({
            'name': 'Company Isolation Resource', 'calendar_id': calendar.id,
        })
        self.staff_1.write({'resource_id': resource.id})
        other_company = self.env['res.company'].create({
            'name': 'Unrelated Leave Company',
        })
        self.Calendar.env['resource.calendar.leaves'].with_company(
            other_company).create({
                'name': 'Other Company Holiday',
                'company_id': other_company.id,
                'date_from': self._naive_utc(datetime.combine(
                    self.leave_date, time(9)).replace(tzinfo=UTC)),
                'date_to': self._naive_utc(datetime.combine(
                    self.leave_date, time(18)).replace(tzinfo=UTC)),
                'count_as': 'absence',
            })

        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertIn(datetime.combine(
            self.leave_date, time(9)).replace(tzinfo=UTC), starts)

    def test_staff_resource_leave_only_affects_that_staff(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        self.staff_2.write({'working_schedule_id': calendar.id})
        resource = self.Resource.create({
            'name': 'Priya Resource', 'calendar_id': calendar.id,})
        self.staff_1.write({'resource_id': resource.id})
        # Leave 09:00-17:00 on Monday; only the 17:00-17:30 slot survives.
        self.Calendar.env['resource.calendar.leaves'].create({
            'name': 'Priya Leave',
            'resource_id': resource.id,
            'date_from': datetime.combine(
                self.leave_date, time(9)).replace(tzinfo=UTC).replace(
                tzinfo=None),
            'date_to': datetime.combine(
                self.leave_date, time(17)).replace(tzinfo=UTC).replace(
                tzinfo=None),
            'count_as': 'absence',
        })
        staff1_starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        staff2_starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_2, now=self.now_utc)
        self.assertEqual(staff1_starts, {
            datetime.combine(self.leave_date, time(17)).replace(tzinfo=UTC)})
        self.assertTrue(staff2_starts)

    def test_working_time_leave_does_not_block(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        self.Calendar.env['resource.calendar.leaves'].create({
            'name': 'Training (working time)',
            'calendar_id': calendar.id,
            'date_from': datetime.combine(
                self.leave_date, time(10)).replace(tzinfo=UTC).replace(
                tzinfo=None),
            'date_to': datetime.combine(
                self.leave_date, time(11)).replace(tzinfo=UTC).replace(
                tzinfo=None),
            'count_as': 'working_time',
        })
        slots = self._slots(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertTrue(slots)

    def test_adjacent_attendance_intervals_merged(self):
        # Two adjacent attendance lines 09:00-12:00 and 12:00-18:00 on Monday
        # must merge so slots can start across the former boundary.
        calendar = self._make_schedule(
            'Adjacent', [('0', 9, 12), ('0', 12, 18)])
        self.staff_1.write({'working_schedule_id': calendar.id})
        self.service_60.write({'staff_ids': [(6, 0, [self.staff_1.id])]})
        starts = self._slot_starts(
            self.business_utc, self.service_60, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertIn(datetime.combine(
            self.leave_date, time(9)).replace(tzinfo=UTC), starts)
        self.assertIn(datetime.combine(
            self.leave_date, time(12)).replace(tzinfo=UTC), starts)
        self.assertIn(datetime.combine(
            self.leave_date, time(17)).replace(tzinfo=UTC), starts)

    # ------------------------------------------------------------------
    # buffers
    # ------------------------------------------------------------------
    def test_service_buffer_after_trims_last_slot(self):
        # 30-min service, buffer_after 10, work 09:00-18:00, interval 30.
        # 17:30 slot padded ends 18:10 > 18:00 -> rejected; last 17:00.
        self.service_30.write({'buffer_after': 10})
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertEqual(max(starts), datetime.combine(
            self.leave_date, time(17, 0)).replace(tzinfo=UTC))

    def test_business_default_buffer_only_when_service_buffers_zero(self):
        self.business_utc.write({'default_buffer': 15})
        self.service_30.write({'buffer_before': 0, 'buffer_after': 0})
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        # buffer 15 both sides: last slot padded_end = start+45 <= 18:00
        # -> start <= 17:15 -> last grid start 17:00.
        self.assertEqual(max(starts), datetime.combine(
            self.leave_date, time(17, 0)).replace(tzinfo=UTC))

    def test_service_buffer_replaces_business_default(self):
        self.business_utc.write({'default_buffer': 30})
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        # No service buffers -> business default 30 both sides:
        # padded_start = start-30 >= 09:00 -> first grid start 09:30.
        self.service_30.write({'buffer_before': 0, 'buffer_after': 0})
        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertEqual(min(starts), datetime.combine(
            self.leave_date, time(9, 30)).replace(tzinfo=UTC))
        # Service buffer_after=5 only -> before must be 0 (business default
        # must NOT apply per-side): first grid start 09:00.
        self.service_30.write({'buffer_before': 0, 'buffer_after': 5})
        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertEqual(min(starts), datetime.combine(
            self.leave_date, time(9, 0)).replace(tzinfo=UTC))

    def test_existing_booking_buffer_snapshot_affects_conflict(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        # Booking 10:00-10:30 with 10-min after buffer -> blocks until 10:40.
        self._make_booking(
            self.staff_1,
            datetime.combine(self.leave_date, time(10)).replace(tzinfo=UTC),
            datetime.combine(self.leave_date, time(10, 30)).replace(
                tzinfo=UTC),
            buffer_after=10)
        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertNotIn(datetime.combine(
            self.leave_date, time(10, 30)).replace(tzinfo=UTC), starts)
        self.assertIn(datetime.combine(
            self.leave_date, time(11)).replace(tzinfo=UTC), starts)

    def test_previous_day_booking_after_buffer_overlaps_candidate(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        previous_day = self.leave_date - timedelta(days=1)
        self._make_booking(
            self.staff_1,
            datetime.combine(previous_day, time(23, 30)).replace(tzinfo=UTC),
            datetime.combine(previous_day, time(23, 45)).replace(tzinfo=UTC),
            buffer_after=600)

        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertNotIn(datetime.combine(
            self.leave_date, time(9, 30)).replace(tzinfo=UTC), starts)

    def test_next_day_booking_before_buffer_overlaps_candidate(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        next_day = self.leave_date + timedelta(days=1)
        self._make_booking(
            self.staff_1,
            datetime.combine(next_day, time(0, 15)).replace(tzinfo=UTC),
            datetime.combine(next_day, time(0, 30)).replace(tzinfo=UTC),
            buffer_before=600)

        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertNotIn(datetime.combine(
            self.leave_date, time(17, 30)).replace(tzinfo=UTC), starts)

    def test_boundary_booking_outside_buffer_does_not_conflict(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        previous_day = self.leave_date - timedelta(days=1)
        self._make_booking(
            self.staff_1,
            datetime.combine(previous_day, time(23, 30)).replace(tzinfo=UTC),
            datetime.combine(previous_day, time(23, 45)).replace(tzinfo=UTC),
            buffer_after=550)

        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertIn(datetime.combine(
            self.leave_date, time(9)).replace(tzinfo=UTC), starts)

    def test_boundary_conflicts_use_each_booking_snapshot(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        previous_day = self.leave_date - timedelta(days=1)
        self._make_booking(
            self.staff_1,
            datetime.combine(previous_day, time(21)).replace(tzinfo=UTC),
            datetime.combine(previous_day, time(21, 15)).replace(tzinfo=UTC),
            buffer_after=720)
        self._make_booking(
            self.staff_1,
            datetime.combine(previous_day, time(23, 30)).replace(tzinfo=UTC),
            datetime.combine(previous_day, time(23, 45)).replace(tzinfo=UTC),
            buffer_after=30)

        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertNotIn(datetime.combine(
            self.leave_date, time(9)).replace(tzinfo=UTC), starts)
        self.assertIn(datetime.combine(
            self.leave_date, time(9, 30)).replace(tzinfo=UTC), starts)

    def test_boundary_conflicts_preserve_status_and_hold_rules(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        previous_day = self.leave_date - timedelta(days=1)
        booking = self._make_booking(
            self.staff_1,
            datetime.combine(previous_day, time(23, 30)).replace(tzinfo=UTC),
            datetime.combine(previous_day, time(23, 45)).replace(tzinfo=UTC),
            status='confirmed', buffer_after=600)
        candidate = datetime.combine(
            self.leave_date, time(9, 30)).replace(tzinfo=UTC)

        def is_available():
            return candidate in self._slot_starts(
                self.business_utc, self.service_30, self.leave_date,
                staff=self.staff_1, now=self.now_utc)

        admin_booking = booking.with_user(self.admin)
        self.assertFalse(is_available())  # confirmed blocks
        for status in ('cancelled', 'draft'):
            admin_booking.write({'booking_status': status})
            self.assertTrue(is_available(), msg=f"{status} must not block")

        admin_booking.write({
            'booking_status': 'pending_confirmation',
            'hold_expires_at': self._naive_utc(
                datetime(2026, 12, 15, 9, tzinfo=UTC)),
        })
        self.assertTrue(is_available(), msg="expired pending hold must not block")
        admin_booking.write({'hold_expires_at': False})
        self.assertFalse(is_available(), msg="pending booking without hold blocks")

    def test_boundary_buffered_bookings_are_isolated_by_staff_and_business(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        previous_day = self.leave_date - timedelta(days=1)
        start = datetime.combine(previous_day, time(23, 30)).replace(tzinfo=UTC)
        end = datetime.combine(previous_day, time(23, 45)).replace(tzinfo=UTC)

        # A different eligible staff member in this business must not block
        # a specific-staff query for staff_1.
        self._make_booking(
            self.staff_2, start, end, buffer_after=600)

        other_business = self.Business.create({
            'name': 'Other Availability Business',
            'manager_user_ids': [(6, 0, [self.manager_1.id])],
            'timezone': 'UTC',
        })
        other_service = self.Service.create({
            'name': 'Other Availability Service',
            'business_id': other_business.id,
            'duration': 30,
            'slot_interval': 30,
        })
        other_staff = self.Staff.create({
            'name': 'Other Availability Staff',
            'business_id': other_business.id,
        })
        other_service.write({'staff_ids': [(6, 0, [other_staff.id])]})
        self._make_booking(
            other_staff, start, end, business=other_business,
            service=other_service, buffer_after=600)

        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertIn(datetime.combine(
            self.leave_date, time(9, 30)).replace(tzinfo=UTC), starts)

    def test_padded_appointment_must_fit_in_working_interval(self):
        self.service_30.write({'buffer_after': 20})
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertIn(datetime.combine(
            self.leave_date, time(17)).replace(tzinfo=UTC), starts)
        self.assertNotIn(datetime.combine(
            self.leave_date, time(17, 30)).replace(tzinfo=UTC), starts)

    # ------------------------------------------------------------------
    # booking conflicts
    # ------------------------------------------------------------------
    def test_confirmed_booking_blocks_overlap(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        self._make_booking(
            self.staff_1,
            datetime.combine(self.leave_date, time(10)).replace(tzinfo=UTC),
            datetime.combine(self.leave_date, time(10, 30)).replace(
                tzinfo=UTC))
        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        # Booking [10:00, 10:30) blocks the 10:00 slot but not the 10:30
        # slot (half-open interval: a slot starting exactly at a booking's
        # end does not overlap).
        self.assertNotIn(datetime.combine(
            self.leave_date, time(10)).replace(tzinfo=UTC), starts)
        self.assertIn(datetime.combine(
            self.leave_date, time(10, 30)).replace(tzinfo=UTC), starts)

    def test_checked_in_and_in_progress_block(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        for status in ('checked_in', 'in_progress'):
            self._make_booking(
                self.staff_1,
                datetime.combine(self.leave_date, time(12)).replace(
                    tzinfo=UTC),
                datetime.combine(self.leave_date, time(12, 30)).replace(
                    tzinfo=UTC),
                status=status)
            starts = self._slot_starts(
                self.business_utc, self.service_30, self.leave_date,
                staff=self.staff_1, now=self.now_utc)
            # 12:00 blocked, 12:30 starts at booking end -> available.
            self.assertNotIn(datetime.combine(
                self.leave_date, time(12)).replace(tzinfo=UTC), starts,
                msg=f"{status} booking should block its start slot")
            self.assertIn(datetime.combine(
                self.leave_date, time(12, 30)).replace(tzinfo=UTC), starts,
                msg=f"{status} booking end should not block next slot")

    def test_completed_booking_blocks(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        self._make_booking(
            self.staff_1,
            datetime.combine(self.leave_date, time(14)).replace(tzinfo=UTC),
            datetime.combine(self.leave_date, time(14, 30)).replace(
                tzinfo=UTC),
            status='completed')
        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertNotIn(datetime.combine(
            self.leave_date, time(14)).replace(tzinfo=UTC), starts)
        self.assertIn(datetime.combine(
            self.leave_date, time(14, 30)).replace(tzinfo=UTC), starts)

    def test_cancelled_rejected_no_show_draft_do_not_block(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        for status in ('cancelled', 'rejected', 'no_show', 'draft'):
            self._make_booking(
                self.staff_1,
                datetime.combine(self.leave_date, time(16)).replace(
                    tzinfo=UTC),
                datetime.combine(self.leave_date, time(16, 30)).replace(
                    tzinfo=UTC),
                status=status)
        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertIn(datetime.combine(
            self.leave_date, time(16)).replace(tzinfo=UTC), starts)

    def test_expired_pending_hold_does_not_block(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        self._make_booking(
            self.staff_1,
            datetime.combine(self.leave_date, time(11)).replace(tzinfo=UTC),
            datetime.combine(self.leave_date, time(11, 30)).replace(
                tzinfo=UTC),
            status='pending_confirmation',
            hold_expires_at=datetime(2026, 12, 15, 9, 0, tzinfo=UTC))
        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertIn(datetime.combine(
            self.leave_date, time(11)).replace(tzinfo=UTC), starts)

    def test_pending_hold_without_expiry_blocks(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        self._make_booking(
            self.staff_1,
            datetime.combine(self.leave_date, time(13)).replace(tzinfo=UTC),
            datetime.combine(self.leave_date, time(13, 30)).replace(
                tzinfo=UTC),
            status='pending_confirmation', hold_expires_at=None)
        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertNotIn(datetime.combine(
            self.leave_date, time(13)).replace(tzinfo=UTC), starts)

    def test_status_blocking_matrix(self):
        # Exercise the static status matrix directly, including statuses
        # that cannot be written to a booking Selection field.
        now_naive = datetime(2026, 12, 15, 10, 0, tzinfo=UTC).replace(
            tzinfo=None)
        expired = datetime(2026, 12, 15, 9, 0, tzinfo=UTC).replace(
            tzinfo=None)
        matrix = {
            'draft': False,
            'cancelled': False,
            'rejected': False,
            'no_show': False,
            'pending_confirmation': True,          # no hold -> blocks
            'pending_confirmation_expired': False,  # expired hold -> free
            'confirmed': True,
            'checked_in': True,
            'in_progress': True,
            'completed': True,
            'future_status': True,                  # fail closed
        }
        for status, expected in matrix.items():
            hold = None if status != 'pending_confirmation_expired' else expired
            self.assertEqual(
                self.Availability._status_blocks(status, hold, now_naive),
                expected,
                msg=status)

    # ------------------------------------------------------------------
    # slot generation
    # ------------------------------------------------------------------
    def test_duration_and_slot_interval(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        slots = self._slots(
            self.business_utc, self.service_60, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        starts = [s['start'] for s in slots]
        ends = [s['end'] for s in slots]
        self.assertEqual(
            starts[0], datetime.combine(self.leave_date, time(9)).replace(
                tzinfo=UTC))
        self.assertEqual(
            ends[-1], datetime.combine(self.leave_date, time(18)).replace(
                tzinfo=UTC))
        for start, end in zip(starts, ends):
            self.assertEqual(end - start, timedelta(hours=1))

    def test_grid_anchored_at_working_interval_start(self):
        calendar = self._make_schedule('Odd Start', [('0', 9.5, 17.5)])
        self.staff_1.write({'working_schedule_id': calendar.id})
        starts = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertEqual(
            min(starts), datetime.combine(self.leave_date, time(9, 30)).replace(
                tzinfo=UTC))

    def test_only_available_slots_returned(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        self._make_booking(
            self.staff_1,
            datetime.combine(self.leave_date, time(10)).replace(tzinfo=UTC),
            datetime.combine(self.leave_date, time(10, 30)).replace(
                tzinfo=UTC))
        slots = self._slots(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        for slot in slots:
            self.assertEqual(slot['staff'], self.staff_1)
            self.assertEqual(slot['end'] - slot['start'],
                             timedelta(minutes=30))

    def test_minimum_notice(self):
        self.business_utc.write({'minimum_booking_notice': 60})
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        # now 10:00 UTC, notice 60 -> slots before 11:00 rejected on today.
        starts = self._slot_starts(
            self.business_utc, self.service_30, self.today,
            staff=self.staff_1, now=self.now_utc)
        self.assertNotIn(datetime.combine(
            self.today, time(10, 30)).replace(tzinfo=UTC), starts)
        self.assertIn(datetime.combine(
            self.today, time(11)).replace(tzinfo=UTC), starts)

    def test_inclusive_advance_booking_horizon(self):
        self.business_utc.write({'advance_booking_limit': 1})
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        slots = self._slots(
            self.business_utc, self.service_30, self.test_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertTrue(slots)
        beyond = self.test_date + timedelta(days=1)
        self.assertEqual(
            self._slots(self.business_utc, self.service_30, beyond,
                        staff=self.staff_1, now=self.now_utc), [])

    def test_past_date_no_slots(self):
        yesterday = self.today - timedelta(days=1)
        self.assertEqual(
            self._slots(self.business_utc, self.service_30, yesterday,
                        staff=self.staff_1, now=self.now_utc), [])

    # ------------------------------------------------------------------
    # specific staff vs any staff
    # ------------------------------------------------------------------
    def test_specific_staff_availability(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        self.staff_2.write({'working_schedule_id': calendar.id})
        self._make_booking(
            self.staff_1,
            datetime.combine(self.leave_date, time(10)).replace(tzinfo=UTC),
            datetime.combine(self.leave_date, time(10, 30)).replace(
                tzinfo=UTC))
        s1 = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertNotIn(datetime.combine(
            self.leave_date, time(10)).replace(tzinfo=UTC), s1)
        s2 = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_2, now=self.now_utc)
        self.assertIn(datetime.combine(
            self.leave_date, time(10)).replace(tzinfo=UTC), s2)

    def test_any_staff_union_and_dedup(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        self.staff_2.write({'working_schedule_id': calendar.id})
        slots = self._slots(
            self.business_utc, self.service_30, self.leave_date,
            staff=None, now=self.now_utc)
        starts = [s['start'] for s in slots]
        self.assertEqual(len(starts), len(set(starts)))
        for slot in slots:
            self.assertIn(slot['staff'], (self.staff_1, self.staff_2))

    def test_any_staff_least_loaded_tie_break_lowest_id(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        self.staff_2.write({'working_schedule_id': calendar.id})
        self._make_booking(
            self.staff_2,
            datetime.combine(self.leave_date, time(9)).replace(tzinfo=UTC),
            datetime.combine(self.leave_date, time(9, 30)).replace(
                tzinfo=UTC))
        slots = self._slots(
            self.business_utc, self.service_30, self.leave_date,
            staff=None, now=self.now_utc)
        slot_09 = [s for s in slots
                   if s['start'] == datetime.combine(
                       self.leave_date, time(9)).replace(tzinfo=UTC)]
        self.assertEqual(len(slot_09), 1)
        self.assertEqual(slot_09[0]['staff'], self.staff_1)

    def test_any_staff_unavailable_for_slot_not_selected(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        self.staff_2.write({'working_schedule_id': calendar.id})
        self._make_booking(
            self.staff_1,
            datetime.combine(self.leave_date, time(10)).replace(tzinfo=UTC),
            datetime.combine(self.leave_date, time(10, 30)).replace(
                tzinfo=UTC))
        slots = self._slots(
            self.business_utc, self.service_30, self.leave_date,
            staff=None, now=self.now_utc)
        slot_10 = [s for s in slots
                   if s['start'] == datetime.combine(
                       self.leave_date, time(10)).replace(tzinfo=UTC)]
        self.assertEqual(len(slot_10), 1)
        self.assertEqual(slot_10[0]['staff'], self.staff_2)

    def test_reschedule_exclusion_ignores_current_booking(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        booking = self._make_booking(
            self.staff_1,
            datetime.combine(self.leave_date, time(10)).replace(tzinfo=UTC),
            datetime.combine(self.leave_date, time(10, 30)).replace(
                tzinfo=UTC))
        starts_no_excl = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertNotIn(datetime.combine(
            self.leave_date, time(10)).replace(tzinfo=UTC), starts_no_excl)
        starts_excl = self._slot_starts(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, exclude_booking=booking, now=self.now_utc)
        self.assertIn(datetime.combine(
            self.leave_date, time(10)).replace(tzinfo=UTC), starts_excl)

    # ------------------------------------------------------------------
    # timezone / DST
    # ------------------------------------------------------------------
    def test_utc_local_conversion(self):
        calendar = self._work_week_schedule('Kolkata Schedule')
        kolkata_staff = self.Staff.create({
            'name': 'Kolkata Staff',
            'business_id': self.business_kolkata.id,
        })
        self.business_kolkata.write({'working_schedule_id': calendar.id})
        kolkata_staff.write({'working_schedule_id': calendar.id})
        kolkata_service = self.Service.create({
            'name': 'Kolkata Service',
            'business_id': self.business_kolkata.id,
            'duration': 30,
            'slot_interval': 30,
        })
        kolkata_service.write({'staff_ids': [(6, 0, [kolkata_staff.id])]})
        slots = self._slots(
            self.business_kolkata, kolkata_service, self.test_date,
            staff=kolkata_staff, now=self.now_utc)
        self.assertTrue(slots)
        # Asia/Kolkata is UTC+5:30: 09:00 local = 03:30 UTC.
        self.assertEqual(slots[0]['local_start'], '09:00')
        self.assertEqual(slots[0]['start'].hour, 3)
        self.assertEqual(slots[0]['start'].minute, 30)

    def test_spring_forward_nonexistent_local_time_rejected(self):
        ny = self.Business.create({
            'name': 'NY Business', 'timezone': 'America/New_York',
            'manager_user_ids': [(6, 0, [self.manager_1.id])],})
        ny_staff = self.Staff.create({
            'name': 'NY Staff', 'business_id': ny.id,})
        calendar = self.Calendar.create({
            'name': 'NY Schedule', 'calendar_type': 'fixed',
            'company_id': self.env.company.id,
            'attendance_ids': [(0, 0, {
                'dayofweek': '6', 'hour_from': 0, 'hour_to': 4})],})  # Sunday
        ny_staff.write({'working_schedule_id': calendar.id})
        service = self.Service.create({
            'name': 'Early Service', 'business_id': ny.id,
            'duration': 30, 'slot_interval': 30,})
        service.write({'staff_ids': [(6, 0, [ny_staff.id])]})
        # 2026-03-08 (Sunday): 02:00-03:00 does not exist (spring forward).
        # Pin "now" to that date so it is not rejected as PAST_DATE.
        now_ny = datetime(2026, 3, 8, 12, 0, 0, tzinfo=UTC)
        result = self.Availability.validate_slot(
            ny, service, date(2026, 3, 8), '02:00',
            staff=ny_staff, now=now_ny)
        self.assertFalse(result['available'])
        self.assertEqual(result['reason'], 'INVALID_LOCAL_TIME')

    def test_fall_back_ambiguous_time_fold_zero(self):
        ny = self.Business.create({
            'name': 'NY2 Business', 'timezone': 'America/New_York',
            'manager_user_ids': [(6, 0, [self.manager_1.id])],})
        ny_staff = self.Staff.create({
            'name': 'NY2 Staff', 'business_id': ny.id,})
        calendar = self.Calendar.create({
            'name': 'NY2 Schedule', 'calendar_type': 'fixed',
            'company_id': self.env.company.id,
            'attendance_ids': [(0, 0, {
                'dayofweek': '6', 'hour_from': 0, 'hour_to': 4})],})  # Sunday
        ny_staff.write({'working_schedule_id': calendar.id})
        service = self.Service.create({
            'name': 'Early2 Service', 'business_id': ny.id,
            'duration': 30, 'slot_interval': 30,})
        service.write({'staff_ids': [(6, 0, [ny_staff.id])]})
        # 2026-11-01 (Sunday): 01:00-02:00 occurs twice. fold=0 -> first.
        now_ny = datetime(2026, 11, 1, 12, 0, 0, tzinfo=UTC)
        result = self.Availability.validate_slot(
            ny, service, date(2026, 11, 1), '01:30',
            staff=ny_staff, now=now_ny)
        self.assertTrue(result['available'])
        # fold=0 (EDT, UTC-4) -> 05:30 UTC, not fold=1 (EST, UTC-5 -> 06:30).
        self.assertEqual(result['slot']['start'].hour, 5)
        self.assertEqual(result['slot']['start'].minute, 30)

    def test_server_timezone_does_not_affect_output(self):
        calendar = self._work_week_schedule()
        self.business_utc.write({'working_schedule_id': calendar.id})
        self.staff_1.write({'working_schedule_id': calendar.id})
        slots = self._slots(
            self.business_utc, self.service_30, self.leave_date,
            staff=self.staff_1, now=self.now_utc)
        self.assertEqual(slots[0]['local_start'], '09:00')
        self.assertEqual(slots[-1]['local_end'], '18:00')

    # ------------------------------------------------------------------
    # validation
    # ------------------------------------------------------------------
    def test_validate_slot_available(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        result = self.Availability.validate_slot(
            self.business_utc, self.service_30, self.leave_date, '10:00',
            staff=self.staff_1, now=self.now_utc)
        self.assertTrue(result['available'])
        self.assertIsNone(result['reason'])
        self.assertEqual(result['staff'], self.staff_1)

    def test_validate_slot_unavailable(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        self._make_booking(
            self.staff_1,
            datetime.combine(self.leave_date, time(10)).replace(tzinfo=UTC),
            datetime.combine(self.leave_date, time(10, 30)).replace(
                tzinfo=UTC))
        result = self.Availability.validate_slot(
            self.business_utc, self.service_30, self.leave_date, '10:00',
            staff=self.staff_1, now=self.now_utc)
        self.assertFalse(result['available'])
        self.assertEqual(result['reason'], 'SLOT_UNAVAILABLE')

    def test_validate_slot_past_date(self):
        result = self.Availability.validate_slot(
            self.business_utc, self.service_30,
            self.today - timedelta(days=1), '10:00',
            staff=self.staff_1, now=self.now_utc)
        self.assertFalse(result['available'])
        self.assertEqual(result['reason'], 'PAST_DATE')

    def test_validate_slot_out_of_horizon(self):
        self.business_utc.write({'advance_booking_limit': 0})
        result = self.Availability.validate_slot(
            self.business_utc, self.service_30, self.test_date, '10:00',
            staff=self.staff_1, now=self.now_utc)
        self.assertFalse(result['available'])
        self.assertEqual(result['reason'], 'OUT_OF_HORIZON')

    def test_validate_slot_malformed_time(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        result = self.Availability.validate_slot(
            self.business_utc, self.service_30, self.test_date, '25:00',
            staff=self.staff_1, now=self.now_utc)
        self.assertFalse(result['available'])
        self.assertEqual(result['reason'], 'INVALID_LOCAL_TIME')

    def test_select_staff_for_slot(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        self.staff_2.write({'working_schedule_id': calendar.id})
        self._make_booking(
            self.staff_2,
            datetime.combine(self.leave_date, time(9)).replace(tzinfo=UTC),
            datetime.combine(self.leave_date, time(9, 30)).replace(
                tzinfo=UTC))
        staff = self.Availability.select_staff_for_slot(
            self.business_utc, self.service_30, self.leave_date, '09:00',
            now=self.now_utc)
        self.assertEqual(staff, self.staff_1)

    def test_select_staff_for_unavailable_slot(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        self.staff_2.write({'working_schedule_id': calendar.id})
        self._make_booking(
            self.staff_1,
            datetime.combine(self.leave_date, time(9)).replace(tzinfo=UTC),
            datetime.combine(self.leave_date, time(9, 30)).replace(
                tzinfo=UTC))
        self._make_booking(
            self.staff_2,
            datetime.combine(self.leave_date, time(9)).replace(tzinfo=UTC),
            datetime.combine(self.leave_date, time(9, 30)).replace(
                tzinfo=UTC))
        staff = self.Availability.select_staff_for_slot(
            self.business_utc, self.service_30, self.leave_date, '09:00',
            now=self.now_utc)
        self.assertEqual(len(staff), 0)

    # ------------------------------------------------------------------
    # dates endpoint
    # ------------------------------------------------------------------
    def test_available_dates_range(self):
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        self.business_utc.write({'advance_booking_limit': 2})
        dates = self.Availability.get_available_dates(
            self.business_utc, self.service_30, staff=self.staff_1,
            now=self.now_utc)
        self.assertEqual(len(dates), 3)
        self.assertTrue(all(d['available'] for d in dates))
        self.assertEqual(dates[0]['date'], self.today)

    def test_available_dates_clamped_to_horizon(self):
        self.business_utc.write({'advance_booking_limit': 1})
        calendar = self._work_week_schedule()
        self.staff_1.write({'working_schedule_id': calendar.id})
        dates = self.Availability.get_available_dates(
            self.business_utc, self.service_30,
            from_date=self.today,
            to_date=self.test_date + timedelta(days=5),
            staff=self.staff_1, now=self.now_utc)
        self.assertEqual(len(dates), 2)  # today and tomorrow only
        self.assertFalse(any(d['date'] > self.test_date for d in dates))

    def test_available_dates_no_schedule_all_false(self):
        # staff_2 assigned to service_30 but neither has a schedule.
        dates = self.Availability.get_available_dates(
            self.business_utc, self.service_30, staff=self.staff_2,
            now=self.now_utc)
        self.assertTrue(dates)
        self.assertFalse(any(d['available'] for d in dates))
