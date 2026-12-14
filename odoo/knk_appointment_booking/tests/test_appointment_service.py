# Part of Odoo. See LICENSE file for full copyright and licensing details.

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user


class TestAppointmentService(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Business = cls.env['appointment.business']
        cls.Category = cls.env['appointment.service.category']
        cls.Service = cls.env['appointment.service']

        cls.manager_1 = new_test_user(
            cls.env, login='svc_manager_1',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.manager_2 = new_test_user(
            cls.env, login='svc_manager_2',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.plain_user = new_test_user(
            cls.env, login='svc_plain_user',
            groups='knk_appointment_booking.group_appointment_user')

        cls.business_1 = cls.Business.create({
            'name': 'Svc Business One',
            'manager_user_ids': [(6, 0, [cls.manager_1.id])],
        })
        cls.business_2 = cls.Business.create({
            'name': 'Svc Business Two',
            'manager_user_ids': [(6, 0, [cls.manager_2.id])],
        })
        cls.category_1 = cls.Category.create({
            'name': 'Hair Services',
            'business_id': cls.business_1.id,
        })
        cls.category_2 = cls.Category.create({
            'name': 'Consultation',
            'business_id': cls.business_2.id,
        })
        cls.service_1 = cls.Service.create({
            'name': 'Haircut',
            'code': 'HAIRCUT',
            'business_id': cls.business_1.id,
            'category_id': cls.category_1.id,
            'duration': 30,
            'price': 499.0,
        })
        cls.service_2 = cls.Service.create({
            'name': 'Consultation',
            'business_id': cls.business_2.id,
            'category_id': cls.category_2.id,
            'duration': 45,
            'price': 999.0,
        })

    # --- creation & defaults -------------------------------------------
    def test_category_creation_defaults(self):
        self.assertTrue(self.category_1.active)
        self.assertEqual(self.category_1.company_id, self.business_1.company_id)

    def test_service_creation_defaults(self):
        self.assertEqual(self.service_1.currency_id, self.business_1.currency_id)
        self.assertTrue(self.service_1.booking_enabled)
        self.assertTrue(self.service_1.active)
        self.assertEqual(self.service_1.buffer_before, 0)
        self.assertEqual(self.service_1.advance_payment_type, 'none')

    def test_category_name_and_business_required(self):
        with self.assertRaises(IntegrityError):
            with self.cr.savepoint():
                self.Category.create({'business_id': self.business_1.id})
        with self.assertRaises(IntegrityError):
            with self.cr.savepoint():
                self.Category.create({'name': 'No Business'})

    def test_service_name_business_duration_required(self):
        with self.assertRaises(IntegrityError):
            with self.cr.savepoint():
                self.Service.create({'business_id': self.business_1.id})
        with self.assertRaises(IntegrityError):
            with self.cr.savepoint():
                self.Service.create({'name': 'No Business Service'})
        with self.assertRaises(ValidationError):
            self.service_1.write({'duration': 0})
        with self.assertRaises(ValidationError):
            self.service_1.write({'duration': -5})

    # --- numeric constraints --------------------------------------------
    def test_buffer_and_slot_interval_non_negative(self):
        with self.assertRaises(ValidationError):
            self.service_1.write({'buffer_before': -1})
        with self.assertRaises(ValidationError):
            self.service_1.write({'buffer_after': -1})
        with self.assertRaises(ValidationError):
            self.service_1.write({'slot_interval': -1})

    def test_price_and_advance_amount_constraints(self):
        with self.assertRaises(ValidationError):
            self.service_1.write({'price': -1})
        # Percentage lives in its own Float field (Step 6B/M2).
        with self.assertRaises(ValidationError):
            self.service_1.write(
                {'advance_payment_type': 'percentage',
                 'advance_payment_percentage': 150})
        with self.assertRaises(ValidationError):
            self.service_1.write(
                {'advance_payment_type': 'percentage',
                 'advance_payment_percentage': -5})
        self.service_1.write(
            {'advance_payment_type': 'percentage',
             'advance_payment_percentage': 25.5})
        self.assertEqual(self.service_1.advance_payment_percentage, 25.5)
        # Fixed amount: negative rejected, valid accepted.
        with self.assertRaises(ValidationError):
            self.service_1.write(
                {'advance_payment_type': 'fixed',
                 'advance_payment_amount': -10})
        self.service_1.write(
            {'advance_payment_type': 'fixed',
             'advance_payment_amount': 100})
        self.assertEqual(self.service_1.advance_payment_amount, 100)

    def test_advance_full_and_none_semantics(self):
        # 'none' (pay at business) and 'full' (full price as advance)
        # ignore amount/percentage fields by documented semantics.
        self.service_1.write({'advance_payment_type': 'none'})
        self.assertEqual(self.service_1.advance_payment_type, 'none')
        self.service_1.write(
            {'advance_payment_type': 'full',
             'advance_payment_percentage': 25.5,
             'advance_payment_amount': 999})
        self.assertEqual(self.service_1.advance_payment_type, 'full')

    def test_percentage_precision_independent_of_currency(self):
        jpy = self.env['res.currency'].with_context(active_test=False).search(
            [('name', '=', 'JPY')], limit=1)
        if not jpy:
            self.skipTest('JPY currency not available')
        self.business_1.write({'currency_id': jpy.id})
        service = self.Service.create({
            'name': 'Precision Service',
            'business_id': self.business_1.id,
            'duration': 30,
            'advance_payment_type': 'percentage',
            'advance_payment_percentage': 25.50,
        })
        # 0-digit JPY rounding must not corrupt the percentage.
        self.assertEqual(service.advance_payment_percentage, 25.5)
        self.assertEqual(service.currency_id, jpy)

    def test_currency_defaults_from_business(self):
        other_currency = self.env['res.currency'].with_context(
            active_test=False).search(
            [('id', '!=', self.business_1.currency_id.id)], limit=1)
        self.assertTrue(other_currency)
        self.business_1.write({'currency_id': other_currency.id})
        service = self.Service.create({
            'name': 'Currency Default Service',
            'business_id': self.business_1.id,
            'duration': 30,
        })
        self.assertEqual(service.currency_id, other_currency)

    def test_explicit_currency_preserved(self):
        explicit = self.env['res.currency'].with_context(
            active_test=False).search(
            [('id', '!=', self.business_1.currency_id.id)], limit=1)
        service = self.Service.create({
            'name': 'Explicit Currency Service',
            'business_id': self.business_1.id,
            'currency_id': explicit.id,
            'duration': 30,
        })
        self.assertEqual(service.currency_id, explicit)

    def test_slot_interval_default_zero_means_duration(self):
        self.assertEqual(self.service_1.slot_interval, 0)
        self.service_1.write({'slot_interval': 15})
        self.assertEqual(self.service_1.slot_interval, 15)

    # --- business consistency -------------------------------------------
    def test_category_business_consistency_same_company(self):
        # category_2 belongs to business_2 (same company): must still be
        # rejected for a business_1 service.
        with self.assertRaises(ValidationError):
            self.Service.create({
                'name': 'Cross Business Service',
                'business_id': self.business_1.id,
                'category_id': self.category_2.id,
                'duration': 30,
            })

    def test_category_business_consistency_on_write(self):
        with self.assertRaises(ValidationError):
            self.service_1.write({'category_id': self.category_2.id})

    def test_duplicate_category_name_per_business_allowed(self):
        # Step 6B/L2: PRD does not require category-name uniqueness.
        duplicate = self.Category.create({
            'name': 'Hair Services',
            'business_id': self.business_1.id,
        })
        self.assertEqual(duplicate.name, 'Hair Services')

    def test_duplicate_service_code_per_business_rejected(self):
        with self.assertRaises(IntegrityError):
            with self.cr.savepoint():
                self.Service.create({
                    'name': 'Another Haircut',
                    'code': 'HAIRCUT',
                    'business_id': self.business_1.id,
                    'duration': 30,
                })
        # Same code in another business is fine.
        other = self.Service.create({
            'name': 'Other Haircut',
            'code': 'HAIRCUT',
            'business_id': self.business_2.id,
            'duration': 30,
        })
        self.assertEqual(other.code, 'HAIRCUT')

    # --- access: assigned manager ---------------------------------------
    def test_manager_full_crud_on_assigned_business(self):
        category = self.Category.with_user(self.manager_1).create({
            'name': 'Skin Care',
            'business_id': self.business_1.id,
        })
        service = self.Service.with_user(self.manager_1).create({
            'name': 'Facial',
            'business_id': self.business_1.id,
            'category_id': category.id,
            'duration': 60,
            'price': 1499.0,
        })
        service.with_user(self.manager_1).write({'price': 1299.0})
        self.assertEqual(service.price, 1299.0)

    def test_manager_cannot_access_other_business_catalogue(self):
        with self.assertRaises(AccessError):
            self.service_2.with_user(self.manager_1).read(['name'])
        with self.assertRaises(AccessError):
            self.category_2.with_user(self.manager_1).read(['name'])
        with self.assertRaises(AccessError):
            self.service_2.with_user(self.manager_1).write({'price': 1})
        # Search must not leak the other business' catalogue.
        self.assertEqual(
            self.Service.with_user(self.manager_1).search([]),
            self.service_1)
        self.assertEqual(
            self.Category.with_user(self.manager_1).search([]),
            self.category_1)

    def test_manager_cannot_create_in_other_business(self):
        with self.assertRaises(AccessError):
            with self.cr.savepoint():
                self.Service.with_user(self.manager_1).create({
                    'name': 'Intrusion',
                    'business_id': self.business_2.id,
                    'duration': 30,
                })

    # --- access: read-only user (Step 6B/H1 reader assignment) ----------
    def test_read_only_user_access(self):
        # Pure Appointment User assigned via the dedicated reader field.
        self.business_1.write({'user_user_ids': [(4, self.plain_user.id)]})
        self.assertEqual(
            self.business_1.with_user(self.plain_user).name,
            self.business_1.name)
        self.assertEqual(
            self.category_1.with_user(self.plain_user).name, 'Hair Services')
        self.assertEqual(
            self.service_1.with_user(self.plain_user).name, 'Haircut')
        with self.assertRaises(AccessError):
            self.service_1.with_user(self.plain_user).write({'price': 1})
        with self.assertRaises(AccessError):
            self.category_1.with_user(self.plain_user).write({'name': 'X'})
        with self.assertRaises(AccessError):
            self.service_1.with_user(self.plain_user).unlink()
        with self.assertRaises(AccessError):
            with self.cr.savepoint():
                self.Service.with_user(self.plain_user).create({
                    'name': 'Blocked',
                    'business_id': self.business_1.id,
                    'duration': 30,
                })
        # Reader of business_1 sees nothing of business_2 (isolation).
        with self.assertRaises(AccessError):
            self.service_2.with_user(self.plain_user).read(['name'])
        self.assertFalse(self.Category.with_user(self.plain_user).search(
            [('id', '=', self.category_2.id)]))

    def test_reader_multi_business_isolation(self):
        with self.assertRaises(AccessError):
            self.service_2.with_user(self.plain_user).read(['name'])
        self.business_2.write({'user_user_ids': [(4, self.plain_user.id)]})
        self.assertEqual(
            self.service_2.with_user(self.plain_user).name, 'Consultation')

    def test_manager_access_after_reader_assignment_changes(self):
        self.business_1.write({'user_user_ids': [(4, self.plain_user.id)]})
        service = self.service_1.with_user(self.manager_1)
        service.write({'price': 599.0})
        self.assertEqual(service.price, 599.0)
        self.business_1.write(
            {'user_user_ids': [(3, self.plain_user.id)]})
        service.write({'price': 649.0})
        self.assertEqual(service.price, 649.0)

    # --- unlink policy (Step 9B: category is archive-only for managers) --
    def test_category_unlink_denied_for_manager(self):
        with self.assertRaises(AccessError):
            self.category_2.with_user(self.manager_1).unlink()
        own = self.Category.with_user(self.manager_1).create({
            'name': 'Disposable Category',
            'business_id': self.business_1.id,
        })
        with self.assertRaises(AccessError):
            own.with_user(self.manager_1).unlink()
        self.assertTrue(self.Category.search([('id', '=', own.id)]))
        # Archive/restore remains available to the manager.
        own.with_user(self.manager_1).write({'active': False})
        self.assertFalse(self.Category.search([('id', '=', own.id)]))
        own.with_user(self.manager_1).write({'active': True})
        self.assertEqual(
            self.Category.search([('id', '=', own.id)]), own)

    def test_admin_can_unlink_category(self):
        category = self.Category.create({
            'name': 'Admin Disposable Category',
            'business_id': self.business_1.id,
        })
        admin = self.env.ref('base.user_admin')
        category.with_user(admin).unlink()
        self.assertFalse(
            self.Category.search([('id', '=', category.id)]))

    def test_service_unlink_denied_for_manager(self):
        # Step 8B: managers are archive-only for services (own and other).
        with self.assertRaises(AccessError):
            self.service_2.with_user(self.manager_1).unlink()
        own = self.Service.with_user(self.manager_1).create({
            'name': 'Protected Service',
            'business_id': self.business_1.id,
            'duration': 30,
        })
        with self.assertRaises(AccessError):
            own.with_user(self.manager_1).unlink()
        self.assertTrue(self.Service.search([('id', '=', own.id)]))
        # Create/read/write still intact for the manager.
        own.with_user(self.manager_1).write({'price': 1})
        self.assertEqual(own.price, 1)

    def test_manager_can_archive_and_restore_service(self):
        service = self.service_1.with_user(self.manager_1)
        service.write({'active': False})
        self.assertFalse(self.Service.with_user(self.manager_1).search(
            [('id', '=', self.service_1.id)]))
        service.write({'active': True})
        self.assertEqual(
            self.Service.with_user(self.manager_1).search(
                [('id', '=', self.service_1.id)]),
            self.service_1)

    def test_admin_can_unlink_service(self):
        own = self.Service.create({
            'name': 'Admin Disposable Service',
            'business_id': self.business_1.id,
            'duration': 30,
        })
        admin = self.env.ref('base.user_admin')
        own.with_user(admin).unlink()
        self.assertFalse(self.Service.search([('id', '=', own.id)]))

    def test_manager_archive_visibility(self):
        self.service_1.write({'active': False})
        # Normal active_test behaviour hides it from the manager too.
        self.assertFalse(self.Service.with_user(self.manager_1).search(
            [('id', '=', self.service_1.id)]))
        self.assertEqual(
            self.Service.with_user(self.manager_1).with_context(
                active_test=False).search([('id', '=', self.service_1.id)]),
            self.service_1)

    # --- access: admin & multi-business manager -------------------------
    def test_admin_access_all_catalogues(self):
        admin = self.env.ref('base.user_admin')
        self.assertIn(
            self.service_2.id,
            self.Service.with_user(admin).search([]).ids)
        self.assertIn(
            self.category_2.id,
            self.Category.with_user(admin).search([]).ids)

    def test_multi_business_manager_access(self):
        self.business_2.write({'manager_user_ids': [(4, self.manager_1.id)]})
        found = self.Service.with_user(self.manager_1).search([])
        self.assertEqual(set(found.ids), {self.service_1.id, self.service_2.id})

    # --- archive behaviour ----------------------------------------------
    def test_service_archive_behaviour(self):
        self.service_1.write({'active': False})
        active_found = self.Service.search([('id', '=', self.service_1.id)])
        self.assertFalse(active_found)
        archived_found = self.Service.with_context(
            active_test=False).search([('id', '=', self.service_1.id)])
        self.assertEqual(archived_found, self.service_1)

    def test_category_archive_behaviour(self):
        self.category_1.write({'active': False})
        self.assertFalse(
            self.Category.search([('id', '=', self.category_1.id)]))
        self.assertEqual(
            self.Category.with_context(active_test=False).search(
                [('id', '=', self.category_1.id)]),
            self.category_1)

    # --- cross-company consistency --------------------------------------
    def test_category_from_other_company_business_rejected(self):
        # Category + business in another company: a main-company
        # service must reject the foreign category (business mismatch).
        other_company = self.env['res.company'].create({'name': 'Svc Other Co'})
        foreign_business = self.Business.create({
            'name': 'Foreign Business',
            'company_id': other_company.id,
        })
        foreign_category = self.Category.create({
            'name': 'Foreign Category',
            'business_id': foreign_business.id,
        })
        with self.assertRaises(ValidationError):
            self.service_1.write({'category_id': foreign_category.id})
        # The same pair is valid inside the foreign business itself.
        foreign_service = self.Service.create({
            'name': 'Foreign Service',
            'business_id': foreign_business.id,
            'category_id': foreign_category.id,
            'duration': 30,
        })
        self.assertEqual(foreign_service.company_id, other_company)
