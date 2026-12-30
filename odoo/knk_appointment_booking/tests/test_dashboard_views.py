# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Batch 2.1 dashboard and staff record-security tests (PRD §4.1, §13).

Covers the native dashboard action/views, exact KPI semantics
(today-scoped by business timezone, booking value vs recorded paid
value, currency separation, exact distinct customers) and the
staff-level booking record rule: staff readers see only their own
appointments within assigned businesses, managers keep full
assigned-business access, administrators unchanged.
"""

from datetime import date, datetime, timedelta, timezone

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user


class TestDashboardViews(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Booking = cls.env['appointment.booking']
        cls.Partner = cls.env['res.partner']
        cls.Dashboard = cls.env['appointment.dashboard']
        cls.manager = new_test_user(
            cls.env, login='dash_manager',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.manager2 = new_test_user(
            cls.env, login='dash_manager2',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.staff1_user = new_test_user(
            cls.env, login='dash_staff1',
            groups='knk_appointment_booking.group_appointment_user')
        cls.staff2_user = new_test_user(
            cls.env, login='dash_staff2',
            groups='knk_appointment_booking.group_appointment_user')
        cls.portal = new_test_user(
            cls.env, login='dash_portal', groups='base.group_portal')
        cls.admin = cls.env.ref('base.user_admin')
        cls.currency_a = cls.env.company.currency_id
        cls.currency_b = cls.env['res.currency'] \
            .with_context(active_test=False).search([
                ('name', '!=', cls.currency_a.name)], limit=1)
        if cls.currency_b and not cls.currency_b.active:
            cls.currency_b.write({'active': True})
        cls.business1 = cls.env['appointment.business'].create({
            'name': 'Dashboard Business One',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'user_user_ids': [(6, 0, [cls.staff1_user.id,
                                      cls.staff2_user.id])],
            'timezone': 'UTC',
        })
        cls.business2 = cls.env['appointment.business'].create({
            'name': 'Dashboard Business Two',
            'manager_user_ids': [(6, 0, [cls.manager2.id])],
            'timezone': 'UTC',
        })
        cls.service1 = cls.env['appointment.service'].create({
            'name': 'Dashboard Service One',
            'business_id': cls.business1.id, 'duration': 30,
            'price': 100.0, 'booking_enabled': True,
            'currency_id': cls.currency_a.id,
        })
        cls.service2 = cls.env['appointment.service'].create({
            'name': 'Dashboard Service Two',
            'business_id': cls.business2.id, 'duration': 30,
            'price': 100.0, 'booking_enabled': True,
            'currency_id': cls.currency_a.id,
        })
        cls.staff1 = cls.env['appointment.staff'].create({
            'name': 'Dashboard Staff One',
            'business_id': cls.business1.id,
            'user_id': cls.staff1_user.id,
        })
        cls.staff2 = cls.env['appointment.staff'].create({
            'name': 'Dashboard Staff Two',
            'business_id': cls.business1.id,
            'user_id': cls.staff2_user.id,
        })
        cls.staff_unlinked = cls.env['appointment.staff'].create({
            'name': 'Dashboard Staff Unlinked',
            'business_id': cls.business1.id,
        })
        cls.staff_biz2 = cls.env['appointment.staff'].create({
            'name': 'Dashboard Staff Biz2',
            'business_id': cls.business2.id,
        })
        # Second business in a different currency, same manager: the
        # currency-separation scenario (booking currency must match
        # the business currency by model constraint).
        cls.business3 = None
        cls.service3 = None
        cls.staff_biz3 = None
        if cls.currency_b:
            cls.business3 = cls.env['appointment.business'].create({
                'name': 'Dashboard Business Three',
                'manager_user_ids': [(6, 0, [cls.manager.id])],
                'timezone': 'UTC',
                'currency_id': cls.currency_b.id,
            })
            cls.service3 = cls.env['appointment.service'].create({
                'name': 'Dashboard Service Three',
                'business_id': cls.business3.id, 'duration': 30,
                'price': 30.0, 'booking_enabled': True,
                'currency_id': cls.currency_b.id,
            })
            cls.staff_biz3 = cls.env['appointment.staff'].create({
                'name': 'Dashboard Staff Biz3',
                'business_id': cls.business3.id,
            })
            cls.service3.write(
                {'staff_ids': [(6, 0, [cls.staff_biz3.id])]})
        cls.service1.write({'staff_ids': [(6, 0, [
            cls.staff1.id, cls.staff2.id, cls.staff_unlinked.id])]})
        cls.service2.write({'staff_ids': [(6, 0, [cls.staff_biz2.id])]})
        cls.cust_a = cls.Partner.create({'name': 'Dash Customer A'})
        cls.cust_b = cls.Partner.create({'name': 'Dash Customer B'})
        cls.cust_c = cls.Partner.create({'name': 'Dash Customer C'})
        cls.cust_d = cls.Partner.create({'name': 'Dash Customer D'})
        cls._slot_counter = 0
        # Fixture businesses are UTC: anchor "today" to the business
        # timezone, not the server-local date (which flips at IST
        # midnight while UTC businesses are still on yesterday).
        today = datetime.now(timezone.utc).date()
        cls.bk_confirmed = cls._make_booking(
            cls.cust_a, cls.staff1, cls.service1, cls.business1,
            today, 'confirmed', 'unpaid', 100.0)
        cls.bk_pending = cls._make_booking(
            cls.cust_b, cls.staff2, cls.service1, cls.business1,
            today, 'pending_confirmation', 'unpaid', 50.0)
        cls.bk_completed_paid = cls._make_booking(
            cls.cust_a, cls.staff1, cls.service1, cls.business1,
            today, 'completed', 'paid', 40.0)
        cls.bk_completed_unpaid = cls._make_booking(
            cls.cust_c, cls.staff_unlinked, cls.service1, cls.business1,
            today, 'completed', 'unpaid', 10.0)
        cls.bk_cancelled = cls._make_booking(
            cls.cust_b, cls.staff1, cls.service1, cls.business1,
            today, 'cancelled', 'unpaid', 5.0)
        cls.bk_tomorrow = cls._make_booking(
            cls.cust_c, cls.staff2, cls.service1, cls.business1,
            today + timedelta(days=1), 'confirmed', 'unpaid', 70.0)
        cls.bk_biz2 = cls._make_booking(
            cls.cust_d, cls.staff_biz2, cls.service2, cls.business2,
            today, 'confirmed', 'unpaid', 999.0)

    @classmethod
    def _make_booking(cls, customer, staff, service, business,
                      on_date, status, pay_status, price,
                      currency=None):
        cls._slot_counter += 1
        hour = 6 + (cls._slot_counter % 15)
        start = f'{on_date} {hour:02d}:00:00'
        end_dt = datetime.combine(on_date, datetime.min.time()) \
            + timedelta(hours=hour, minutes=30)
        booking = cls.Booking.create({
            'business_id': business.id,
            'service_id': service.id,
            'staff_id': staff.id,
            'customer_id': customer.id,
            'appointment_date': on_date,
            'start_datetime': start,
            'end_datetime': fields.Datetime.to_string(end_dt),
            'service_price': price,
            'currency_id': (currency or cls.currency_a).id,
        })
        # Fixtures bypass protected lifecycle/payment fields via SQL,
        # mirroring test_mark_as_paid conventions.
        cls.env.cr.execute("""
            UPDATE appointment_booking
               SET booking_status = %s,
                   payment_option = 'pay_at_business',
                   payment_status = %s
             WHERE id = %s
        """, [status, pay_status, booking.id])
        booking.invalidate_recordset()
        return booking

    def _dashboard(self, user):
        return self.Dashboard.with_user(user).create({})

    # ------------------------------------------------------------------
    # Dashboard KPIs (manager scope: assigned businesses only)
    # ------------------------------------------------------------------

    def test_kpis_today_counts_values_and_distinct_customers(self):
        dash = self._dashboard(self.manager)
        self.assertEqual(dash.today_total, 5)
        self.assertEqual(dash.today_confirmed, 1)
        self.assertEqual(dash.today_pending, 1)
        self.assertEqual(dash.today_completed, 2)
        self.assertEqual(dash.today_cancelled, 1)
        # Upcoming: today confirmed + today pending + tomorrow confirmed.
        self.assertEqual(dash.today_upcoming, 3)
        # Exact distinct customers in accessible scope (A, B, C; the
        # business-2-only customer D is not visible to this manager).
        self.assertEqual(dash.total_customers, 3)
        # Booking value excludes cancelled (5) and tomorrow (70):
        # 100 + 50 + 40 + 10 = 200 of the accessible currency.
        self.assertIn('200.00', dash.today_booking_value)
        self.assertIn(self.currency_a.name, dash.today_booking_value)
        # Recorded paid value is only the paid booking (40), labelled
        # distinctly from booking value.
        self.assertIn('40.00', dash.today_paid_value)
        self.assertNotIn('200', dash.today_paid_value)

    def test_currency_separation(self):
        if not self.currency_b or not self.business3:
            self.skipTest('no second currency available')
        self._make_booking(
            self.cust_a, self.staff_biz3, self.service3, self.business3,
            datetime.now(timezone.utc).date(), 'confirmed', 'unpaid', 30.0,
            currency=self.currency_b)
        dash = self._dashboard(self.manager)
        # Each currency is reported separately, never combined.
        self.assertIn('200.00', dash.today_booking_value)
        self.assertIn(self.currency_a.name, dash.today_booking_value)
        self.assertIn(self.currency_b.name, dash.today_booking_value)
        self.assertIn('30.00', dash.today_booking_value)
        self.assertEqual(dash.today_booking_value.count('·'), 1)

    def test_empty_dashboard_for_business_without_bookings_today(self):
        manager3 = new_test_user(
            self.env, login='dash_manager_empty',
            groups='knk_appointment_booking.group_appointment_manager')
        self.env['appointment.business'].create({
            'name': 'Dashboard Empty Business',
            'manager_user_ids': [(6, 0, [manager3.id])],
            'timezone': 'UTC',
        })
        dash = self._dashboard(manager3)
        self.assertEqual(dash.today_total, 0)
        self.assertEqual(dash.total_customers, 0)
        self.assertEqual(dash.today_booking_value, '—')
        self.assertEqual(dash.today_paid_value, '—')

    def test_business_today_helper_timezone_boundaries(self):
        now = datetime(2026, 1, 1, 20, 0, tzinfo=timezone.utc)
        self.assertEqual(
            self.Dashboard._business_today('Asia/Kolkata', now=now),
            date(2026, 1, 2))
        self.assertEqual(
            self.Dashboard._business_today('America/New_York', now=now),
            date(2026, 1, 1))
        self.assertEqual(
            self.Dashboard._business_today('Invalid/Zone', now=now),
            date(2026, 1, 1))

    def test_dashboard_menu_groups_restricted(self):
        menu = self.env.ref('knk_appointment_booking.menu_appointment_dashboard')
        manager_group = self.env.ref(
            'knk_appointment_booking.group_appointment_manager')
        system_group = self.env.ref('base.group_system')
        self.assertIn(manager_group, menu.group_ids)
        self.assertIn(system_group, menu.group_ids)
        self.assertFalse(menu.group_ids & self.staff1_user.group_ids)
        legacy_action = self.env.ref(
            'knk_appointment_booking.appointment_dashboard_action')
        self.assertEqual(legacy_action._name, 'ir.actions.act_window')
        action = self.env.ref(
            'knk_appointment_booking.appointment_dashboard_client_action')
        self.assertEqual(action._name, 'ir.actions.client')
        self.assertEqual(action.tag, 'knk_appointment_booking.dashboard')
        self.assertEqual(menu.action, action)

    # ------------------------------------------------------------------
    # Staff-level record security (Q5)
    # ------------------------------------------------------------------

    def test_staff_sees_only_own_bookings(self):
        own_ids = {self.bk_confirmed.id, self.bk_completed_paid.id,
                   self.bk_cancelled.id}
        visible = self.Booking.with_user(self.staff1_user).search([])
        self.assertEqual(set(visible.ids), own_ids)
        with self.assertRaises(AccessError):
            self.Booking.with_user(self.staff1_user) \
                .browse(self.bk_pending.id).read(
                    ['booking_status'])
        groups = self.Booking.with_user(self.staff1_user).read_group(
            [], ['staff_id'], ['id:count'])
        group_staff_ids = []
        for group in groups:
            value = group[0] if isinstance(group, (list, tuple)) \
                else group.get('staff_id')
            if isinstance(value, (list, tuple)):
                value = value[0]
            group_staff_ids.append(value)
        self.assertEqual(group_staff_ids, [self.staff1.id])

    def test_unlinked_staff_booking_invisible_to_staff(self):
        for user in (self.staff1_user, self.staff2_user):
            visible = self.Booking.with_user(user).search([])
            self.assertNotIn(self.bk_completed_unpaid.id, visible.ids)

    def test_staff_cannot_write_bookings(self):
        with self.assertRaises(AccessError):
            self.Booking.with_user(self.staff1_user) \
                .browse(self.bk_confirmed.id).write(
                    {'customer_notes': 'staff should not write'})

    def test_staff_dashboard_access_denied(self):
        # Approved policy: dashboard is Owner/Manager + Admin only.
        # Staff (group_appointment_user) has no dashboard access at
        # model level, not just a hidden menu.
        with self.assertRaises(AccessError):
            self.Dashboard.with_user(self.staff1_user).create({})
        with self.assertRaises(AccessError):
            self.Dashboard.with_user(self.staff1_user).search([])

    def test_cross_user_transient_isolation(self):
        own = self._dashboard(self.manager)
        self.assertIsInstance(own.today_total, int)
        other = self.Dashboard.with_user(self.manager2).browse(own.id)
        # Search-level isolation is cache-independent; the read check
        # additionally invalidates any cached computed value first.
        self.assertFalse(
            self.Dashboard.with_user(self.manager2)
            .search([('id', '=', own.id)]))
        other.invalidate_recordset()
        with self.assertRaises(AccessError):
            other.read(['today_total'])
        with self.assertRaises(AccessError):
            other.write({'today_total': 999})
        with self.assertRaises(AccessError):
            other.unlink()

    def test_admin_dashboard_access_allowed(self):
        dash = self._dashboard(self.admin)
        self.assertIsInstance(dash.today_total, int)

    def test_manager_business_isolation(self):
        visible2 = self.Booking.with_user(self.manager2).search([])
        self.assertEqual(visible2.ids, [self.bk_biz2.id])
        visible1 = self.Booking.with_user(self.manager).search([])
        self.assertNotIn(self.bk_biz2.id, visible1.ids)

    def test_admin_access_unchanged(self):
        visible = self.Booking.with_user(self.admin).search([])
        for booking in (self.bk_confirmed, self.bk_pending,
                        self.bk_completed_paid, self.bk_completed_unpaid,
                        self.bk_cancelled, self.bk_tomorrow, self.bk_biz2):
            self.assertIn(booking.id, visible.ids)

    def test_portal_has_no_booking_access(self):
        with self.assertRaises(AccessError):
            self.Booking.with_user(self.portal).search([])

    # ------------------------------------------------------------------
    # Structured OWL Dashboard data contract
    # ------------------------------------------------------------------

    def _data(self, user=None, filters=None):
        dash = self._dashboard(user or self.manager)
        return dash.get_dashboard_data(filters)

    def _kpi(self, data, key):
        return data['kpis'][key]

    def test_owl_action_registration_and_fallback_view(self):
        legacy_action = self.env.ref(
            'knk_appointment_booking.appointment_dashboard_action')
        self.assertEqual(legacy_action._name, 'ir.actions.act_window')
        self.assertEqual(legacy_action.res_model, 'appointment.dashboard')
        action = self.env.ref(
            'knk_appointment_booking.appointment_dashboard_client_action')
        self.assertEqual(action._name, 'ir.actions.client')
        self.assertEqual(action.tag, 'knk_appointment_booking.dashboard')
        view = self.env.ref(
            'knk_appointment_booking.appointment_dashboard_form')
        self.assertEqual(view.model, 'appointment.dashboard')
        menu = self.env.ref(
            'knk_appointment_booking.menu_appointment_dashboard')
        self.assertEqual(menu.action, action)

    def test_dashboard_data_today_counts_and_values(self):
        data = self._data()
        self.assertEqual(data['filters']['range'], 'today')
        self.assertEqual(data['kpis']['total'], 5)
        self.assertEqual(data['kpis']['confirmed'], 1)
        self.assertEqual(data['kpis']['pending'], 1)
        self.assertEqual(data['kpis']['completed'], 2)
        self.assertEqual(data['kpis']['cancelled'], 1)
        self.assertEqual(data['kpis']['upcoming'], 3)
        self.assertEqual(data['kpis']['customers'], 3)
        booking_values = {row['currency_name']: row['amount']
                          for row in data['booking_value']}
        self.assertEqual(booking_values[self.currency_a.name], 200.0)
        paid_values = {row['currency_name']: row['amount']
                       for row in data['recorded_paid_value']}
        self.assertEqual(paid_values[self.currency_a.name], 40.0)
        self.assertIn('not collected revenue', data['financial_note'])

    def test_dashboard_data_currency_separation(self):
        if not self.currency_b or not self.business3:
            self.skipTest('no second currency available')
        self._make_booking(
            self.cust_a, self.staff_biz3, self.service3, self.business3,
            datetime.now(timezone.utc).date(), 'confirmed', 'unpaid', 30.0,
            currency=self.currency_b)
        data = self._data()
        values = {row['currency_name']: row['amount']
                  for row in data['booking_value']}
        self.assertEqual(values[self.currency_a.name], 200.0)
        self.assertEqual(values[self.currency_b.name], 30.0)
        self.assertEqual(len(data['booking_value']), 2)

    def test_dashboard_data_business_filter_and_business_isolation(self):
        data = self._data(filters={'business_id': self.business1.id})
        self.assertEqual(data['selected_business_id'], self.business1.id)
        self.assertEqual(data['scope']['business_count'], 1)
        self.assertEqual([item['id'] for item in data['businesses']],
                         [self.business1.id])
        self.assertEqual(data['kpis']['total'], 5)
        with self.assertRaises(ValidationError):
            self._data(filters={'business_id': self.business2.id})

    def test_dashboard_data_admin_global_scope(self):
        data = self._data(user=self.admin)
        business_ids = {item['id'] for item in data['businesses']}
        self.assertIn(self.business1.id, business_ids)
        self.assertIn(self.business2.id, business_ids)
        self.assertGreaterEqual(data['scope']['business_count'], 2)

    def test_dashboard_data_staff_and_portal_denied(self):
        with self.assertRaises(AccessError):
            self._data(user=self.staff1_user)
        with self.assertRaises(AccessError):
            self._data(user=self.portal)

    def test_dashboard_data_invalid_filters(self):
        with self.assertRaises(ValidationError):
            self._data(filters={'range': 'forever'})
        with self.assertRaises(ValidationError):
            self._data(filters={'range': 'custom', 'date_from': '2026-01-01'})
        with self.assertRaises(ValidationError):
            self._data(filters={
                'range': 'custom',
                'date_from': 'not-a-date', 'date_to': '2026-01-02'})
        with self.assertRaises(ValidationError):
            self._data(filters={
                'range': 'custom',
                'date_from': '2026-01-03', 'date_to': '2026-01-02'})
        with self.assertRaises(ValidationError):
            self._data(filters={'business_id': 'not-an-id'})

    def test_dashboard_data_date_ranges(self):
        today = datetime.now(timezone.utc).date()
        yesterday_data = self._data(filters={'range': 'yesterday'})
        self.assertEqual(yesterday_data['kpis']['total'], 0)
        last_7_days = self._data(filters={'range': 'last_7_days'})
        self.assertEqual(last_7_days['kpis']['total'], 5)
        last_30_days = self._data(filters={'range': 'last_30_days'})
        self.assertEqual(last_30_days['kpis']['total'], 5)
        this_month = self._data(filters={'range': 'this_month'})
        self.assertGreaterEqual(this_month['kpis']['total'], 5)
        custom = self._data(filters={
            'range': 'custom',
            'date_from': fields.Date.to_string(today),
            'date_to': fields.Date.to_string(today + timedelta(days=1)),
        })
        self.assertEqual(custom['kpis']['total'], 6)
        self.assertIn(fields.Date.to_string(today),
                      {row['id'] for row in custom['charts']['by_day']})

    def test_dashboard_data_chart_and_recent_aggregations(self):
        data = self._data(filters={'range': 'today'})
        charts = data['charts']
        self.assertTrue(charts['by_day'])
        self.assertTrue(charts['by_service'])
        self.assertTrue(charts['by_staff'])
        status = {row['id']: row['count'] for row in charts['status']}
        self.assertEqual(status.get('confirmed'), 1)
        self.assertEqual(status.get('pending_confirmation'), 1)
        self.assertEqual(status.get('completed'), 2)
        self.assertEqual(status.get('cancelled'), 1)
        service_counts = {row['name']: row['count'] for row in charts['by_service']}
        self.assertEqual(service_counts.get(self.service1.name), 5)
        self.assertEqual(len(data['recent_appointments']), 5)
        self.assertLessEqual(len(data['recent_appointments']), data['recent_limit'])
        row = data['recent_appointments'][0]
        self.assertTrue(row['name'])
        self.assertIn('customer_name', row)
        self.assertIn('formatted_amount', row)
        self.assertLessEqual(len(data['recent_appointments']), 50)

    def test_dashboard_data_excludes_inaccessible_customer_and_business(self):
        data = self._data()
        customers = {row['customer_name']
                     for row in data['recent_appointments']}
        self.assertNotIn(self.cust_d.name, customers)
        self.assertNotIn(self.business2.id,
                         {row['business_id'] for row in data['recent_appointments']})

    def test_dashboard_data_navigation_links(self):
        data = self._data()
        keys = [item['key'] for item in data['navigation']]
        self.assertEqual(keys, ['appointments', 'calendar', 'services',
                                'staff', 'reports'])
        for item in data['navigation']:
            self.env.ref(item['xmlid'])
