# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Batch 2.3B.1 Cancellation Rate report tests (PRD §15, Rev5 C1-C37).

Fixtures follow test_appointment_reports_views conventions (new_test_user
groups, SQL bypass of protected lifecycle fields). Default-range cases
compute business-local today at runtime via the Dashboard helper.
"""

from datetime import date, datetime, timedelta

from odoo.exceptions import AccessError, ValidationError
from psycopg2 import IntegrityError

from odoo.tests.common import TransactionCase, new_test_user
from odoo.tools import get_lang


def _expected_week_starts(span_start, span_end, env):
    first_week_day = int(get_lang(env).week_start) - 1
    offset = (span_start.weekday() - first_week_day) % 7
    current = span_start - timedelta(days=offset)
    starts = []
    while current <= span_end:
        starts.append(current)
        current += timedelta(days=7)
    return starts


def _domain_leaves(domain):
    """Flatten a (flat polish) domain into its leaf tuples."""
    leaves = []
    for item in domain or []:
        if isinstance(item, (list, tuple)) and len(item) == 3 \
                and isinstance(item[0], str) and item[0] not in ('&', '|'):
            leaves.append(tuple(item))
    return leaves


class TestCancellationRateReport(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Report = cls.env['appointment.cancellation_rate_report']
        cls.Booking = cls.env['appointment.booking']
        cls.Partner = cls.env['res.partner']
        cls.manager = new_test_user(
            cls.env, login='crr_manager',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.manager2 = new_test_user(
            cls.env, login='crr_manager2',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.mgr_both = new_test_user(
            cls.env, login='crr_mgr_both',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.mgr_a_staff_b = new_test_user(
            cls.env, login='crr_mgr_a_staff_b',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.staff_user = new_test_user(
            cls.env, login='crr_staff',
            groups='knk_appointment_booking.group_appointment_user')
        cls.portal = new_test_user(
            cls.env, login='crr_portal', groups='base.group_portal')
        cls.admin = cls.env.ref('base.user_admin')

        cls.biz_k = cls.env['appointment.business'].create({
            'name': 'CRR Kolkata',
            'manager_user_ids': [(6, 0, [cls.manager.id,
                                          cls.mgr_both.id,
                                          cls.mgr_a_staff_b.id])],
            'user_user_ids': [(6, 0, [cls.staff_user.id])],
            'timezone': 'Asia/Kolkata',
        })
        cls.biz_ny = cls.env['appointment.business'].create({
            'name': 'CRR New York',
            'manager_user_ids': [(6, 0, [cls.manager2.id,
                                          cls.mgr_both.id])],
            'user_user_ids': [(6, 0, [cls.mgr_a_staff_b.id])],
            'timezone': 'America/New_York',
        })
        cls.svc_k = cls.env['appointment.service'].create({
            'name': 'CRR Service K', 'business_id': cls.biz_k.id,
            'duration': 30, 'price': 100.0, 'booking_enabled': True,
            'currency_id': cls.biz_k.currency_id.id,
        })
        cls.svc_ny = cls.env['appointment.service'].create({
            'name': 'CRR Service NY', 'business_id': cls.biz_ny.id,
            'duration': 30, 'price': 100.0, 'booking_enabled': True,
            'currency_id': cls.biz_ny.currency_id.id,
        })
        cls.staff_k1 = cls.env['appointment.staff'].create({
            'name': 'CRR Staff K1', 'business_id': cls.biz_k.id,
            'user_id': cls.staff_user.id,
        })
        cls.staff_k2 = cls.env['appointment.staff'].create({
            'name': 'CRR Staff K2', 'business_id': cls.biz_k.id,
        })
        cls.staff_ny = cls.env['appointment.staff'].create({
            'name': 'CRR Staff NY', 'business_id': cls.biz_ny.id,
        })
        cls.svc_k.write({'staff_ids': [(6, 0, [cls.staff_k1.id,
                                                cls.staff_k2.id])]})
        cls.svc_ny.write({'staff_ids': [(6, 0, [cls.staff_ny.id])]})
        cls.cust = cls.Partner.create({'name': 'CRR Customer'})

        # --- Explicit-window fixtures (biz K) ---
        # 2026-01-05: plan §7.4 set (2 cancelled, 1 draft, 7 eligible)
        cls.jan5 = [
            cls._make(cls.staff_k1, '2026-01-05', 'draft'),
            cls._make(cls.staff_k1, '2026-01-05', 'cancelled'),
            cls._make(cls.staff_k2, '2026-01-05', 'cancelled'),
            cls._make(cls.staff_k1, '2026-01-05', 'confirmed'),
            cls._make(cls.staff_k1, '2026-01-05',
                      'pending_confirmation'),
            cls._make(cls.staff_k1, '2026-01-05', 'pending_payment'),
            cls._make(cls.staff_k2, '2026-01-05', 'completed'),
            cls._make(cls.staff_k2, '2026-01-05', 'rejected'),
            cls._make(cls.staff_k2, '2026-01-05', 'no_show'),
            cls._make(cls.staff_k2, '2026-01-05', 'checked_in'),
        ]
        cls.jan7_confirmed = cls._make(
            cls.staff_k1, '2026-01-07', 'confirmed')
        cls.dec31_cancelled = cls._make(
            cls.staff_k1, '2025-12-31', 'cancelled')
        # Valid vs expired pending holds (pending_payment on Jan 5).
        pending = [b for b in cls.jan5
                   if b.booking_status == 'pending_payment'][0]
        cls.env.cr.execute(
            "UPDATE appointment_booking SET hold_expires_at = %s "
            "WHERE id = %s",
            ['2999-01-01 00:00:00', pending.id])
        cls.feb2_cancelled = cls._make(
            cls.staff_k1, '2026-02-02', 'cancelled')
        cls.feb2_confirmed = cls._make(
            cls.staff_k1, '2026-02-02', 'confirmed')
        cls.feb9_confirmed = cls._make(
            cls.staff_k2, '2026-02-09', 'confirmed')
        cls.feb17_confirmed = cls._make(
            cls.staff_k1, '2026-02-17', 'confirmed')
        cls.mar10_cancelled = cls._make(
            cls.staff_k1, '2026-03-10', 'cancelled')
        cls.mar10_confirmed = cls._make(
            cls.staff_k2, '2026-03-10', 'confirmed')
        cls.may10_confirmed = cls._make(
            cls.staff_k1, '2026-05-10', 'confirmed')
        cls.apr1_cancelled = cls._make(
            cls.staff_k1, '2026-04-01', 'cancelled')
        cls.apr3_confirmed = cls._make(
            cls.staff_k1, '2026-04-03', 'confirmed')

        # --- NY fixtures (explicit January window, for isolation) ---
        cls.ny_cancelled = cls._make(
            cls.staff_ny, '2026-01-05', 'cancelled',
            business=cls.biz_ny, service=cls.svc_ny)
        cls.ny_confirmed = cls._make(
            cls.staff_ny, '2026-01-05', 'confirmed',
            business=cls.biz_ny, service=cls.svc_ny)

        # --- Default-window fixtures (business-local today edges) ---
        dashboard = cls.env['appointment.dashboard']
        cls.today_k = dashboard._business_today(cls.biz_k.timezone)
        cls.today_ny = dashboard._business_today(cls.biz_ny.timezone)
        cls.k_edge = [
            cls._make(cls.staff_k1, cls.today_k.isoformat(), 'cancelled'),
            cls._make(cls.staff_k1,
                      (cls.today_k - timedelta(days=29)).isoformat(),
                      'cancelled'),
            cls._make(cls.staff_k1,
                      (cls.today_k - timedelta(days=30)).isoformat(),
                      'cancelled'),
            cls._make(cls.staff_k1, cls.today_k.isoformat(), 'confirmed'),
        ]
        cls.ny_edge = [
            cls._make(cls.staff_ny, cls.today_ny.isoformat(), 'cancelled',
                      business=cls.biz_ny, service=cls.svc_ny),
            cls._make(cls.staff_ny,
                      (cls.today_ny - timedelta(days=29)).isoformat(),
                      'cancelled',
                      business=cls.biz_ny, service=cls.svc_ny),
            cls._make(cls.staff_ny,
                      (cls.today_ny - timedelta(days=30)).isoformat(),
                      'cancelled',
                      business=cls.biz_ny, service=cls.svc_ny),
        ]

    @classmethod
    def _make(cls, staff, day, status, business=None, service=None):
        business = business or cls.biz_k
        service = service or cls.svc_k
        start = f'{day} 09:00:00'
        end_dt = (datetime.fromisoformat(start) + timedelta(minutes=30))
        booking = cls.Booking.create({
            'business_id': business.id,
            'service_id': service.id,
            'staff_id': staff.id,
            'customer_id': cls.cust.id,
            'start_datetime': start,
            'end_datetime': end_dt.strftime('%Y-%m-%d %H:%M:%S'),
            'appointment_date': date.fromisoformat(day),
            'service_price': 100.0,
            'currency_id': business.currency_id.id,
        })
        cls.env.cr.execute(
            "UPDATE appointment_booking SET booking_status = %s "
            "WHERE id = %s", [status, booking.id])
        booking.invalidate_recordset()
        return booking

    # ------------------------------------------------------------------
    def _generate(self, user, **filters):
        """Create a wizard as <user> with filter fields and generate.

        Returns the wizard record (exceptions from create/generate
        propagate, which security tests assert on)."""
        vals = {}
        for key, value in filters.items():
            if key in ('date_from', 'date_to') and isinstance(value, str):
                try:
                    value = date.fromisoformat(value)
                except ValueError:
                    pass  # let ORM field conversion raise on create
            vals[key] = value
        wizard = self.Report.with_user(user).create(vals)
        wizard.action_generate()
        return wizard

    def _data(self, user, **filters):
        """Shim preserving the former JSON assertions' shape."""
        wizard = self._generate(user, **filters)
        _scoped, ranges = wizard._scoped_businesses()
        periods = [{
            'period': line.period_start.isoformat(),
            'cancelled': line.cancelled,
            'total': line.total,
            'rate': line.rate if line.total else None,
        } for line in wizard.line_ids]
        return {
            'wizard': wizard,
            'kpis': {
                'cancelled': wizard.cancelled_count,
                'total': wizard.total_count,
                'rate': wizard.rate if wizard.total_count else None,
            },
            'periods': periods,
            'business_ranges': {
                str(bid): [s.isoformat(), e.isoformat()]
                for bid, (s, e) in ranges.items()
            },
        }

    def _ranges(self, data):
        return {
            int(bid): (date.fromisoformat(r[0]), date.fromisoformat(r[1]))
            for bid, r in data['business_ranges'].items()
        }

    def _period_map(self, data):
        return {p['period']: p for p in data['periods']}

    # --- Calculation (C1-C13, C22) ---
    def test_c01_hand_calculated_headline(self):
        data = self._data(self.manager, date_from='2026-01-05',
                          date_to='2026-01-07', grouping='day')
        # Jan5: 2 cancelled / 9 eligible; Jan7: 0/1 -> 2/10 = 20.0%
        self.assertEqual(data['kpis']['cancelled'], 2)
        self.assertEqual(data['kpis']['total'], 10)
        self.assertEqual(data['kpis']['rate'], 20.0)

    def test_c02_cancelled_in_denominator(self):
        data = self._data(self.manager, date_from='2026-01-05',
                          date_to='2026-01-05')
        self.assertEqual(data['kpis']['total'], 9)

    def test_c03_draft_excluded(self):
        only_draft = self._make(self.staff_k1, '2026-06-01', 'draft')
        self.assertTrue(only_draft)
        data = self._data(self.manager, date_from='2026-06-01',
                          date_to='2026-06-01')
        self.assertEqual(data['kpis']['total'], 0)
        self.assertEqual(data['kpis']['cancelled'], 0)

    def test_c04_rejected_included(self):
        data = self._data(self.manager, date_from='2026-01-05',
                          date_to='2026-01-05', staff_id=self.staff_k2.id)
        # staff_k2 on Jan5: cancelled, completed, rejected, no_show,
        # checked_in -> denominator 5 (rejected included)
        self.assertEqual(data['kpis']['total'], 5)

    def test_c05_no_show_included(self):
        booking = self._make(self.staff_k1, '2026-06-02', 'no_show')
        self.assertTrue(booking)
        data = self._data(self.manager, date_from='2026-06-02',
                          date_to='2026-06-02')
        self.assertEqual(data['kpis']['total'], 1)
        self.assertEqual(data['kpis']['rate'], 0.0)

    def test_c06_all_pending_included(self):
        self._make(self.staff_k1, '2026-06-03', 'pending_confirmation')
        self._make(self.staff_k1, '2026-06-03', 'pending_payment')
        self._make(self.staff_k1, '2026-06-03', 'confirmed')
        data = self._data(self.manager, date_from='2026-06-03',
                          date_to='2026-06-03')
        self.assertEqual(data['kpis']['total'], 3)

    def test_c07_draft_origin_cancellation_counted_identically(self):
        # Origin is indistinguishable (D7): a cancelled booking counts
        # in numerator+denominator regardless of its prior status.
        data = self._data(self.manager, date_from='2026-01-05',
                          date_to='2026-01-05')
        self.assertEqual(data['kpis']['cancelled'], 2)
        self.assertEqual(data['kpis']['total'], 9)

    def test_c08_cancellation_after_confirmation_counted(self):
        self._make(self.staff_k1, '2026-06-04', 'cancelled')
        self._make(self.staff_k1, '2026-06-04', 'confirmed')
        data = self._data(self.manager, date_from='2026-06-04',
                          date_to='2026-06-04')
        self.assertEqual(data['kpis']['cancelled'], 1)
        self.assertEqual(data['kpis']['total'], 2)
        self.assertEqual(data['kpis']['rate'], 50.0)

    def test_c09_valid_pending_hold_in_denominator(self):
        data = self._data(self.manager, date_from='2026-01-05',
                          date_to='2026-01-05')
        self.assertEqual(data['kpis']['total'], 9)

    def test_c10_expired_pending_hold_in_denominator(self):
        booking = self._make(self.staff_k1, '2026-06-05',
                             'pending_confirmation')
        self.env.cr.execute(
            "UPDATE appointment_booking SET hold_expires_at = %s "
            "WHERE id = %s", ['2000-01-01 00:00:00', booking.id])
        booking.invalidate_recordset()
        data = self._data(self.manager, date_from='2026-06-05',
                          date_to='2026-06-05')
        self.assertEqual(data['kpis']['total'], 1)

    def test_c11_pending_without_hold_in_denominator(self):
        self._make(self.staff_k1, '2026-06-06', 'pending_confirmation')
        data = self._data(self.manager, date_from='2026-06-06',
                          date_to='2026-06-06')
        self.assertEqual(data['kpis']['total'], 1)

    def test_c12_appointment_date_basis(self):
        jan = self._data(self.manager, date_from='2026-01-05',
                         date_to='2026-01-05')
        self.assertEqual(jan['kpis']['cancelled'], 2)
        # created today but appointment_date in January: a range around
        # the real today must not count the January bookings.
        today = self.today_k.isoformat()
        wizard = self._generate(
            self.manager, date_from=today, date_to=today)
        jan_ids = {b.id for b in self.jan5}
        domain = wizard.action_open_bookings()['domain']
        found = self.Booking.with_user(self.manager).search(domain)
        self.assertFalse(jan_ids & set(found.ids))

    def test_c13_zero_denominator_safe(self):
        data = self._data(self.manager, date_from='2026-06-10',
                          date_to='2026-06-12')
        self.assertEqual(data['kpis']['total'], 0)
        self.assertIsNone(data['kpis']['rate'])
        self.assertEqual(len(data['periods']), 3)
        for period in data['periods']:
            self.assertEqual(
                (period['cancelled'], period['total'], period['rate']),
                (0, 0, None))

    def test_c22_first_day_inclusion(self):
        data = self._data(self.manager, date_from='2026-01-05',
                          date_to='2026-01-05')
        self.assertEqual(data['kpis']['cancelled'], 2)
        self.assertEqual(data['kpis']['total'], 9)

    # --- Security (C14-C21, C24) ---
    def test_c14_manager_sees_only_own_businesses(self):
        data = self._data(self.manager)
        self.assertEqual(set(self._ranges(data)), {self.biz_k.id})

    def test_c15_staff_filter_isolation(self):
        data = self._data(
            self.manager, date_from='2026-01-05', date_to='2026-01-05',
            staff_id=self.staff_k2.id)
        self.assertEqual(data['kpis']['cancelled'], 1)
        self.assertEqual(data['kpis']['total'], 5)

    def test_c16_timezone_date_boundaries(self):
        # Direct Date comparisons: bookings on both edge dates count.
        data = self._data(self.manager, date_from='2026-01-05',
                          date_to='2026-01-07')
        self.assertEqual(data['kpis']['total'], 10)
        self.assertEqual(data['periods'][0]['period'], '2026-01-05')
        self.assertEqual(data['periods'][-1]['period'], '2026-01-07')

    def test_c17_staff_and_portal_denied(self):
        with self.assertRaises(AccessError):
            self._data(self.staff_user)
        with self.assertRaises(AccessError):
            self._data(self.portal)

    def test_c18_business_filter_manipulation_blocked(self):
        with self.assertRaises(AccessError):
            self._data(self.manager, business_id=self.biz_ny.id)
        with self.assertRaises(AccessError):
            self._data(self.manager, staff_id=self.staff_ny.id)
        with self.assertRaises(AccessError):
            self._data(self.manager, service_id=self.svc_ny.id)
        # Nonexistent business id is rejected at create (FK) — either
        # way it can never widen scope.
        with self.assertRaises((AccessError, IntegrityError)):
            self._data(self.manager, business_id=999999)

    def test_c20_manager_of_a_staff_of_b_isolation(self):
        data = self._data(
            self.mgr_a_staff_b, date_from='2026-01-05',
            date_to='2026-01-05')
        self.assertEqual(set(self._ranges(data)), {self.biz_k.id})
        self.assertEqual(data['kpis']['cancelled'], 2)
        with self.assertRaises(AccessError):
            self._data(self.mgr_a_staff_b, business_id=self.biz_ny.id,
                       date_from='2026-01-05', date_to='2026-01-05')

    def test_c21_direct_wizard_invocation_roles(self):
        for user in (self.staff_user, self.portal):
            with self.assertRaises(AccessError):
                self._generate(user)
        for user in (self.manager, self.admin):
            wizard = self._generate(user)
            self.assertTrue(wizard.line_ids)
        # Menu + wizard/line ACL wiring (cru manager: no unlink).
        menu = self.env.ref(
            'knk_appointment_booking.menu_appointment_cancellation_rate')
        manager_group = self.env.ref(
            'knk_appointment_booking.group_appointment_manager')
        system_group = self.env.ref('base.group_system')
        self.assertIn(manager_group, menu.group_ids)
        self.assertIn(system_group, menu.group_ids)
        self.assertTrue(self.manager.has_group(
            'knk_appointment_booking.group_appointment_manager'))
        self.assertEqual(
            menu.action,
            self.env.ref(
                'knk_appointment_booking.'
                'appointment_cancellation_rate_default_action'))
        for model in ('appointment.cancellation_rate_report',
                      'appointment.cancellation_rate_report.line'):
            access = self.env['ir.access'].search([
                ('model_id.model', '=', model)])
            self.assertEqual(len(access), 2)
        wizard = self._generate(self.manager)
        with self.assertRaises(AccessError):
            wizard.with_user(self.manager).unlink()

    def test_c24_cross_business_leakage(self):
        data = self._data(
            self.mgr_a_staff_b, date_from='2026-01-05',
            date_to='2026-01-05')
        self.assertEqual(data['kpis']['cancelled'], 2)
        for period in data['periods']:
            self.assertLessEqual(period['cancelled'], 2)
        domain = data['wizard'].action_open_bookings()['domain']
        found = self.Booking.with_user(
            self.mgr_a_staff_b).search(domain)
        self.assertFalse(self.ny_cancelled.id in found.ids)

    # --- Chart (C23 adapted, C25-C35) ---
    def test_c23_date_range_end_inclusion(self):
        # B.1 adaptation of the calendar-boundary case: appointment_date
        # filtering is direct Date comparison — last day included,
        # day after excluded (calendar half-open case belongs to 2.3B.2).
        data = self._data(self.manager, date_from='2026-01-07',
                          date_to='2026-01-07')
        self.assertEqual(data['kpis']['total'], 1)
        data = self._data(self.manager, date_from='2026-01-07',
                          date_to='2026-01-08')
        self.assertEqual(data['kpis']['total'], 1)

    def test_c25_multi_period_trend(self):
        data = self._data(self.manager, date_from='2026-01-05',
                          date_to='2026-01-07', grouping='day')
        periods = self._period_map(data)
        self.assertEqual(periods['2026-01-05']['cancelled'], 2)
        self.assertEqual(periods['2026-01-05']['total'], 9)
        self.assertEqual(periods['2026-01-06'],
                         {'period': '2026-01-06', 'cancelled': 0,
                          'total': 0, 'rate': None})
        self.assertEqual(periods['2026-01-07']['cancelled'], 0)
        self.assertEqual(periods['2026-01-07']['total'], 1)

    def test_c26_chart_business_isolation(self):
        data = self._data(
            self.manager, date_from='2026-01-05', date_to='2026-01-05',
            grouping='day')
        self.assertEqual(data['periods'][0]['cancelled'], 2)
        self.assertEqual(data['periods'][0]['total'], 9)

    def test_c27_day_grouping_merge(self):
        data = self._data(self.manager, date_from='2026-01-05',
                          date_to='2026-01-07', grouping='day')
        self.assertEqual(len(data['periods']), 3)
        self.assertEqual(data['periods'][2]['rate'], 0.0)

    def test_c28_week_grouping_locale_start(self):
        start, end = date(2026, 2, 1), date(2026, 2, 15)
        data = self._data(self.manager, date_from=start.isoformat(),
                          date_to=end.isoformat(), grouping='week')
        expected = _expected_week_starts(start, end, self.env)
        self.assertEqual(
            [p['period'] for p in data['periods']],
            [d.isoformat() for d in expected])
        self.assertEqual(sum(p['cancelled'] for p in data['periods']), 1)
        self.assertEqual(sum(p['total'] for p in data['periods']), 3)

    def test_c29_month_grouping(self):
        data = self._data(self.manager, date_from='2026-03-01',
                          date_to='2026-05-31', grouping='month')
        periods = self._period_map(data)
        self.assertEqual(periods['2026-03-01']['cancelled'], 1)
        self.assertEqual(periods['2026-03-01']['total'], 2)
        self.assertEqual(periods['2026-05-01']['total'], 1)

    def test_c30_invalid_grouping_rejected(self):
        # Selection field rejects invalid values at create (ValueError)
        # before generation validation ever runs.
        with self.assertRaises((ValidationError, ValueError)):
            self._data(self.manager, grouping='year')
        with self.assertRaises((ValidationError, ValueError)):
            self._data(self.manager, grouping='quarter')

    def test_c31_chart_headline_parity(self):
        for grouping in ('day', 'week', 'month'):
            data = self._data(self.manager, date_from='2026-01-05',
                              date_to='2026-01-07', grouping=grouping)
            self.assertEqual(
                sum(p['cancelled'] for p in data['periods']),
                data['kpis']['cancelled'])
            self.assertEqual(
                sum(p['total'] for p in data['periods']),
                data['kpis']['total'])

    def test_c32_range_validation(self):
        with self.assertRaises(ValidationError):
            self._data(self.manager, date_from='2026-01-01',
                       date_to='2027-01-02')  # 367 days
        with self.assertRaises(ValidationError):
            self._data(self.manager, date_from='2026-01-07',
                       date_to='2026-01-05')
        with self.assertRaises(ValidationError):
            self._data(self.manager, date_from='2026-01-05')
        with self.assertRaises((ValidationError, ValueError)):
            self._data(self.manager, date_from='not-a-date',
                       date_to='2026-01-07')

    def test_c33_missing_periods_included(self):
        data = self._data(self.manager, date_from='2026-04-01',
                          date_to='2026-04-05', grouping='day')
        self.assertEqual(len(data['periods']), 5)
        periods = self._period_map(data)
        for day in ('2026-04-02', '2026-04-04', '2026-04-05'):
            self.assertEqual(
                (periods[day]['cancelled'], periods[day]['total'],
                 periods[day]['rate']), (0, 0, None))

    def test_c34_zero_rate_with_denominator(self):
        data = self._data(self.manager, date_from='2026-01-07',
                          date_to='2026-01-07')
        self.assertEqual(data['periods'][0]['rate'], 0.0)
        self.assertIsNotNone(data['periods'][0]['rate'])

    def test_c35_missing_week_and_month_periods(self):
        # Month: dedicated Jun/Aug bookings below leave July empty.
        self._make(self.staff_k1, '2026-06-15', 'confirmed')
        self._make(self.staff_k1, '2026-08-10', 'confirmed')
        month = self._data(self.manager, date_from='2026-06-01',
                           date_to='2026-08-31', grouping='month')
        periods = self._period_map(month)
        self.assertGreater(periods['2026-06-01']['total'], 0)
        july = periods['2026-07-01']
        self.assertEqual((july['cancelled'], july['total'],
                          july['rate']), (0, 0, None))
        self.assertGreater(periods['2026-08-01']['total'], 0)
        # Dedicated gap-week fixtures (independent of the Feb set).
        self._make(self.staff_k1, '2026-06-15', 'confirmed')
        self._make(self.staff_k1, '2026-06-29', 'confirmed')
        week = self._data(self.manager, date_from='2026-06-14',
                          date_to='2026-06-30', grouping='week')
        self.assertTrue(week['periods'])
        totals = [p['total'] for p in week['periods']]
        populated = [i for i, t in enumerate(totals) if t]
        self.assertGreaterEqual(len(populated), 2)
        between = totals[min(populated):max(populated) + 1]
        self.assertIn(0, between)

    # --- Drill-down (C19, C36, C37) ---
    def test_c19_drilldown_domain_and_records(self):
        wizard = self._generate(
            self.manager, date_from='2026-01-05', date_to='2026-01-07',
            staff_id=self.staff_k2.id)
        # Batch B: action_generate returns the lines action scoped to
        # this run (no wizard form); headline drill stays reachable
        # with filters preserved on the stored run record.
        action = wizard.action_generate()
        self.assertEqual(action['res_model'],
                         'appointment.cancellation_rate_report.line')
        self.assertEqual(action['domain'], [('wizard_id', '=', wizard.id)])
        self.assertGreater(wizard.cancelled_count, 0)
        domain = wizard.action_open_bookings()['domain']
        leaves = _domain_leaves(domain)
        self.assertIn(('booking_status', '=', 'cancelled'), leaves)
        self.assertIn(('staff_id', '=', self.staff_k2.id), leaves)
        found = self.Booking.with_user(self.manager).search(domain)
        # staff_k2 cancelled on Jan 5 only.
        expected = [b for b in self.jan5
                    if b.staff_id == self.staff_k2
                    and b.booking_status == 'cancelled']
        self.assertEqual(set(found.ids), {b.id for b in expected})
        self.assertEqual(len(found), wizard.cancelled_count)

    def test_c36_chart_period_drilldown(self):
        wizard = self._generate(
            self.manager, date_from='2026-01-05', date_to='2026-01-07',
            grouping='day')
        line = wizard.line_ids.filtered(
            lambda ln: ln.period_start == date(2026, 1, 5))
        self.assertTrue(line)
        domain = line.action_open_bookings()['domain']
        found = self.Booking.with_user(self.manager).search(domain)
        expected = [b for b in self.jan5
                    if b.booking_status == 'cancelled']
        self.assertEqual(set(found.ids), {b.id for b in expected})

    def test_c37_multibusiness_default_drilldown_parity(self):
        data = self._data(self.mgr_both)
        ranges = self._ranges(data)
        self.assertEqual(set(ranges), {self.biz_k.id, self.biz_ny.id})
        self.assertEqual(
            ranges[self.biz_k.id],
            (self.today_k - timedelta(days=29), self.today_k))
        self.assertEqual(
            ranges[self.biz_ny.id],
            (self.today_ny - timedelta(days=29), self.today_ny))
        domain = data['wizard'].action_open_bookings()['domain']
        found = self.Booking.with_user(self.mgr_both).search(domain)
        # In-range edge bookings only: today + today-29 per business.
        expected_ids = {
            self.k_edge[0].id, self.k_edge[1].id,
            self.ny_edge[0].id, self.ny_edge[1].id,
        }
        self.assertEqual(
            set(found.ids), expected_ids,
            'found=%s ranges=%s kpis=%s domain=%s' % (
                sorted(found.ids), ranges, data['kpis'], domain))
        self.assertEqual(len(found), data['kpis']['cancelled'])
        # No global min/max pair: each business branch pins its own
        # returned range (flatten the prefix domain and inspect leaves).
        leaves = []

        def _flatten(node):
            if isinstance(node, (list, tuple)):
                if len(node) == 3 and isinstance(node[0], str) \
                        and not isinstance(node[1], (list, tuple)):
                    leaves.append(tuple(node))
                else:
                    for part in node:
                        _flatten(part)

        _flatten(domain)
        for branch_bid, (b_start, b_end) in ranges.items():
            self.assertIn(('business_id', '=', branch_bid), leaves)
            self.assertIn(('appointment_date', '>=', b_start), leaves)
            self.assertIn(('appointment_date', '<=', b_end), leaves)

    def test_c38_headline_drilldown_reachable_after_generation(self):
        # Four in-range cancelled (default window, both businesses as
        # mgr_both — cf. C37): provider run stays addressable via
        # wizard_id on the report screen (Batch B controller), with
        # the headline drill reachable (cancelled_count > 0).
        wizard = self._generate(self.mgr_both)
        self.assertEqual(wizard.cancelled_count, 4)
        self.assertEqual(wizard.total_count, 5)
        lines_action = wizard.action_generate()
        self.assertEqual(
            lines_action['domain'], [('wizard_id', '=', wizard.id)])
        self.assertEqual(
            lines_action['res_model'],
            'appointment.cancellation_rate_report.line')
        found = self.Booking.with_user(self.mgr_both).search(
            wizard.action_open_bookings()['domain'])
        # Exact expectation: cancelled within each business's own
        # default range (today and today-29; today-30 excluded).
        self.assertEqual(
            set(found.ids),
            {self.k_edge[0].id, self.k_edge[1].id,
             self.ny_edge[0].id, self.ny_edge[1].id})
        self.assertFalse(self.k_edge[2].id in found.ids)  # today-30 K
        self.assertFalse(self.ny_edge[2].id in found.ids)  # today-30 NY
        # Empty-cancellation generation: button condition hides it
        # (cancelled_count == 0) with no broken state.
        empty = self._generate(
            self.manager, date_from='2026-01-07', date_to='2026-01-07')
        self.assertEqual(empty.cancelled_count, 0)
        self.assertGreater(empty.total_count, 0)
        empty_action = empty.action_generate()
        self.assertEqual(
            empty_action['domain'], [('wizard_id', '=', empty.id)])
        # No wizard form view remains (Batch B removed it).
        with self.assertRaises(ValueError):
            self.env.ref(
                'knk_appointment_booking.'
                'appointment_cancellation_rate_wizard_form')
        # Staff/portal still denied at wizard creation (C17/C21 path).
        with self.assertRaises(AccessError):
            self._generate(self.staff_user)
        with self.assertRaises(AccessError):
            self._generate(self.portal)

    def test_c39_pivot_measures_counts_only_kpi_from_sums(self):
        # Dedicated September fixtures: week A rate 100% (1/1),
        # week B rate 25% (2/8) -> cancelled 3, total 9, KPI 33.33%.
        self._make(self.staff_k1, '2026-09-07', 'cancelled')
        for _i in range(2):
            self._make(self.staff_k1, '2026-09-14', 'cancelled')
        for _i in range(6):
            self._make(self.staff_k1, '2026-09-14', 'confirmed')
        wizard = self._generate(
            self.manager, date_from='2026-09-06', date_to='2026-09-27',
            grouping='week')
        self.assertEqual(wizard.cancelled_count, 3)
        self.assertEqual(wizard.total_count, 9)
        self.assertEqual(wizard.rate, 33.33)
        self.assertEqual(wizard.rate_display, '33.33%')
        # List/Graph per-period rates unchanged (grain = week).
        rates = sorted(
            (ln.cancelled, ln.total, ln.rate) for ln in wizard.line_ids
            if ln.total or ln.cancelled)
        self.assertEqual(rates, [(1, 1, 100.0), (2, 8, 25.0)])
        self.assertTrue(any(
            ln.total == 0 and ln.rate == 0.0 for ln in wizard.line_ids))
        # Pivot views expose no rate measure (all groupings).
        from lxml import etree
        for grouping in ('day', 'week', 'month'):
            view = self.env.ref(
                'knk_appointment_booking.'
                'appointment_cancellation_rate_pivot_%s' % grouping)
            arch = etree.fromstring(
                view.get_combined_arch().encode('utf-8'))
            measures = [f.get('name') for f in arch.iter('field')
                        if f.get('type') == 'measure']
            self.assertNotIn('rate', measures)
            self.assertIn('cancelled', measures)
            self.assertIn('total', measures)
        # Graph views keep per-period rate measures.
        for grouping in ('day', 'week', 'month'):
            view = self.env.ref(
                'knk_appointment_booking.'
                'appointment_cancellation_rate_graph_%s' % grouping)
            arch = etree.fromstring(
                view.get_combined_arch().encode('utf-8'))
            names = [f.get('name') for f in arch.iter('field')]
            self.assertIn('rate', names)
        # Batch B: custom report list controller scoped to report
        # lines views only (js_class on the list arch root).
        list_view = self.env.ref(
            'knk_appointment_booking.'
            'appointment_cancellation_rate_line_list')
        list_arch = etree.fromstring(
            list_view.get_combined_arch().encode('utf-8'))
        self.assertEqual(list_arch.get('js_class'), 'knk_report_list')
        util_list = self.env.ref(
            'knk_appointment_booking.'
            'appointment_staff_utilization_line_list')
        util_arch = etree.fromstring(
            util_list.get_combined_arch().encode('utf-8'))
        self.assertEqual(util_arch.get('js_class'), 'knk_report_list')

    def test_c40_list_controller_view_switch_run_detection(self):
        # Batch B fix: on Graph/Pivot -> List return, the run id must
        # be recovered from restored model-state domain first (before
        # falling back to props.domain), so no duplicate provider run
        # is created and strip filters are preserved.
        import odoo.modules.module as module
        path = module.get_module_path(
            'knk_appointment_booking') \
            + '/static/src/reports/report_list_controller.js'
        with open(path, encoding='utf-8') as fh:
            source = fh.read()
        state_idx = source.index('modelState?.config?.domain')
        fallback_idx = source.index(
            'this._wizardIdFromDomain(this.props.domain)')
        self.assertLess(state_idx, fallback_idx)
        self.assertIn('Number.isFinite(runId)', source)

    # --- Batch A provider contract ---
    def test_provider_contract_and_run_isolation(self):
        data = self.Report.with_user(self.manager) \
            .get_cancellation_rate_data({
                'date_from': '2026-01-05', 'date_to': '2026-01-07',
                'grouping': 'day'})
        self.assertEqual(data['report'], 'cancellation_rate')
        self.assertTrue(data['wizard_id'])
        self.assertEqual(data['kpis']['cancelled'], 2)
        self.assertEqual(data['kpis']['total'], 10)
        self.assertEqual(data['kpis']['rate'], 20.0)
        self.assertEqual(len(data['periods']), 3)
        self.assertEqual(
            data['line_domain'],
            [('wizard_id', '=', data['wizard_id'])])
        # JSON-serializable (no recordsets leak).
        import json
        json.dumps(data)
        # Repeated provider calls create isolated runs.
        second = self.Report.with_user(self.manager) \
            .get_cancellation_rate_data({
                'date_from': '2026-01-05', 'date_to': '2026-01-05'})
        self.assertNotEqual(data['wizard_id'], second['wizard_id'])
        first_lines = self.env[
            'appointment.cancellation_rate_report.line'].search(
                data['line_domain'])
        self.assertTrue(first_lines)
        self.assertTrue(all(
            ln.wizard_id.id == data['wizard_id'] for ln in first_lines))

    def test_provider_validation_and_security(self):
        with self.assertRaises(ValidationError):
            self.Report.with_user(self.manager) \
                .get_cancellation_rate_data({'grouping': 'year'})
        with self.assertRaises(ValidationError):
            self._data(self.manager, date_from='2026-01-09',
                       date_to='2026-01-05')
        with self.assertRaises(AccessError):
            self.Report.with_user(self.staff_user) \
                .get_cancellation_rate_data({})
        with self.assertRaises(AccessError):
            self.Report.with_user(self.portal) \
                .get_cancellation_rate_data({})
        with self.assertRaises(AccessError):
            self.Report.with_user(self.manager) \
                .get_cancellation_rate_data(
                    {'business_id': self.biz_ny.id})

    def test_c41_lines_action_domain_sync_and_default_list(self):
        # Batch B.1: the lines action carries wizard_id domain (so
        # native view switching Graph/Pivot/List preserves the run)
        # and defaults to List view.
        wizard = self._generate(self.manager)
        action = wizard.action_open_lines()
        self.assertEqual(
            action['res_model'],
            'appointment.cancellation_rate_report.line')
        self.assertEqual(
            action['domain'], [('wizard_id', '=', wizard.id)])
        self.assertEqual(action['view_mode'], 'list,graph,pivot')
        list_view = self.env.ref(
            'knk_appointment_booking.'
            'appointment_cancellation_rate_line_list')
        self.assertEqual(action['view_id'], list_view.id)
        # Menu server action creates a fresh default run and returns
        # that run's lines action (single provider-originated run).
        menu_action = self.env.ref(
            'knk_appointment_booking.'
            'appointment_cancellation_rate_default_action')
        result = menu_action.sudo().run()
        self.assertEqual(result['res_model'], action['res_model'])
        self.assertEqual(result['view_mode'], 'list,graph,pivot')
        self.assertTrue(result['domain'][0][2])

    def test_c42_controller_action_sync_and_labels(self):
        # Static contract: controller refreshes via server-returned
        # lines action (not model-only load) on manual Apply, and
        # headline labels are report-specific (no hardcoding).
        import odoo.modules.module as module
        base = module.get_module_path('knk_appointment_booking')
        with open(base + '/static/src/reports/'
                  'report_list_controller.js',
                  encoding='utf-8') as fh:
            js = fh.read()
        self.assertIn('"action_open_lines"', js)
        self.assertIn('doAction(linesAction)', js)
        self.assertIn('headlineLabel: "Cancelled Bookings"', js)
        self.assertIn('headlineLabel: "Booked Appointments"', js)
        self.assertNotIn('>Cancelled Bookings</button>', js)
        with open(base + '/static/src/reports/'
                  'report_list_controller.xml',
                  encoding='utf-8') as fh:
            xml = fh.read()
        self.assertIn('reportConfig.headlineLabel', xml)
        self.assertNotIn('>Cancelled Bookings<', xml)

    def test_missing_run_fail_closed(self):
        ghost = self.env['appointment.cancellation_rate_report'] \
            .browse(999999)
        with self.assertRaises(ValidationError):
            ghost.action_open_bookings()
        with self.assertRaises(ValidationError):
            ghost.action_open_lines()
        ghost_line = self.env[
            'appointment.cancellation_rate_report.line'].browse(999999)
        with self.assertRaises(ValidationError):
            ghost_line.action_open_bookings()
