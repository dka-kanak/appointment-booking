# Part of Odoo. See LICENSE file for full copyright and licensing details.

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user


class TestAppointmentStaff(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Business = cls.env['appointment.business']
        cls.Service = cls.env['appointment.service']
        cls.Staff = cls.env['appointment.staff']
        cls.Calendar = cls.env['resource.calendar']

        cls.manager_1 = new_test_user(
            cls.env, login='staff_manager_1',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.manager_2 = new_test_user(
            cls.env, login='staff_manager_2',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.plain_user = new_test_user(
            cls.env, login='staff_plain_user',
            groups='knk_appointment_booking.group_appointment_user')

        cls.business_1 = cls.Business.create({
            'name': 'Staff Business One',
            'manager_user_ids': [(6, 0, [cls.manager_1.id])],
            'user_user_ids': [(6, 0, [cls.plain_user.id])],
        })
        cls.business_2 = cls.Business.create({
            'name': 'Staff Business Two',
            'manager_user_ids': [(6, 0, [cls.manager_2.id])],
        })
        cls.service_1 = cls.Service.create({
            'name': 'Staff Service One',
            'business_id': cls.business_1.id,
            'duration': 30,
        })
        cls.service_1b = cls.Service.create({
            'name': 'Staff Service One B',
            'business_id': cls.business_1.id,
            'duration': 45,
        })
        cls.service_2 = cls.Service.create({
            'name': 'Staff Service Two',
            'business_id': cls.business_2.id,
            'duration': 60,
        })
        cls.staff_1 = cls.Staff.create({
            'name': 'Priya',
            'business_id': cls.business_1.id,
        })
        cls.staff_2 = cls.Staff.create({
            'name': 'Rahul',
            'business_id': cls.business_2.id,
        })

    # --- creation & required fields -------------------------------------
    def test_staff_creation_defaults(self):
        self.assertTrue(self.staff_1.active)
        self.assertTrue(self.staff_1.booking_enabled)
        self.assertEqual(
            self.staff_1.company_id, self.business_1.company_id)

    def test_staff_multiple_per_business(self):
        extra = self.Staff.create({
            'name': 'Amit',
            'business_id': self.business_1.id,
        })
        self.assertIn(
            extra.id,
            self.Staff.search(
                [('business_id', '=', self.business_1.id)]).ids)

    def test_staff_name_and_business_required(self):
        with self.assertRaises(IntegrityError):
            with self.cr.savepoint():
                self.Staff.create({'business_id': self.business_1.id})
        with self.assertRaises(IntegrityError):
            with self.cr.savepoint():
                self.Staff.create({'name': 'No Business Staff'})

    # --- service assignment (same business) ------------------------------
    def test_assign_staff_to_service(self):
        self.service_1.write({'staff_ids': [(6, 0, [self.staff_1.id])]})
        self.assertEqual(self.service_1.staff_ids, self.staff_1)
        self.assertEqual(self.staff_1.service_ids, self.service_1)

    def test_assign_multiple_staff_and_services(self):
        colleague = self.Staff.create({
            'name': 'Kiran',
            'business_id': self.business_1.id,
        })
        self.service_1.write(
            {'staff_ids': [(6, 0, [self.staff_1.id, colleague.id])]})
        self.assertEqual(
            set(self.service_1.staff_ids.ids),
            {self.staff_1.id, colleague.id})
        self.staff_1.write({'service_ids': [(4, self.service_1b.id)]})
        self.assertIn(self.service_1b.id, self.staff_1.service_ids.ids)
        self.assertIn(self.staff_1.id, self.service_1b.staff_ids.ids)

    def test_assign_staff_via_staff_side(self):
        self.staff_1.write({'service_ids': [(6, 0, [self.service_1.id])]})
        self.assertEqual(self.service_1.staff_ids, self.staff_1)

    # --- cross-business rejection ----------------------------------------
    def test_cross_business_staff_assignment_rejected_on_service(self):
        with self.assertRaises(ValidationError):
            self.service_1.write({'staff_ids': [(4, self.staff_2.id)]})

    def test_cross_business_assignment_rejected_on_staff(self):
        with self.assertRaises(ValidationError):
            self.staff_1.write({'service_ids': [(4, self.service_2.id)]})

    def test_cross_business_assignment_rejected_on_create(self):
        with self.assertRaises(ValidationError):
            with self.cr.savepoint():
                self.Service.create({
                    'name': 'Bad Assignment Service',
                    'business_id': self.business_1.id,
                    'staff_ids': [(6, 0, [self.staff_2.id])],
                    'duration': 30,
                })

    # --- security: manager ------------------------------------------------
    def test_manager_crud_on_assigned_business_staff(self):
        staff = self.Staff.with_user(self.manager_1).create({
            'name': 'Managed Staff',
            'business_id': self.business_1.id,
        })
        staff.with_user(self.manager_1).write({'phone': '999'})
        self.assertEqual(staff.phone, '999')

    def test_manager_cannot_access_other_business_staff(self):
        with self.assertRaises(AccessError):
            self.staff_2.with_user(self.manager_1).read(['name'])
        with self.assertRaises(AccessError):
            self.staff_2.with_user(self.manager_1).write({'phone': '1'})
        with self.assertRaises(AccessError):
            with self.cr.savepoint():
                self.Staff.with_user(self.manager_1).create({
                    'name': 'Intruder', 'business_id': self.business_2.id})
        self.assertEqual(
            self.Staff.with_user(self.manager_1).search([]), self.staff_1)

    def test_manager_unlink_policy(self):
        with self.assertRaises(AccessError):
            self.staff_2.with_user(self.manager_1).unlink()
        own = self.Staff.with_user(self.manager_1).create({
            'name': 'Disposable Staff',
            'business_id': self.business_1.id,
        })
        with self.assertRaises(AccessError):
            own.with_user(self.manager_1).unlink()
        self.assertTrue(self.Staff.search([('id', '=', own.id)]))
        # Archive/restore remains available to the manager.
        own.with_user(self.manager_1).write({'active': False})
        self.assertFalse(self.Staff.search([('id', '=', own.id)]))
        own.with_user(self.manager_1).write({'active': True})
        self.assertEqual(self.Staff.search([('id', '=', own.id)]), own)

    def test_admin_can_unlink_staff(self):
        staff = self.Staff.create({
            'name': 'Admin Disposable Staff',
            'business_id': self.business_1.id,
        })
        admin = self.env.ref('base.user_admin')
        staff.with_user(admin).unlink()
        self.assertFalse(self.Staff.search([('id', '=', staff.id)]))

    def test_multi_business_manager_staff_access(self):
        self.business_2.write({'manager_user_ids': [(4, self.manager_1.id)]})
        self.assertEqual(
            set(self.Staff.with_user(self.manager_1).search([]).ids),
            {self.staff_1.id, self.staff_2.id})

    # --- security: reader (Appointment User) ------------------------------
    def test_reader_can_read_assigned_staff(self):
        # plain_user is reader on business_1 only (setUpClass).
        self.assertEqual(
            self.staff_1.with_user(self.plain_user).name, 'Priya')
        with self.assertRaises(AccessError):
            self.staff_1.with_user(self.plain_user).write({'phone': '1'})
        with self.assertRaises(AccessError):
            self.staff_1.with_user(self.plain_user).unlink()
        with self.assertRaises(AccessError):
            with self.cr.savepoint():
                self.Staff.with_user(self.plain_user).create({
                    'name': 'Blocked',
                    'business_id': self.business_1.id,
                })

    def test_reader_cannot_read_other_business_staff(self):
        with self.assertRaises(AccessError):
            self.staff_2.with_user(self.plain_user).read(['name'])
        self.assertFalse(self.Staff.with_user(self.plain_user).search(
            [('id', '=', self.staff_2.id)]))

    def test_unassigned_user_no_staff_access(self):
        outsider = new_test_user(self.env, login='staff_outsider')
        with self.assertRaises(AccessError):
            self.staff_1.with_user(outsider).read(['name'])

    def test_admin_access_all_staff(self):
        admin = self.env.ref('base.user_admin')
        # The E2 database is long-lived and may hold staff from earlier
        # runs: admin must see this fixture's staff (superset assert),
        # not exactly this fixture's set.
        visible_ids = set(self.Staff.with_user(admin).search([]).ids)
        self.assertTrue(
            {self.staff_1.id, self.staff_2.id}.issubset(visible_ids))
        self.assertEqual(
            self.staff_1.with_user(admin).read(['name'])[0]['id'],
            self.staff_1.id)

    # --- schedule (resource.calendar reuse) -------------------------------
    def test_staff_working_schedule_with_breaks(self):
        calendar = self.Calendar.create({
            'name': 'Priya Schedule',
            'attendance_ids': [
                # Monday 09:00-13:00 and 14:00-18:00 (lunch break gap),
                # Tuesday-Friday 09:00-18:00.
                (0, 0, {'dayofweek': '0', 'hour_from': 9, 'hour_to': 13}),
                (0, 0, {'dayofweek': '0', 'hour_from': 14, 'hour_to': 18}),
                (0, 0, {'dayofweek': '1', 'hour_from': 9, 'hour_to': 18}),
                (0, 0, {'dayofweek': '2', 'hour_from': 9, 'hour_to': 18}),
                (0, 0, {'dayofweek': '3', 'hour_from': 9, 'hour_to': 18}),
                (0, 0, {'dayofweek': '4', 'hour_from': 9, 'hour_to': 18}),
            ],
        })
        self.staff_1.write({'working_schedule_id': calendar.id})
        monday = calendar.attendance_ids.filtered(
            lambda att: att.dayofweek == '0')
        self.assertEqual(len(monday), 2)
        self.assertEqual(
            sorted((att.hour_from, att.hour_to) for att in monday),
            [(9.0, 13.0), (14.0, 18.0)])
        # Saturday/Sunday absent = weekly offs under the same calendar.
        self.assertFalse(calendar.attendance_ids.filtered(
            lambda att: att.dayofweek in ('5', '6')))

    def test_invalid_attendance_rejected_by_resource_calendar(self):
        # Overlapping attendances on the same weekday are rejected by
        # core resource.calendar validation (UserError in Odoo 20).
        calendar = self.Calendar.create({
            'name': 'Overlap Schedule',
            'attendance_ids': [
                (0, 0, {'dayofweek': '0', 'hour_from': 9, 'hour_to': 13}),
            ],
        })
        with self.assertRaises(UserError):
            with self.cr.savepoint():
                self.env['resource.calendar.attendance'].create({
                    'calendar_id': calendar.id,
                    'dayofweek': '0',
                    'hour_from': 12,
                    'hour_to': 15,
                })

    def test_business_and_staff_schedules_are_distinct(self):
        business_calendar = self.Calendar.create({'name': 'Business Hours'})
        staff_calendar = self.Calendar.create({'name': 'Priya Hours'})
        self.business_1.write({'working_schedule_id': business_calendar.id})
        self.staff_1.write({'working_schedule_id': staff_calendar.id})
        self.assertNotEqual(
            self.business_1.working_schedule_id,
            self.staff_1.working_schedule_id)

    def test_schedule_cross_business_company_rejected(self):
        other_company = self.env['res.company'].create({'name': 'Staff Other Co'})
        foreign_calendar = self.Calendar.create({
            'name': 'Foreign Schedule',
            'company_id': other_company.id,
        })
        with self.assertRaises(Exception):
            with self.cr.savepoint():
                self.staff_1.write(
                    {'working_schedule_id': foreign_calendar.id})

    # --- archive -----------------------------------------------------------
    def test_staff_archive_behaviour(self):
        self.staff_1.write({'active': False})
        self.assertFalse(self.Staff.search([('id', '=', self.staff_1.id)]))
        self.assertEqual(
            self.Staff.with_context(active_test=False).search(
                [('id', '=', self.staff_1.id)]),
            self.staff_1)
        self.assertFalse(self.Staff.with_user(self.manager_1).search(
            [('id', '=', self.staff_1.id)]))

    # --- Task 5.1: specialization / experience_years ------------------------
    def test_staff_specialization_and_experience_defaults_unset(self):
        self.assertFalse(self.staff_1.specialization)
        self.assertEqual(self.staff_1.experience_years, 0)

    def test_staff_specialization_and_experience_roundtrip(self):
        self.staff_1.write({
            'specialization': 'Dermatology',
            'experience_years': 7,
        })
        self.assertEqual(self.staff_1.specialization, 'Dermatology')
        self.assertEqual(self.staff_1.experience_years, 7)

    def test_staff_negative_experience_rejected(self):
        with self.assertRaises(ValidationError):
            with self.cr.savepoint():
                self.staff_1.write({'experience_years': -1})
        with self.assertRaises(ValidationError):
            with self.cr.savepoint():
                self.Staff.create({
                    'name': 'Negative Experience',
                    'business_id': self.business_1.id,
                    'experience_years': -3,
                })

    def test_staff_experience_zero_allowed(self):
        self.staff_1.write({'experience_years': 0})
        self.assertEqual(self.staff_1.experience_years, 0)