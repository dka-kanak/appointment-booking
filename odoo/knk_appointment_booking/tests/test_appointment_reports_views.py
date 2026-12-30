# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Batch 2.3A appointment reports tests (PRD §15).

Covers the native pivot view and Reports action on the existing
booking model: status/staff/service counts, Booking Value grouping
by business-local date and currency (never mixed, never labelled
collected revenue), recorded paid booking value, payment filters,
and the existing record-rule scoping (manager = assigned
businesses, staff reader = own appointments, admin = all).
Fixtures follow test_dashboard_views conventions.

Currency note: the pivot is counts-only by design (its monetary
measures were removed because native pivot grand totals can combine
currencies). The read_group currency tests below verify grouped ORM
aggregation behaviour only; they do not prove pivot grand-total
safety. Dashboard currency-separated aggregation is unchanged.
"""

from datetime import date, datetime, timedelta

from lxml import etree

from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, new_test_user

# Dashboard/PRD §9.2 semantics: these statuses carry no booking value.
_VALUE_EXCLUDED_STATUSES = ('cancelled', 'rejected', 'no_show', 'draft')


class TestAppointmentReportsViews(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Booking = cls.env['appointment.booking']
        cls.Partner = cls.env['res.partner']
        cls.manager = new_test_user(
            cls.env, login='rep_manager',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.manager2 = new_test_user(
            cls.env, login='rep_manager2',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.staff1_user = new_test_user(
            cls.env, login='rep_staff1',
            groups='knk_appointment_booking.group_appointment_user')
        cls.staff2_user = new_test_user(
            cls.env, login='rep_staff2',
            groups='knk_appointment_booking.group_appointment_user')
        cls.portal = new_test_user(
            cls.env, login='rep_portal', groups='base.group_portal')
        cls.admin = cls.env.ref('base.user_admin')
        cls.currency_a = cls.env.company.currency_id
        cls.currency_b = cls.env['res.currency'] \
            .with_context(active_test=False).search([
                ('name', '!=', cls.currency_a.name)], limit=1)
        if cls.currency_b and not cls.currency_b.active:
            cls.currency_b.write({'active': True})
        cls.business1 = cls.env['appointment.business'].create({
            'name': 'Report Business One',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'user_user_ids': [(6, 0, [cls.staff1_user.id,
                                      cls.staff2_user.id])],
            'timezone': 'Asia/Kolkata',
        })
        cls.business2 = cls.env['appointment.business'].create({
            'name': 'Report Business Two',
            'manager_user_ids': [(6, 0, [cls.manager2.id])],
            'timezone': 'Asia/Kolkata',
        })
        cls.business3 = None
        if cls.currency_b:
            cls.business3 = cls.env['appointment.business'].create({
                'name': 'Report Business Three',
                'manager_user_ids': [(6, 0, [cls.manager.id])],
                'timezone': 'Asia/Kolkata',
                'currency_id': cls.currency_b.id,
            })
        cls.service1 = cls.env['appointment.service'].create({
            'name': 'Report Service One',
            'business_id': cls.business1.id, 'duration': 30,
            'price': 100.0, 'booking_enabled': True,
            'currency_id': cls.business1.currency_id.id,
        })
        cls.service2 = cls.env['appointment.service'].create({
            'name': 'Report Service Two',
            'business_id': cls.business2.id, 'duration': 30,
            'price': 100.0, 'booking_enabled': True,
            'currency_id': cls.business2.currency_id.id,
        })
        cls.service3 = None
        if cls.currency_b:
            cls.service3 = cls.env['appointment.service'].create({
                'name': 'Report Service Three',
                'business_id': cls.business3.id, 'duration': 30,
                'price': 70.0, 'booking_enabled': True,
                'currency_id': cls.currency_b.id,
            })
        cls.staff1 = cls.env['appointment.staff'].create({
            'name': 'Report Staff One',
            'business_id': cls.business1.id,
            'user_id': cls.staff1_user.id,
        })
        cls.staff2 = cls.env['appointment.staff'].create({
            'name': 'Report Staff Two',
            'business_id': cls.business1.id,
            'user_id': cls.staff2_user.id,
        })
        cls.staff_biz2 = cls.env['appointment.staff'].create({
            'name': 'Report Staff Biz2',
            'business_id': cls.business2.id,
        })
        cls.staff_biz3 = None
        if cls.currency_b:
            cls.staff_biz3 = cls.env['appointment.staff'].create({
                'name': 'Report Staff Biz3',
                'business_id': cls.business3.id,
            })
        cls.service1.write({'staff_ids': [(6, 0, [cls.staff1.id,
                                                  cls.staff2.id])]})
        cls.service2.write({'staff_ids': [(6, 0, [cls.staff_biz2.id])]})
        if cls.service3:
            cls.service3.write({'staff_ids': [(6, 0, [cls.staff_biz3.id])]})
        cls.cust_a = cls.Partner.create({'name': 'Rep Customer A'})
        cls.cust_b = cls.Partner.create({'name': 'Rep Customer B'})
        # Business One (currency A) — statuses/payment scenarios.
        cls.b1 = cls._make(cls.cust_a, cls.staff1, cls.service1,
                           cls.business1, '2026-12-28', 9,
                           'confirmed', 'paid', 'pay_at_business', 100.0)
        cls.b2 = cls._make(cls.cust_b, cls.staff1, cls.service1,
                           cls.business1, '2026-12-28', 10,
                           'completed', 'unpaid', 'pay_at_business', 50.0)
        cls.b3 = cls._make(cls.cust_a, cls.staff2, cls.service1,
                           cls.business1, '2026-12-29', 9,
                           'cancelled', 'unpaid', 'pay_at_business', 30.0)
        cls.b4 = cls._make(cls.cust_b, cls.staff2, cls.service1,
                           cls.business1, '2026-12-29', 10,
                           'no_show', 'unpaid', 'pay_at_business', 20.0)
        cls.b5 = cls._make(cls.cust_a, cls.staff1, cls.service1,
                           cls.business1, '2026-12-30', 9,
                           'pending_confirmation', 'unpaid',
                           'pay_at_business', 40.0)
        cls.b6 = cls._make(cls.cust_b, cls.staff2, cls.service1,
                           cls.business1, '2026-12-30', 10,
                           'pending_payment', 'unpaid', 'online', 60.0)
        # Business Two (currency A, other manager).
        cls.b7 = cls._make(cls.cust_a, cls.staff_biz2, cls.service2,
                           cls.business2, '2026-12-28', 11,
                           'confirmed', 'unpaid', 'pay_at_business', 999.0)
        # Business Three (currency B, same manager) if available.
        cls.b8 = None
        if cls.currency_b:
            cls.b8 = cls._make(
                cls.cust_a, cls.staff_biz3, cls.service3, cls.business3,
                '2026-12-30', 11, 'confirmed', 'unpaid',
                'pay_at_business', 70.0, currency=cls.currency_b)
        # Midnight boundary: 19:00 UTC = 00:30 IST next day; the
        # business-local appointment_date must derive to Dec 31.
        cls.b9 = cls._make(
            cls.cust_b, cls.staff1, cls.service1, cls.business1,
            '2026-12-30', 19, 'confirmed', 'unpaid',
            'pay_at_business', 10.0, derive_date=True)

    @classmethod
    def _make(cls, customer, staff, service, business, day, hour,
              status, pay_status, pay_option, price,
              currency=None, derive_date=False):
        start = f'{day} {hour:02d}:00:00'
        end_dt = (datetime.fromisoformat(start) + timedelta(minutes=30))
        vals = {
            'business_id': business.id,
            'service_id': service.id,
            'staff_id': staff.id,
            'customer_id': customer.id,
            'start_datetime': start,
            'end_datetime': end_dt.strftime('%Y-%m-%d %H:%M:%S'),
            'service_price': price,
            'currency_id': (currency or cls.currency_a).id,
        }
        if not derive_date:
            vals['appointment_date'] = date.fromisoformat(day)
        booking = cls.Booking.create(vals)
        # Fixtures bypass protected lifecycle/payment fields via SQL,
        # mirroring test_dashboard_views conventions.
        cls.env.cr.execute("""
            UPDATE appointment_booking
               SET booking_status = %s,
                   payment_option = %s,
                   payment_status = %s
             WHERE id = %s
        """, [status, pay_option, pay_status, booking.id])
        booking.invalidate_recordset()
        return booking

    def _read_group_dicts(self, domain, fields, aggregates, user=None):
        """read_group normalized to dicts (Odoo 20 returns list[tuple])."""
        env = self.Booking.with_user(user) if user else self.Booking
        rows = env.read_group(domain, fields, aggregates)
        # Strip date/datetime granularity suffixes (e.g.
        # 'appointment_date:day' -> 'appointment_date') from groupby
        # keys; aggregate keys keep their full 'field:func' form.
        keys = [f.split(':')[0] for f in fields] + [
            '__count' if agg == 'id:count' else agg for agg in aggregates]
        dicts = []
        for row in rows:
            if isinstance(row, dict):
                dicts.append(row)
            else:
                dicts.append(dict(zip(keys, row)))
        return dicts

    def _group_values(self, groups, field):
        """Map group key -> normalized group dict."""
        result = {}
        for group in groups:
            raw = group.get(field)
            key = raw[0] if isinstance(raw, (list, tuple)) else raw
            result[key] = group
        return result

    def _read_group_map(self, domain, fields, aggregates, user=None):
        groups = self._read_group_dicts(domain, fields, aggregates,
                                         user=user)
        return self._group_values(groups, fields[0])

    def _count_of(self, group):
        if isinstance(group, dict):
            return group.get('__count', group.get('id:count', 0))
        return group[-1]

    # ------------------------------------------------------------------
    # Functionality
    # ------------------------------------------------------------------

    def test_reports_action_and_pivot_load(self):
        action = self.env.ref(
            'knk_appointment_booking.appointment_reports_action')
        self.assertEqual(action.res_model, 'appointment.booking')
        modes = (action.view_mode or '').split(',')
        for mode in ('pivot', 'graph', 'list'):
            self.assertIn(mode, modes)
        pivot_view = self.env.ref(
            'knk_appointment_booking.appointment_booking_pivot')
        arch = etree.fromstring(pivot_view.arch_db or pivot_view.arch)
        field_names = {f.get('name') for f in arch.iter('field')}
        for name in ('appointment_date', 'currency_id', 'business_id',
                     'service_id', 'staff_id', 'booking_status',
                     'payment_status', 'payment_option'):
            self.assertIn(name, field_names)
        measures = {f.get('name') for f in arch.iter('field')
                    if f.get('type') == 'measure'}
        # Counts-only pivot: the id count measure stays available,
        # monetary measures must stay absent (see class docstring).
        self.assertIn('id', measures)
        self.assertNotIn('total_amount', measures)
        self.assertNotIn('service_price', measures)
        # Existing Batch 2.1 graph view is reused by the action.
        graph_view = self.env.ref(
            'knk_appointment_booking.appointment_booking_graph')
        self.assertEqual(graph_view.model, 'appointment.booking')

    def test_reports_menu_groups_manager_and_admin_only(self):
        menu = self.env.ref(
            'knk_appointment_booking.menu_appointment_reports')
        manager_group = self.env.ref(
            'knk_appointment_booking.group_appointment_manager')
        system_group = self.env.ref('base.group_system')
        self.assertEqual(set(menu.group_ids.ids),
                         {manager_group.id, system_group.id})
        self.assertFalse(menu.group_ids & self.staff1_user.group_ids)
        action = self.env.ref(
            'knk_appointment_booking.appointment_reports_action')
        self.assertEqual(menu.action, action)

    def test_status_counts_admin(self):
        groups = self._read_group_map(
            [], ['booking_status'], ['id:count'])
        counts = {key: self._count_of(g) for key, g in groups.items()}
        self.assertEqual(counts.get('completed'), 1)
        self.assertEqual(counts.get('cancelled'), 1)
        self.assertEqual(counts.get('no_show'), 1)
        self.assertEqual(counts.get('pending_confirmation'), 1)
        self.assertEqual(counts.get('pending_payment'), 1)
        expected_confirmed = 4 if self.b8 else 3
        self.assertEqual(counts.get('confirmed'), expected_confirmed)

    def test_staff_totals_and_completed_per_staff(self):
        totals = self._read_group_map(
            [], ['staff_id'], ['id:count'])
        total_counts = {k: self._count_of(g) for k, g in totals.items()}
        self.assertEqual(total_counts.get(self.staff1.id), 4)
        self.assertEqual(total_counts.get(self.staff2.id), 3)
        completed = self._read_group_map(
            [('booking_status', '=', 'completed')], ['staff_id'],
            ['id:count'])
        completed_counts = {k: self._count_of(g)
                             for k, g in completed.items()}
        self.assertEqual(completed_counts, {self.staff1.id: 1})

    def test_service_most_least_and_cancellation_counts(self):
        totals = self._read_group_map(
            [], ['service_id'], ['id:count'])
        counts = {k: self._count_of(g) for k, g in totals.items()}
        self.assertEqual(counts.get(self.service1.id), 7)
        self.assertEqual(counts.get(self.service2.id), 1)
        if self.service3:
            self.assertEqual(counts.get(self.service3.id), 1)
        cancelled = self._read_group_map(
            [('booking_status', '=', 'cancelled')], ['service_id'],
            ['id:count'])
        cancelled_counts = {k: self._count_of(g)
                            for k, g in cancelled.items()}
        # Counts only in 2.3A — never presented as a percentage.
        self.assertEqual(cancelled_counts, {self.service1.id: 1})

    def test_booking_value_by_date_and_currency(self):
        domain = [('booking_status', 'not in', _VALUE_EXCLUDED_STATUSES)]
        groups = self._read_group_dicts(
            domain, ['appointment_date:day', 'currency_id'],
            ['total_amount:sum'])
        values = {}
        for group in groups:
            day = group['appointment_date']
            curr = group['currency_id']
            curr_id = curr[0] if isinstance(curr, (list, tuple)) else curr
            values[(day, curr_id)] = group['total_amount:sum']
        # Dec 28 (currency A): 100 + 50 + 999 (all businesses, admin).
        self.assertEqual(values.get((date(2026, 12, 28),
                                     self.currency_a.id)), 1149.0)
        # Dec 30: currencies stay in separate rows, never combined.
        self.assertEqual(values.get((date(2026, 12, 30),
                                     self.currency_a.id)), 100.0)
        if self.currency_b:
            self.assertEqual(values.get((date(2026, 12, 30),
                                         self.currency_b.id)), 70.0)

    def test_currency_totals_never_combined(self):
        if not self.currency_b:
            self.skipTest('no second currency available')
        domain = [('booking_status', 'not in', _VALUE_EXCLUDED_STATUSES)]
        groups = self._read_group_dicts(
            domain, ['currency_id'], ['total_amount:sum'])
        by_currency = {}
        for group in groups:
            curr = group['currency_id']
            curr_id = curr[0] if isinstance(curr, (list, tuple)) else curr
            by_currency[curr_id] = group['total_amount:sum']
        self.assertEqual(by_currency.get(self.currency_a.id), 1259.0)
        self.assertEqual(by_currency.get(self.currency_b.id), 70.0)
        self.assertEqual(len(by_currency), 2)

    def test_recorded_paid_booking_value_and_payment_counts(self):
        paid = self._read_group_dicts(
            [('payment_status', '=', 'paid'),
             ('booking_status', 'not in', _VALUE_EXCLUDED_STATUSES)],
            ['currency_id'], ['total_amount:sum'])
        paid_total = sum(g['total_amount:sum'] for g in paid)
        # Recorded Paid Booking Value only (b1) — not collected revenue.
        self.assertEqual(paid_total, 100.0)
        counts = self._read_group_map(
            [], ['payment_status'], ['id:count'])
        payment_counts = {k: self._count_of(g) for k, g in counts.items()}
        self.assertEqual(payment_counts.get('paid'), 1)
        expected_unpaid = 8 if self.b8 else 7
        self.assertEqual(payment_counts.get('unpaid'), expected_unpaid)

    def test_payment_and_pending_filters(self):
        paid_ids = self.Booking.search(
            [('payment_status', '=', 'paid')]).ids
        self.assertEqual(paid_ids, [self.b1.id])
        pending_ids = self.Booking.search(
            [('booking_status', '=', 'pending_payment')]).ids
        self.assertEqual(pending_ids, [self.b6.id])

    # ------------------------------------------------------------------
    # Security
    # ------------------------------------------------------------------

    def test_manager_scope_reports(self):
        visible = self.Booking.with_user(self.manager).search([])
        expected = {self.b1.id, self.b2.id, self.b3.id, self.b4.id,
                    self.b5.id, self.b6.id, self.b9.id}
        if self.b8:
            expected.add(self.b8.id)
        self.assertEqual(set(visible.ids), expected)
        domain = [('booking_status', 'not in', _VALUE_EXCLUDED_STATUSES),
                  ('appointment_date', '=', date(2026, 12, 28)),
                  ('currency_id', '=', self.currency_a.id)]
        groups = self._read_group_dicts(
            domain, ['currency_id'], ['total_amount:sum'],
            user=self.manager)
        total = sum(g['total_amount:sum'] for g in groups)
        # Manager sees only own businesses: 100 + 50, not the 999.
        self.assertEqual(total, 150.0)
        other_biz = self.Booking.with_user(self.manager).search(
            [('business_id', '=', self.business2.id)])
        self.assertFalse(other_biz)

    def test_staff_scope_reports(self):
        visible = self.Booking.with_user(self.staff1_user).search([])
        self.assertEqual(set(visible.ids),
                         {self.b1.id, self.b2.id, self.b5.id,
                          self.b9.id})
        groups = self._read_group_dicts(
            [], ['staff_id'], ['id:count'], user=self.staff1_user)
        staff_keys = []
        for group in groups:
            raw = group[0] if not isinstance(group, dict) \
                else group.get('staff_id')
            staff_keys.append(raw[0] if isinstance(raw, (list, tuple))
                              else raw)
        self.assertEqual(staff_keys, [self.staff1.id])
        other_staff = self.Booking.with_user(self.staff1_user).search(
            [('staff_id', '=', self.staff2.id)])
        self.assertFalse(other_staff)
        other_biz = self.Booking.with_user(self.staff1_user).search(
            [('business_id', '=', self.business2.id)])
        self.assertFalse(other_biz)

    def test_staff_cannot_read_other_booking(self):
        with self.assertRaises(AccessError):
            self.Booking.with_user(self.staff1_user) \
                .browse(self.b3.id).read(['booking_status'])

    def test_admin_all_and_portal_denied(self):
        visible = self.Booking.with_user(self.admin).search([])
        self.assertEqual(len(visible), 9 if self.b8 else 8)
        with self.assertRaises(AccessError):
            self.Booking.with_user(self.portal).search([])

    def test_empty_scope_manager(self):
        manager3 = new_test_user(
            self.env, login='rep_manager_empty',
            groups='knk_appointment_booking.group_appointment_manager')
        business = self.env['appointment.business'].create({
            'name': 'Report Empty Business',
            'manager_user_ids': [(6, 0, [manager3.id])],
            'timezone': 'Asia/Kolkata',
        })
        self.assertFalse(
            self.Booking.with_user(manager3).search(
                [('business_id', '=', business.id)]))
        groups = self._read_group_dicts(
            [], ['booking_status'], ['id:count'], user=manager3)
        counts = [g.get('__count', 0) if isinstance(g, dict)
                  else 0 for g in groups]
        self.assertEqual(sum(counts), 0)

    # ------------------------------------------------------------------
    # Timezone / dates
    # ------------------------------------------------------------------

    def test_midnight_booking_counts_in_next_day_bucket(self):
        self.assertEqual(self.b9.appointment_date, date(2026, 12, 31))
        groups = self._read_group_dicts(
            [('appointment_date', '=', date(2026, 12, 31))],
            ['currency_id'], ['total_amount:sum'])
        total = sum(g['total_amount:sum'] for g in groups)
        self.assertEqual(total, 10.0)

    def test_appointment_date_range_filter(self):
        in_range = self.Booking.search([
            ('appointment_date', '>=', date(2026, 12, 29)),
            ('appointment_date', '<', date(2026, 12, 30)),
        ])
        self.assertEqual(set(in_range.ids), {self.b3.id, self.b4.id})
