# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import date

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, ValidationError
from odoo.models import get_public_method
from odoo.tests.common import TransactionCase, new_test_user


class TestAppointmentBooking(TransactionCase):
    """Booking data foundation (Step 9B)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Business = cls.env['appointment.business']
        cls.Service = cls.env['appointment.service']
        cls.Staff = cls.env['appointment.staff']
        cls.Booking = cls.env['appointment.booking']
        cls.Partner = cls.env['res.partner']

        cls.manager_1 = new_test_user(
            cls.env, login='book_manager_1',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.manager_2 = new_test_user(
            cls.env, login='book_manager_2',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.reader = new_test_user(
            cls.env, login='book_reader',
            groups='knk_appointment_booking.group_appointment_user')
        cls.admin = cls.env.ref('base.user_admin')

        cls.business_1 = cls.Business.create({
            'name': 'Booking Business One',
            'manager_user_ids': [(6, 0, [cls.manager_1.id])],
            'user_user_ids': [(6, 0, [cls.reader.id])],
            'timezone': 'Asia/Kolkata',
        })
        cls.business_2 = cls.Business.create({
            'name': 'Booking Business Two',
            'manager_user_ids': [(6, 0, [cls.manager_2.id])],
            'timezone': 'UTC',
        })
        cls.service_1 = cls.Service.create({
            'name': 'Consultation',
            'business_id': cls.business_1.id,
            'duration': 45,
            'price': 500.0,
        })
        cls.service_1b = cls.Service.create({
            'name': 'Follow Up',
            'business_id': cls.business_1.id,
            'duration': 30,
            'price': 250.0,
        })
        cls.service_2 = cls.Service.create({
            'name': 'Other Business Service',
            'business_id': cls.business_2.id,
            'duration': 60,
            'price': 900.0,
        })
        cls.staff_1 = cls.Staff.create({
            'name': 'Priya',
            'business_id': cls.business_1.id,
            # Q5: the reader user is this staff member's login.
            'user_id': cls.reader.id,
        })
        cls.staff_1b = cls.Staff.create({
            'name': 'Rahul',
            'business_id': cls.business_1.id,
        })
        cls.staff_2 = cls.Staff.create({
            'name': 'Neha',
            'business_id': cls.business_2.id,
        })
        cls.service_1.write({'staff_ids': [(6, 0, [cls.staff_1.id])]})
        cls.service_2.write({'staff_ids': [(6, 0, [cls.staff_2.id])]})

        cls.customer = cls.Partner.create({
            'name': 'Asha Verma',
            'phone': '+91 90000 00001',
            'email': 'asha@example.com',
        })
        cls.booking_1 = cls.Booking.create(
            cls._booking_vals(business=cls.business_1,
                              service=cls.service_1, staff=cls.staff_1))
        cls.booking_2 = cls.Booking.create(
            cls._booking_vals(business=cls.business_2,
                              service=cls.service_2, staff=cls.staff_2,
                              start='2026-12-16 10:00:00',
                              end='2026-12-16 11:00:00'))

    @classmethod
    def _booking_vals(cls, business=None, service=None, staff=None,
                      start='2026-12-15 09:00:00',
                      end='2026-12-15 09:45:00', **overrides):
        vals = {
            'business_id': (business or cls.business_1).id,
            'service_id': (service or cls.service_1).id,
            'staff_id': (staff or cls.staff_1).id,
            'customer_id': cls.customer.id,
            'start_datetime': start,
            'end_datetime': end,
        }
        vals.update(overrides)
        return vals

    # --- creation, defaults and snapshots -------------------------------
    def test_booking_creation_defaults_and_snapshots(self):
        booking = self.booking_1
        self.assertEqual(booking.booking_status, 'draft')
        self.assertEqual(booking.payment_status, 'unpaid')
        self.assertEqual(booking.booking_source, 'odoo')
        self.assertTrue(booking.name.startswith('APT'))
        self.assertEqual(len(booking.name), 8)
        self.assertEqual(booking.company_id, self.business_1.company_id)
        self.assertEqual(booking.appointment_date, date(2026, 12, 15))
        self.assertEqual(booking.booking_timezone, 'Asia/Kolkata')
        self.assertEqual(booking.duration, 45)
        self.assertEqual(booking.service_price, 500.0)
        self.assertEqual(booking.total_amount, 500.0)
        self.assertEqual(booking.currency_id, self.business_1.currency_id)
        self.assertEqual(booking.service_name, 'Consultation')
        self.assertEqual(booking.staff_name, 'Priya')
        self.assertEqual(booking.customer_name, 'Asha Verma')
        self.assertEqual(booking.customer_phone, '+91 90000 00001')
        self.assertEqual(booking.customer_email, 'asha@example.com')

    # --- write protection (Step 9B-B) -----------------------------------
    def _other_currency(self):
        currency = self.env['res.currency'].with_context(
            active_test=False).search(
                [('id', '!=', self.business_1.currency_id.id)], limit=1)
        if not currency:
            self.skipTest('No alternative currency available')
        return currency

    def test_manager_cannot_modify_protected_fields(self):
        other_currency = self._other_currency()
        samples = {
            'service_name': 'Forged Service',
            'staff_name': 'Forged Staff',
            'customer_name': 'Forged Customer',
            'customer_phone': '+91 00000 00000',
            'customer_email': 'forged@example.com',
            'duration': 999,
            'service_price': 9999.0,
            'discount': 123.0,
            'tax_amount': 45.0,
            'currency_id': other_currency.id,
            'booking_timezone': 'UTC',
            'appointment_date': date(2030, 1, 1),
            'booking_status': 'completed',
            'payment_status': 'paid',
        }
        booking = self.booking_1
        before = {name: booking[name] for name in samples}
        for name, value in samples.items():
            with self.assertRaises(AccessError, msg=name):
                booking.with_user(self.manager_1).write({name: value})
            self.assertEqual(booking[name], before[name], msg=name)

    def test_manager_noop_protected_writes_allowed(self):
        booking = self.booking_1
        booking.with_user(self.manager_1).write({
            'service_name': booking.service_name,
            'staff_name': booking.staff_name,
            'customer_name': booking.customer_name,
            'customer_phone': booking.customer_phone,
            'customer_email': booking.customer_email,
            'duration': booking.duration,
            'service_price': booking.service_price,
            'discount': booking.discount,
            'tax_amount': booking.tax_amount,
            'total_amount': booking.total_amount,
            'currency_id': booking.currency_id.id,
            'booking_timezone': booking.booking_timezone,
            'appointment_date': booking.appointment_date,
            'booking_status': booking.booking_status,
            'payment_status': booking.payment_status,
        })
        self.assertEqual(booking.service_name, 'Consultation')
        self.assertEqual(booking.booking_status, 'draft')
        self.assertEqual(booking.payment_status, 'unpaid')

    def test_manager_cannot_change_status_or_payment_status(self):
        booking = self.booking_1
        for name, value in (('booking_status', 'completed'),
                            ('booking_status', 'bogus'),
                            ('payment_status', 'paid'),
                            ('payment_status', 'bogus')):
            with self.assertRaises(AccessError, msg=(name, value)):
                booking.with_user(self.manager_1).write({name: value})
        self.assertEqual(booking.booking_status, 'draft')
        self.assertEqual(booking.payment_status, 'unpaid')

    def test_admin_can_change_protected_fields(self):
        booking = self.Booking.create(self._booking_vals(
            start='2026-12-15 20:00:00', end='2026-12-15 20:45:00'))
        booking.with_user(self.admin).write({
            'service_name': 'Admin Snapshot',
            'duration': 90,
            'service_price': 600.0,
            'discount': 10.0,
            'tax_amount': 5.0,
        })
        self.assertEqual(booking.service_name, 'Admin Snapshot')
        self.assertEqual(booking.duration, 90)
        self.assertEqual(booking.service_price, 600.0)
        self.assertEqual(booking.total_amount, 595.0)
        self.assertEqual(booking.booking_timezone, 'Asia/Kolkata')
        self.assertEqual(booking.booking_status, 'draft')
        self.assertEqual(booking.payment_status, 'unpaid')
        with self.assertRaises(AccessError):
            booking.with_user(self.admin).write({'booking_status': 'confirmed'})
        with self.assertRaises(AccessError):
            booking.with_user(self.admin).write({'booking_timezone': 'UTC'})

    def test_admin_cannot_change_payment_status_through_generic_write(self):
        # Payment status is protected even for System Administrators
        # (PRD §9.3). Only a future dedicated, controlled payment transition
        # may change it.
        booking = self.Booking.create(self._booking_vals(
            start='2026-12-15 20:00:00', end='2026-12-15 20:45:00'))
        for value in ('paid', 'pending', 'failed'):
            with self.assertRaises(AccessError, msg=value):
                booking.with_user(self.admin).write(
                    {'payment_status': value})
        self.assertEqual(booking.payment_status, 'unpaid')

    def test_admin_cannot_change_payment_status_through_write_internal(self):
        # _write_internal also cannot bypass payment-status protection
        # (PRD §9.3).
        booking = self.Booking.create(self._booking_vals(
            start='2026-12-15 20:00:00', end='2026-12-15 20:45:00'))
        with self.assertRaises(AccessError):
            booking.with_user(self.admin)._write_internal(
                {'payment_status': 'paid'})
        self.assertEqual(booking.payment_status, 'unpaid')

    def test_internal_write_hook_cannot_bypass_reservation_invariants(self):
        booking = self.Booking.create(self._booking_vals(
            start='2026-12-15 21:00:00', end='2026-12-15 21:45:00'))
        with self.assertRaises(AccessError):
            booking.with_user(self.manager_1)._write_internal({
                'booking_status': 'confirmed',
                'payment_status': 'paid',
            })
        self.assertEqual(booking.booking_status, 'draft')
        with self.assertRaises(AccessError):
            booking.with_user(self.manager_1)._write_internal({
                'payment_status': 'paid',
            })
        self.assertEqual(booking.payment_status, 'unpaid')

    def test_manager_cannot_forge_snapshots_on_create(self):
        other_currency = self._other_currency()
        booking = self.Booking.with_user(self.manager_1).create(
            self._booking_vals(
                start='2026-12-15 09:00:00',
                end='2026-12-15 09:45:00',
                service_name='Forged Service',
                staff_name='Forged Staff',
                customer_name='Forged Customer',
                customer_phone='+91 00000 00000',
                customer_email='forged@example.com',
                duration=999,
                service_price=9999.0,
                currency_id=other_currency.id,
                booking_timezone='UTC',
                appointment_date=date(2030, 1, 1),
                discount=10.0,
                tax_amount=5.0,
                booking_status='completed',
                payment_status='paid',
            ))
        self.assertEqual(booking.service_name, 'Consultation')
        self.assertEqual(booking.staff_name, 'Priya')
        self.assertEqual(booking.customer_name, 'Asha Verma')
        self.assertEqual(booking.customer_phone, '+91 90000 00001')
        self.assertEqual(booking.customer_email, 'asha@example.com')
        self.assertEqual(booking.duration, 45)
        self.assertEqual(booking.service_price, 500.0)
        self.assertEqual(booking.currency_id, self.business_1.currency_id)
        self.assertEqual(booking.booking_timezone, 'Asia/Kolkata')
        self.assertEqual(booking.appointment_date, date(2026, 12, 15))
        # Discount and tax are financial inputs, not derived snapshots.
        self.assertEqual(booking.discount, 10.0)
        self.assertEqual(booking.tax_amount, 5.0)
        self.assertEqual(booking.total_amount, 495.0)
        # Initial lifecycle states are never caller-forged for managers.
        self.assertEqual(booking.booking_status, 'draft')
        self.assertEqual(booking.payment_status, 'unpaid')

    def test_admin_cannot_create_blocking_booking_through_generic_orm(self):
        with self.assertRaises(ValidationError):
            with self.cr.savepoint():
                self.Booking.with_user(self.admin).create(self._booking_vals(
                    booking_status='confirmed',
                    payment_status='pending',
                ))

    def test_generic_write_cannot_move_or_promote_booking(self):
        booking = self.Booking.create(self._booking_vals(
            start='2026-12-15 22:00:00', end='2026-12-15 22:45:00'))
        original_start = booking.start_datetime
        with self.assertRaises(AccessError):
            booking.with_user(self.admin).write({
                'start_datetime': '2026-12-15 23:00:00',
                'end_datetime': '2026-12-15 23:45:00',
            })
        with self.assertRaises(AccessError):
            booking.with_user(self.admin).write({'booking_status': 'confirmed'})
        self.assertEqual(booking.start_datetime, original_start)
        self.assertEqual(booking.booking_status, 'draft')

    def test_atomic_entry_points_are_not_public_rpc_methods(self):
        for method_name in ('_reserve_atomic', '_reschedule_atomic'):
            with self.assertRaises(AccessError):
                get_public_method(self.Booking, method_name)

    def test_admin_can_supply_explicit_snapshots_on_create(self):
        booking = self.Booking.create(self._booking_vals(
            service_name='Historical Service',
            staff_name='Historical Staff',
            customer_name='Historical Customer',
            customer_phone='+91 11111 11111',
            customer_email='historical@example.com',
            duration=90,
            service_price=750.0,
            discount=25.0,
            tax_amount=12.5,
        ))
        self.assertEqual(booking.service_name, 'Historical Service')
        self.assertEqual(booking.staff_name, 'Historical Staff')
        self.assertEqual(booking.customer_name, 'Historical Customer')
        self.assertEqual(booking.customer_phone, '+91 11111 11111')
        self.assertEqual(booking.customer_email, 'historical@example.com')
        self.assertEqual(booking.duration, 90)
        self.assertEqual(booking.service_price, 750.0)
        self.assertEqual(booking.total_amount, 737.5)

    def test_required_fields(self):
        cases = ['business_id', 'service_id', 'staff_id', 'customer_id',
                 'start_datetime', 'end_datetime']
        for field_name in cases:
            vals = self._booking_vals()
            vals.pop(field_name)
            with self.assertRaises(IntegrityError, msg=field_name):
                with self.cr.savepoint():
                    self.Booking.create(vals)

    def test_appointment_date_is_derived_from_start(self):
        # 20:00 UTC is the next day in Asia/Kolkata (01:30).
        vals = self._booking_vals(start='2026-12-15 20:00:00',
                                  end='2026-12-15 20:45:00')
        booking = self.Booking.create(vals)
        self.assertEqual(booking.appointment_date, date(2026, 12, 16))

    def test_booking_reference_is_unique(self):
        second = self.Booking.create(self._booking_vals(
            start='2026-12-15 11:00:00', end='2026-12-15 11:45:00'))
        self.assertNotEqual(second.name, self.booking_1.name)
        with self.assertRaises(IntegrityError):
            with self.cr.savepoint():
                self.Booking.create(self._booking_vals(
                    name=self.booking_1.name,
                    start='2026-12-15 12:00:00',
                    end='2026-12-15 12:45:00'))

    # --- relationship consistency ---------------------------------------
    def test_service_must_belong_to_booking_business(self):
        with self.assertRaises(ValidationError):
            self.Booking.create(self._booking_vals(
                service=self.service_2, staff=self.staff_2))

    def test_staff_must_belong_to_booking_business(self):
        with self.assertRaises(ValidationError):
            self.Booking.create(self._booking_vals(staff=self.staff_2))

    def test_staff_must_be_assigned_to_service(self):
        with self.assertRaises(ValidationError):
            self.Booking.create(self._booking_vals(staff=self.staff_1b))

    def test_customer_is_res_partner(self):
        self.assertEqual(self.booking_1.customer_id, self.customer)
        self.assertIsInstance(self.booking_1.customer_id, type(self.customer))

    # --- date/time validation -------------------------------------------
    def test_end_must_be_after_start(self):
        with self.assertRaises(ValidationError):
            self.Booking.create(self._booking_vals(
                start='2026-12-15 10:00:00', end='2026-12-15 09:00:00'))

    def test_appointment_date_must_match_start(self):
        with self.assertRaises(ValidationError):
            self.Booking.create(self._booking_vals(
                appointment_date=date(2026, 12, 20)))

    def test_invalid_booking_timezone_rejected(self):
        with self.assertRaises(ValidationError):
            self.Booking.create(self._booking_vals(
                booking_timezone='Not/AZone'))

    # --- historical snapshots -------------------------------------------
    def test_snapshots_do_not_change_when_related_records_change(self):
        booking = self.Booking.create(self._booking_vals(
            start='2026-12-15 13:00:00', end='2026-12-15 13:45:00'))
        self.service_1.write({
            'name': 'Renamed Service',
            'price': 999.0,
            'duration': 15,
        })
        self.staff_1.write({'name': 'Renamed Staff'})
        self.customer.write({
            'name': 'Renamed Customer',
            'phone': '+91 90000 99999',
            'email': 'renamed@example.com',
        })
        self.business_1.write({'timezone': 'UTC'})
        self.assertEqual(booking.service_name, 'Consultation')
        self.assertEqual(booking.service_price, 500.0)
        self.assertEqual(booking.duration, 45)
        self.assertEqual(booking.booking_timezone, 'Asia/Kolkata')
        self.assertEqual(booking.staff_name, 'Priya')
        self.assertEqual(booking.customer_name, 'Asha Verma')
        self.assertEqual(booking.customer_phone, '+91 90000 00001')
        self.assertEqual(booking.customer_email, 'asha@example.com')

    # --- financial fields -----------------------------------------------
    def test_total_amount_computation(self):
        booking = self.Booking.create(self._booking_vals(
            discount=50.0, tax_amount=25.0,
            start='2026-12-15 14:00:00', end='2026-12-15 14:45:00'))
        self.assertEqual(booking.total_amount, 475.0)

    def test_negative_amounts_rejected(self):
        for field_name in ('service_price', 'discount', 'tax_amount'):
            with self.assertRaises(ValidationError, msg=field_name):
                self.Booking.create(self._booking_vals(**{field_name: -1.0}))

    def test_currency_snapshot_from_business(self):
        # The service currency defaults to the business currency (PRD §4.3);
        # the booking snapshots that business currency.
        self.assertEqual(self.booking_1.currency_id,
                         self.business_1.currency_id)
        self.assertEqual(self.booking_1.currency_id,
                         self.service_1.currency_id)

    def test_booking_currency_must_match_business_currency(self):
        other_currency = self._other_currency()
        with self.assertRaises(ValidationError):
            self.Booking.create(self._booking_vals(
                currency_id=other_currency.id))

    def test_service_currency_must_match_business_currency(self):
        other_currency = self._other_currency()
        service = self.Service.create({
            'name': 'Other Currency Service',
            'business_id': self.business_1.id,
            'duration': 30,
            'price': 100.0,
            'currency_id': other_currency.id,
        })
        service.write({'staff_ids': [(6, 0, [self.staff_1.id])]})
        with self.assertRaises(ValidationError):
            self.Booking.create(self._booking_vals(service=service))

    def test_manager_cannot_change_historical_amounts(self):
        for name, value in (('service_price', 1.0), ('discount', 1.0),
                            ('tax_amount', 1.0), ('total_amount', 1.0)):
            with self.assertRaises(AccessError, msg=name):
                self.booking_1.with_user(self.manager_1).write(
                    {name: value})
        self.assertEqual(self.booking_1.service_price, 500.0)
        self.assertEqual(self.booking_1.total_amount, 500.0)

    def test_booking_source_values(self):
        booking = self.Booking.create(self._booking_vals(
            booking_source='ios',
            start='2026-12-15 15:00:00', end='2026-12-15 15:45:00'))
        self.assertEqual(booking.booking_source, 'ios')

    # --- security: manager ----------------------------------------------
    def test_manager_can_create_and_write_own_booking(self):
        booking = self.Booking.with_user(self.manager_1).create(
            self._booking_vals(start='2026-12-15 16:00:00',
                               end='2026-12-15 16:45:00'))
        self.assertEqual(booking.business_id, self.business_1)
        booking.with_user(self.manager_1).write(
            {'customer_notes': 'Call before arrival'})
        self.assertEqual(booking.customer_notes, 'Call before arrival')

    def test_manager_cannot_create_booking_for_other_business(self):
        vals = self._booking_vals(
            business=self.business_2, service=self.service_2,
            staff=self.staff_2, start='2026-12-16 12:00:00',
            end='2026-12-16 13:00:00')
        with self.assertRaises(AccessError):
            with self.cr.savepoint():
                self.Booking.with_user(self.manager_1).create(vals)

    def test_manager_cannot_read_other_business_booking(self):
        with self.assertRaises(AccessError):
            self.booking_2.with_user(self.manager_1).read(['name'])
        self.assertNotIn(
            self.booking_2, self.Booking.with_user(self.manager_1).search([]))

    def test_manager_cannot_write_or_move_other_business_booking(self):
        with self.assertRaises(AccessError):
            self.booking_2.with_user(self.manager_1).write(
                {'customer_notes': 'Intrusion'})
        with self.assertRaises(AccessError):
            self.booking_1.with_user(self.manager_1).write(
                {'business_id': self.business_2.id})

    def test_manager_cannot_unlink_booking(self):
        own = self.Booking.with_user(self.manager_1).create(
            self._booking_vals(start='2026-12-15 17:00:00',
                               end='2026-12-15 17:45:00'))
        with self.assertRaises(AccessError):
            own.with_user(self.manager_1).unlink()
        self.assertTrue(self.Booking.search([('id', '=', own.id)]))

    # --- security: reader -----------------------------------------------
    def test_reader_can_read_assigned_booking_only(self):
        self.assertEqual(
            self.booking_1.with_user(self.reader).name, self.booking_1.name)
        with self.assertRaises(AccessError):
            self.booking_2.with_user(self.reader).read(['name'])

    def test_reader_is_read_only(self):
        with self.assertRaises(AccessError):
            with self.cr.savepoint():
                self.Booking.with_user(self.reader).create(
                    self._booking_vals(start='2026-12-15 18:00:00',
                                       end='2026-12-15 18:45:00'))
        with self.assertRaises(AccessError):
            self.booking_1.with_user(self.reader).write(
                {'customer_notes': 'No'})
        with self.assertRaises(AccessError):
            self.booking_1.with_user(self.reader).unlink()

    # --- security: admin ------------------------------------------------
    def test_admin_can_access_all_bookings(self):
        found = self.Booking.with_user(self.admin).search(
            [('id', 'in', (self.booking_1 + self.booking_2).ids)])
        self.assertEqual(found, self.booking_1 + self.booking_2)

    def test_admin_can_unlink_booking(self):
        booking = self.Booking.create(self._booking_vals(
            start='2026-12-15 19:00:00', end='2026-12-15 19:45:00'))
        booking.with_user(self.admin).unlink()
        self.assertFalse(self.Booking.search([('id', '=', booking.id)]))

    # --- Group B: payment configuration -----------------------------------
    def test_business_payment_defaults(self):
        # Pay at Business enabled by default; Online Payment disabled by
        # default (PRD §9.5, Group B).
        self.assertTrue(self.business_1.payment_pay_at_business_enabled)
        self.assertFalse(self.business_1.payment_online_enabled)

    def test_booking_payment_option_defaults_to_null(self):
        # New bookings have NULL payment_option until an option is selected.
        booking = self.Booking.create(self._booking_vals(
            start='2026-12-15 10:00:00', end='2026-12-15 10:45:00'))
        self.assertFalse(booking.payment_option)

    def test_booking_payment_option_is_protected_after_creation(self):
        # payment_option is a snapshot and cannot be changed through write.
        booking = self.Booking.create(self._booking_vals(
            start='2026-12-15 10:00:00', end='2026-12-15 10:45:00'))
        with self.assertRaises(AccessError):
            booking.with_user(self.manager_1).write(
                {'payment_option': 'online'})
        self.assertFalse(booking.payment_option)

    # --- Group B: pending_payment hold expiry -----------------------------
    def test_pending_payment_blocks_availability_while_hold_valid(self):
        from odoo.fields import Datetime
        now_naive = Datetime.to_datetime(Datetime.now())
        future_hold = now_naive + __import__('datetime').timedelta(minutes=10)
        # pending_payment with a valid hold blocks availability.
        self.assertTrue(
            self.env['appointment.availability']._status_blocks(
                'pending_payment', future_hold, now_naive))

    def test_pending_payment_expired_hold_releases_availability(self):
        from odoo.fields import Datetime
        now_naive = Datetime.to_datetime(Datetime.now())
        past_hold = now_naive - __import__('datetime').timedelta(minutes=10)
        # pending_payment with an expired hold does not block availability.
        self.assertFalse(
            self.env['appointment.availability']._status_blocks(
                'pending_payment', past_hold, now_naive))

    def test_pending_confirmation_hold_expiry_unchanged(self):
        from odoo.fields import Datetime
        now_naive = Datetime.to_datetime(Datetime.now())
        past_hold = now_naive - __import__('datetime').timedelta(minutes=10)
        # Existing pending_confirmation expiry behavior is preserved.
        self.assertFalse(
            self.env['appointment.availability']._status_blocks(
                'pending_confirmation', past_hold, now_naive))

    # --- Group B: payment hold setting ------------------------------------
    def test_payment_hold_minutes_default_is_ten(self):
        # Default payment hold is 10 minutes (PRD §9.6).
        settings = self.env['res.config.settings'].create({})
        self.assertEqual(settings.payment_hold_minutes, 10)

    def test_payment_hold_minutes_validation(self):
        # Payment hold must be between 1 and 10080 minutes.
        settings = self.env['res.config.settings'].create({})
        with self.assertRaises(__import__('odoo.exceptions', fromlist=['ValidationError']).ValidationError):
            settings.payment_hold_minutes = 0
            settings._check_payment_hold_minutes()
        with self.assertRaises(__import__('odoo.exceptions', fromlist=['ValidationError']).ValidationError):
            settings.payment_hold_minutes = 10081
            settings._check_payment_hold_minutes()

    # --- Group B: booking status validation ---------------------------------
    def test_pending_payment_is_valid_booking_status(self):
        # pending_payment is a recognized booking status (PRD §9.6).
        selection = self.Booking._fields['booking_status'].selection
        status_values = [value for value, _label in selection]
        self.assertIn('pending_payment', status_values)

    def test_admin_create_cannot_inject_payment_option(self):
        # payment_option is a server-controlled snapshot; generic admin
        # ORM creation cannot inject it (PRD §9.3). Generic creation
        # defaults to NULL; the future dedicated payment creation flow
        # (Group E) sets it through a controlled transition.
        booking = self.Booking.with_user(self.admin).create(
            self._booking_vals(
                start='2026-12-15 11:00:00',
                end='2026-12-15 11:45:00',
                payment_option='online',
            ))
        self.assertFalse(booking.payment_option)

    def test_paid_confirmed_fields_protected_from_write(self):
        # paid_confirmed_by_id and paid_confirmed_at are Mark as Paid
        # audit fields; generic write and _write_internal cannot change
        # them, even for System Administrators (PRD §9.3).
        booking = self.Booking.create(self._booking_vals(
            start='2026-12-15 12:00:00', end='2026-12-15 12:45:00'))
        for field_name in ('paid_confirmed_by_id', 'paid_confirmed_at'):
            # Manager write rejected.
            with self.assertRaises(AccessError, msg=field_name):
                booking.with_user(self.manager_1).write(
                    {field_name: self.manager_1.id
                     if field_name == 'paid_confirmed_by_id'
                     else '2026-12-15 13:00:00'})
            # Admin write rejected.
            with self.assertRaises(AccessError, msg=field_name):
                booking.with_user(self.admin).write(
                    {field_name: self.manager_1.id
                     if field_name == 'paid_confirmed_by_id'
                     else '2026-12-15 13:00:00'})
            # Manager _write_internal rejected.
            with self.assertRaises(AccessError, msg=field_name):
                booking.with_user(self.manager_1)._write_internal(
                    {field_name: self.manager_1.id
                     if field_name == 'paid_confirmed_by_id'
                     else '2026-12-15 13:00:00'})
        self.assertFalse(booking.paid_confirmed_by_id)
        self.assertFalse(booking.paid_confirmed_at)

    def test_businesses_have_independent_payment_configuration(self):
        # Each business has independent payment configuration; no shared
        # platform setting (PRD §9.5, Group B).
        self.business_2.write({
            'payment_pay_at_business_enabled': False,
            'payment_online_enabled': True,
        })
        self.business_1.invalidate_recordset(
            ['payment_pay_at_business_enabled', 'payment_online_enabled'])
        self.business_2.invalidate_recordset(
            ['payment_pay_at_business_enabled', 'payment_online_enabled'])
        # business_1 keeps defaults; business_2 has overridden values.
        self.assertTrue(self.business_1.payment_pay_at_business_enabled)
        self.assertFalse(self.business_1.payment_online_enabled)
        self.assertFalse(self.business_2.payment_pay_at_business_enabled)
        self.assertTrue(self.business_2.payment_online_enabled)

    def test_generic_write_cannot_cancel_pending_payment_even_for_admin(self):
        booking = self.Booking.create(self._booking_vals(
            start='2026-12-15 23:00:00', end='2026-12-15 23:45:00'))
        self.env.cr.execute(
            "UPDATE appointment_booking SET booking_status = 'pending_payment', "
            "payment_status = 'pending' WHERE id = %s", [booking.id])
        booking.invalidate_recordset()
        for user in (self.admin, self.manager_1):
            with self.assertRaises(AccessError, msg=user.login):
                booking.with_user(user).write({
                    'booking_status': 'cancelled',
                    'cancellation_reason': 'Generic write',
                })
            booking.invalidate_recordset()
            self.assertEqual(booking.booking_status, 'pending_payment')
            self.assertEqual(booking.payment_status, 'pending')

    def test_pending_payment_null_hold_blocks_availability(self):
        # pending_payment with NULL hold_expires_at blocks availability
        # (fail-closed) until a hold is set (PRD §9.6).
        now_naive = __import__('odoo.fields', fromlist=['Datetime']).Datetime.to_datetime(
            __import__('odoo.fields', fromlist=['Datetime']).Datetime.now())
        self.assertTrue(
            self.env['appointment.availability']._status_blocks(
                'pending_payment', None, now_naive))
