# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Batch 2.2 appointment calendar tests (PRD §4.8).

Covers the native read-only calendar view/action/menu, role-based
visibility through the existing ir.access rules (manager = assigned
businesses, staff reader = own appointments, admin unchanged),
server-side write protection, and Asia/Kolkata timezone behaviour.
Fixtures follow test_dashboard_views conventions (own businesses,
users and bookings on a disposable database).
"""

from datetime import date, datetime

from lxml import etree

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests.common import TransactionCase, new_test_user


class TestAppointmentCalendarViews(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Booking = cls.env['appointment.booking']
        cls.Partner = cls.env['res.partner']
        cls.manager = new_test_user(
            cls.env, login='cal_manager',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.manager2 = new_test_user(
            cls.env, login='cal_manager2',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.staff1_user = new_test_user(
            cls.env, login='cal_staff1',
            groups='knk_appointment_booking.group_appointment_user')
        cls.staff2_user = new_test_user(
            cls.env, login='cal_staff2',
            groups='knk_appointment_booking.group_appointment_user')
        cls.staff1_user.partner_id.write({'tz': 'Asia/Kolkata'})
        cls.portal = new_test_user(
            cls.env, login='cal_portal', groups='base.group_portal')
        cls.admin = cls.env.ref('base.user_admin')
        cls.business1 = cls.env['appointment.business'].create({
            'name': 'Calendar Business One',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'user_user_ids': [(6, 0, [cls.staff1_user.id,
                                      cls.staff2_user.id])],
            'timezone': 'Asia/Kolkata',
        })
        cls.business2 = cls.env['appointment.business'].create({
            'name': 'Calendar Business Two',
            'manager_user_ids': [(6, 0, [cls.manager2.id])],
            'timezone': 'Asia/Kolkata',
        })
        cls.service1 = cls.env['appointment.service'].create({
            'name': 'Calendar Service One',
            'business_id': cls.business1.id, 'duration': 30,
            'price': 100.0, 'booking_enabled': True,
            'currency_id': cls.business1.currency_id.id,
        })
        cls.service2 = cls.env['appointment.service'].create({
            'name': 'Calendar Service Two',
            'business_id': cls.business2.id, 'duration': 30,
            'price': 100.0, 'booking_enabled': True,
            'currency_id': cls.business2.currency_id.id,
        })
        cls.staff1 = cls.env['appointment.staff'].create({
            'name': 'Calendar Staff One',
            'business_id': cls.business1.id,
            'user_id': cls.staff1_user.id,
        })
        cls.staff2 = cls.env['appointment.staff'].create({
            'name': 'Calendar Staff Two',
            'business_id': cls.business1.id,
            'user_id': cls.staff2_user.id,
        })
        cls.staff_biz2 = cls.env['appointment.staff'].create({
            'name': 'Calendar Staff Biz2',
            'business_id': cls.business2.id,
        })
        cls.service1.write({'staff_ids': [(6, 0, [cls.staff1.id,
                                                  cls.staff2.id])]})
        cls.service2.write({'staff_ids': [(6, 0, [cls.staff_biz2.id])]})
        cls.cust_a = cls.Partner.create({'name': 'Cal Customer A'})
        cls.cust_b = cls.Partner.create({'name': 'Cal Customer B'})
        # Stored datetimes are UTC. bk1 07:30Z = 13:00 IST same day;
        # bk4 19:00Z = 00:30 IST next day (midnight boundary).
        cls.bk1 = cls._make_booking(
            cls.cust_a, cls.staff1, cls.service1, cls.business1,
            '2026-12-30 07:30:00', '2026-12-30 08:00:00',
            date(2026, 12, 30), 'confirmed')
        cls.bk2 = cls._make_booking(
            cls.cust_b, cls.staff2, cls.service1, cls.business1,
            '2026-12-30 09:00:00', '2026-12-30 09:30:00',
            date(2026, 12, 30), 'confirmed')
        cls.bk3 = cls._make_booking(
            cls.cust_a, cls.staff_biz2, cls.service2, cls.business2,
            '2026-12-30 10:00:00', '2026-12-30 10:30:00',
            date(2026, 12, 30), 'confirmed')
        cls.bk4 = cls._make_booking(
            cls.cust_b, cls.staff1, cls.service1, cls.business1,
            '2026-12-30 19:00:00', '2026-12-30 19:30:00',
            False, 'pending_confirmation')

    @classmethod
    def _make_booking(cls, customer, staff, service, business,
                      start, end, on_date, status):
        vals = {
            'business_id': business.id,
            'service_id': service.id,
            'staff_id': staff.id,
            'customer_id': customer.id,
            'start_datetime': start,
            'end_datetime': end,
        }
        if on_date:
            vals['appointment_date'] = on_date
        booking = cls.Booking.create(vals)
        # Fixtures bypass protected lifecycle fields via SQL,
        # mirroring test_dashboard_views conventions.
        cls.env.cr.execute("""
            UPDATE appointment_booking
               SET booking_status = %s,
                   payment_option = 'pay_at_business',
                   payment_status = 'unpaid'
             WHERE id = %s
        """, [status, booking.id])
        booking.invalidate_recordset()
        return booking

    def _calendar_arch(self):
        cal_view = self.env.ref(
            'knk_appointment_booking.appointment_booking_calendar')
        arch = cal_view.get_views(
            [(cal_view.id, 'calendar')])['views']['calendar']['arch']
        return cal_view, etree.fromstring(arch)

    # ------------------------------------------------------------------
    # Functionality
    # ------------------------------------------------------------------

    def test_calendar_action_loads_and_arch_mapping(self):
        action = self.env.ref(
            'knk_appointment_booking.appointment_booking_calendar_action')
        self.assertEqual(action.res_model, 'appointment.booking')
        self.assertIn('calendar', (action.view_mode or '').split(','))
        cal_view, arch = self._calendar_arch()
        self.assertEqual(arch.get('date_start'), 'start_datetime')
        self.assertEqual(arch.get('date_stop'), 'end_datetime')
        self.assertEqual(
            set((arch.get('scales') or '').split(',')),
            {'day', 'week', 'month'})

    def test_appointments_action_switcher_includes_calendar(self):
        action = self.env.ref(
            'knk_appointment_booking.appointment_booking_action')
        modes = (action.view_mode or '').split(',')
        self.assertIn('list', modes)
        self.assertIn('calendar', modes)
        cal_view = self.env.ref(
            'knk_appointment_booking.appointment_booking_calendar')
        list_view = self.env.ref(
            'knk_appointment_booking.appointment_booking_list')
        result = cal_view.get_views(
            [(list_view.id, 'list'), (cal_view.id, 'calendar')])
        self.assertIn('list', result['views'])
        self.assertIn('calendar', result['views'])
        cal_arch = etree.fromstring(result['views']['calendar']['arch'])
        self.assertEqual(cal_arch.get('date_start'), 'start_datetime')
        self.assertEqual(cal_arch.get('date_stop'), 'end_datetime')
        cal_fields = {f.get('name') for f in cal_arch.iter('field')}
        for name in ('customer_name', 'service_name', 'staff_name'):
            self.assertIn(name, cal_fields)
        list_arch = etree.fromstring(result['views']['list']['arch'])
        list_fields = {f.get('name') for f in list_arch.iter('field')}
        self.assertIn('start_datetime', list_fields)

    def test_calendar_popover_fields_and_filters(self):
        _, arch = self._calendar_arch()
        field_names = {f.get('name') for f in arch.iter('field')}
        for name in ('customer_name', 'service_name', 'staff_name',
                     'business_id', 'booking_status'):
            self.assertIn(name, field_names)
        staff_node = arch.xpath('//field[@name="staff_id"]')[0]
        self.assertEqual(staff_node.get('filters'), '1')

    def test_calendar_menu_groups(self):
        menu = self.env.ref(
            'knk_appointment_booking.menu_appointment_calendar')
        user_group = self.env.ref(
            'knk_appointment_booking.group_appointment_user')
        self.assertEqual(set(menu.group_ids.ids), {user_group.id})
        action = self.env.ref(
            'knk_appointment_booking.appointment_booking_calendar_action')
        self.assertEqual(menu.action, action)

    def test_search_view_has_date_filter(self):
        search_view = self.env.ref(
            'knk_appointment_booking.appointment_booking_search')
        arch = etree.fromstring(search_view.arch_db
                                or search_view.arch)
        date_filters = arch.xpath(
            '//filter[@name="filter_start_date"]')
        self.assertTrue(date_filters)
        self.assertEqual(date_filters[0].get('date'), 'start_datetime')

    # ------------------------------------------------------------------
    # Read-only
    # ------------------------------------------------------------------

    def test_calendar_arch_readonly_attributes(self):
        _, arch = self._calendar_arch()
        self.assertEqual(arch.get('create'), '0')
        self.assertEqual(arch.get('edit'), '0')
        self.assertEqual(arch.get('delete'), '0')
        self.assertEqual(arch.get('quick_create'), '0')

    def test_manager_cannot_write_scheduling_fields(self):
        with self.assertRaises(AccessError):
            self.bk1.with_user(self.manager).write(
                {'start_datetime': '2026-12-30 11:00:00'})
        with self.assertRaises(AccessError):
            self.bk1.with_user(self.manager).write(
                {'staff_id': self.staff2.id})
        self.assertEqual(self.bk1.start_datetime,
                         datetime(2026, 12, 30, 7, 30))

    def test_admin_cannot_write_scheduling_fields(self):
        with self.assertRaises(AccessError):
            self.bk1.with_user(self.admin).write(
                {'end_datetime': '2026-12-30 12:00:00'})
        self.assertEqual(self.bk1.end_datetime,
                         datetime(2026, 12, 30, 8, 0))

    def test_staff_cannot_create_or_write_bookings(self):
        with self.assertRaises(AccessError):
            self.bk1.with_user(self.staff1_user).write(
                {'customer_notes': 'staff must not write'})
        with self.assertRaises(AccessError):
            self.Booking.with_user(self.staff1_user).create({
                'business_id': self.business1.id,
                'service_id': self.service1.id,
                'staff_id': self.staff1.id,
                'customer_id': self.cust_a.id,
                'appointment_date': date(2026, 12, 30),
                'start_datetime': '2026-12-30 11:00:00',
                'end_datetime': '2026-12-30 11:30:00',
            })

    # ------------------------------------------------------------------
    # Security
    # ------------------------------------------------------------------

    def test_manager_assigned_business_only(self):
        visible = self.Booking.with_user(self.manager).search([])
        self.assertEqual(set(visible.ids),
                         {self.bk1.id, self.bk2.id, self.bk4.id})
        with self.assertRaises(AccessError):
            self.Booking.with_user(self.manager) \
                .browse(self.bk3.id).read(['booking_status'])

    def test_staff_own_appointments_only(self):
        visible1 = self.Booking.with_user(self.staff1_user).search([])
        self.assertEqual(set(visible1.ids), {self.bk1.id, self.bk4.id})
        visible2 = self.Booking.with_user(self.staff2_user).search([])
        self.assertEqual(set(visible2.ids), {self.bk2.id})
        with self.assertRaises(AccessError):
            self.Booking.with_user(self.staff1_user) \
                .browse(self.bk2.id).read(['booking_status'])
        with self.assertRaises(AccessError):
            self.Booking.with_user(self.staff1_user) \
                .browse(self.bk3.id).read(['booking_status'])

    def test_admin_sees_all_and_portal_denied(self):
        visible = self.Booking.with_user(self.admin).search([])
        self.assertEqual(set(visible.ids),
                         {self.bk1.id, self.bk2.id,
                          self.bk3.id, self.bk4.id})
        with self.assertRaises(AccessError):
            self.Booking.with_user(self.portal).search([])

    def test_calendar_range_search_consistent_with_list(self):
        calendar_domain = [
            ('start_datetime', '>=', '2026-12-01 00:00:00'),
            ('start_datetime', '<', '2027-01-15 00:00:00'),
        ]
        for user, expected in (
                (self.manager, {self.bk1.id, self.bk2.id, self.bk4.id}),
                (self.staff1_user, {self.bk1.id, self.bk4.id}),
                (self.admin, {self.bk1.id, self.bk2.id,
                               self.bk3.id, self.bk4.id})):
            listed = self.Booking.with_user(user).search([])
            calendared = self.Booking.with_user(user).search(
                calendar_domain)
            self.assertEqual(set(listed.ids), expected)
            self.assertEqual(set(calendared.ids), expected)

    def test_domain_filter_cannot_bypass_staff_scope(self):
        # Staff explicitly filtering by another staff member / another
        # business gets an empty result, not the other records.
        own_other = self.Booking.with_user(self.staff1_user).search(
            [('staff_id', '=', self.staff2.id)])
        self.assertFalse(own_other)
        other_biz = self.Booking.with_user(self.staff1_user).search(
            [('business_id', '=', self.business2.id)])
        self.assertFalse(other_biz)
        mgr_other = self.Booking.with_user(self.manager).search(
            [('business_id', '=', self.business2.id)])
        self.assertFalse(mgr_other)

    def test_staff_read_group_scope(self):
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

    # ------------------------------------------------------------------
    # Timezone and filters
    # ------------------------------------------------------------------

    def test_kolkata_user_timezone_conversion(self):
        local = fields.Datetime.context_timestamp(
            self.bk1.with_context(tz='Asia/Kolkata'),
            self.bk1.start_datetime)
        self.assertEqual(local.date(), date(2026, 12, 30))
        self.assertEqual((local.hour, local.minute), (13, 0))
        # A Kolkata-configured staff user's env tz converts the same.
        local2 = fields.Datetime.context_timestamp(
            self.bk1.with_user(self.staff1_user), self.bk1.start_datetime)
        self.assertEqual((local2.hour, local2.minute), (13, 0))

    def test_midnight_boundary_derives_next_day_date(self):
        # 19:00 UTC is 00:30 IST on the next day; the business-local
        # appointment_date derived on create must be that next day.
        self.assertEqual(self.bk4.appointment_date, date(2026, 12, 31))
        local = fields.Datetime.context_timestamp(
            self.bk4.with_context(tz='Asia/Kolkata'),
            self.bk4.start_datetime)
        self.assertEqual(local.date(), date(2026, 12, 31))
        self.assertEqual((local.hour, local.minute), (0, 30))

    def test_search_date_range_ist_day(self):
        # IST day 2026-12-31 spans 18:30Z Dec-30 .. 18:30Z Dec-31.
        in_range = self.Booking.search([
            ('start_datetime', '>=', '2026-12-30 18:30:00'),
            ('start_datetime', '<', '2026-12-31 18:30:00'),
        ])
        self.assertEqual(set(in_range.ids), {self.bk4.id})

    def test_business_service_status_filters(self):
        by_business = self.Booking.search(
            [('business_id', '=', self.business1.id)])
        self.assertEqual(set(by_business.ids),
                         {self.bk1.id, self.bk2.id, self.bk4.id})
        by_service = self.Booking.search(
            [('service_id', '=', self.service2.id)])
        self.assertEqual(by_service.ids, [self.bk3.id])
        by_status = self.Booking.search(
            [('booking_status', '=', 'pending_confirmation')])
        self.assertEqual(by_status.ids, [self.bk4.id])
