# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Tests for WP2-E-5 Group C: Pay at Business / Mark as Paid.

Covers the controlled Mark as Paid transition, authorization, eligibility,
idempotency, audit fields, generic ORM bypass protection and business
isolation (PRD §9.3, API §7.7).
"""

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.models import get_public_method
from odoo.tests.common import TransactionCase, new_test_user

from ..models.appointment_booking import MarkAsPaidNotAllowed


class TestMarkAsPaid(TransactionCase):
    """Mark as Paid controlled transition (Group C)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Booking = cls.env['appointment.booking']
        cls.Partner = cls.env['res.partner']
        cls.manager_1 = new_test_user(
            cls.env, login='mark_paid_owner',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.manager_1b = new_test_user(
            cls.env, login='mark_paid_manager',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.manager_2 = new_test_user(
            cls.env, login='mark_paid_other_owner',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.staff_reader = new_test_user(
            cls.env, login='mark_paid_staff',
            groups='knk_appointment_booking.group_appointment_user')
        cls.portal = new_test_user(
            cls.env, login='mark_paid_customer', groups='base.group_portal')
        cls.admin = cls.env.ref('base.user_admin')

        cls.business_1 = cls.env['appointment.business'].create({
            'name': 'Mark Paid Business One',
            'manager_user_ids': [(6, 0, [
                cls.manager_1.id, cls.manager_1b.id])],
            'user_user_ids': [(6, 0, [cls.staff_reader.id])],
            'timezone': 'UTC',
        })
        cls.business_2 = cls.env['appointment.business'].create({
            'name': 'Mark Paid Business Two',
            'manager_user_ids': [(6, 0, [cls.manager_2.id])],
            'timezone': 'UTC',
        })
        cls.service_1 = cls.env['appointment.service'].create({
            'name': 'Mark Paid Service One',
            'business_id': cls.business_1.id,
            'duration': 30,
            'price': 100.0,
        })
        cls.service_2 = cls.env['appointment.service'].create({
            'name': 'Mark Paid Service Two',
            'business_id': cls.business_2.id,
            'duration': 30,
            'price': 100.0,
        })
        cls.staff_1 = cls.env['appointment.staff'].create({
            'name': 'Mark Paid Staff One',
            'business_id': cls.business_1.id,
        })
        cls.staff_2 = cls.env['appointment.staff'].create({
            'name': 'Mark Paid Staff Two',
            'business_id': cls.business_2.id,
        })
        cls.service_1.write({'staff_ids': [(6, 0, [cls.staff_1.id])]})
        cls.service_2.write({'staff_ids': [(6, 0, [cls.staff_2.id])]})
        cls.customer = cls.Partner.create({'name': 'Mark Paid Customer'})
        cls._slot_counter = 0

    @classmethod
    def _next_slot(cls):
        cls._slot_counter += 1
        hour = 6 + (cls._slot_counter % 15)
        day = 10 + (cls._slot_counter // 15)
        start = '2027-01-%02d %02d:00:00' % (day, hour)
        end = '2027-01-%02d %02d:30:00' % (day, hour)
        return start, end

    def _make_booking(self, business=None, service=None, staff=None,
                      status='completed', option='pay_at_business',
                      pay_status='unpaid', audit_user=None, audit_at=None):
        business = business or self.business_1
        service = service or (self.service_1
                              if business == self.business_1
                              else self.service_2)
        staff = staff or (self.staff_1
                          if business == self.business_1 else self.staff_2)
        start, end = self._next_slot()
        booking = self.Booking.create({
            'business_id': business.id,
            'service_id': service.id,
            'staff_id': staff.id,
            'customer_id': self.customer.id,
            'start_datetime': start,
            'end_datetime': end,
        })
        # Test fixtures bypass the protected lifecycle via SQL, mirroring
        # existing test conventions.
        self.env.cr.execute("""
            UPDATE appointment_booking
               SET booking_status = %s,
                   payment_option = %s,
                   payment_status = %s,
                   paid_confirmed_by_id = %s,
                   paid_confirmed_at = %s
             WHERE id = %s
        """, [
            status, option, pay_status,
            audit_user.id if audit_user else None,
            fields.Datetime.to_string(audit_at) if audit_at else None,
            booking.id,
        ])
        booking.invalidate_recordset()
        return booking

    def _assert_not_allowed(self, booking, user):
        with self.assertRaises(MarkAsPaidNotAllowed) as error:
            booking.with_user(user)._mark_as_paid()
        self.assertEqual(error.exception.code, 'MARK_AS_PAID_NOT_ALLOWED')
        self.assertIn('MARK_AS_PAID_NOT_ALLOWED', str(error.exception))
        booking.invalidate_recordset()
        return booking

    # --- Positive cases ------------------------------------------------
    def test_owner_marks_completed_unpaid_pay_at_business_paid(self):
        booking = self._make_booking()
        before = fields.Datetime.now()
        result = booking.with_user(self.manager_1)._mark_as_paid()
        after = fields.Datetime.now()
        booking.invalidate_recordset()
        self.assertTrue(result)
        self.assertEqual(booking.payment_status, 'paid')
        self.assertEqual(booking.booking_status, 'completed')
        self.assertEqual(booking.paid_confirmed_by_id, self.manager_1)
        self.assertTrue(booking.paid_confirmed_at)
        self.assertGreaterEqual(booking.paid_confirmed_at, before)
        self.assertLessEqual(booking.paid_confirmed_at, after)
        self.assertTrue(booking.message_ids.filtered(
            lambda message: 'Mark as Paid' in (message.body or '')))

    def test_manager_marks_paid_through_same_transition(self):
        booking = self._make_booking()
        result = booking.with_user(self.manager_1b)._mark_as_paid()
        booking.invalidate_recordset()
        self.assertTrue(result)
        self.assertEqual(booking.payment_status, 'paid')
        self.assertEqual(booking.booking_status, 'completed')
        self.assertEqual(booking.paid_confirmed_by_id, self.manager_1b)
        self.assertTrue(booking.paid_confirmed_at)

    def test_system_admin_marks_paid_through_same_transition(self):
        booking = self._make_booking()
        result = booking.with_user(self.admin)._mark_as_paid()
        booking.invalidate_recordset()
        self.assertTrue(result)
        self.assertEqual(booking.payment_status, 'paid')
        self.assertEqual(booking.booking_status, 'completed')
        self.assertEqual(booking.paid_confirmed_by_id, self.admin)
        self.assertTrue(booking.paid_confirmed_at)

    def test_action_wrapper_uses_controlled_transition(self):
        booking = self._make_booking()
        result = booking.with_user(self.manager_1).action_mark_as_paid()
        booking.invalidate_recordset()
        self.assertTrue(result)
        self.assertEqual(booking.payment_status, 'paid')
        self.assertEqual(booking.booking_status, 'completed')
        self.assertEqual(booking.paid_confirmed_by_id, self.manager_1)

    def test_repeat_mark_as_paid_is_idempotent_and_preserves_audit(self):
        booking = self._make_booking()
        booking.with_user(self.manager_1)._mark_as_paid()
        booking.invalidate_recordset()
        original_at = booking.paid_confirmed_at
        original_by = booking.paid_confirmed_by_id
        notes_before = len(booking.message_ids)
        result = booking.with_user(self.admin)._mark_as_paid()
        booking.invalidate_recordset()
        self.assertTrue(result)
        self.assertEqual(booking.payment_status, 'paid')
        self.assertEqual(booking.booking_status, 'completed')
        self.assertEqual(booking.paid_confirmed_by_id, original_by)
        self.assertEqual(booking.paid_confirmed_at, original_at)
        self.assertEqual(len(booking.message_ids), notes_before)

    def test_already_paid_pay_at_business_is_idempotent_without_write(self):
        recorded_at = fields.Datetime.now()
        booking = self._make_booking(
            pay_status='paid', audit_user=self.manager_1,
            audit_at=recorded_at)
        notes_before = len(booking.message_ids)
        result = booking.with_user(self.admin)._mark_as_paid()
        booking.invalidate_recordset()
        self.assertTrue(result)
        self.assertEqual(booking.payment_status, 'paid')
        self.assertEqual(booking.paid_confirmed_by_id, self.manager_1)
        self.assertEqual(booking.paid_confirmed_at, recorded_at)
        self.assertEqual(len(booking.message_ids), notes_before)

    # --- Authorization negative cases ----------------------------------
    def test_regular_staff_cannot_mark_paid(self):
        booking = self._make_booking()
        with self.assertRaises(AccessError):
            booking.with_user(self.staff_reader)._mark_as_paid()
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_status, 'unpaid')

    def test_unrelated_owner_cannot_mark_paid(self):
        booking = self._make_booking()
        with self.assertRaises(AccessError):
            booking.with_user(self.manager_2)._mark_as_paid()
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_status, 'unpaid')

    def test_unrelated_manager_cannot_mark_paid(self):
        booking = self._make_booking(
            business=self.business_2, service=self.service_2,
            staff=self.staff_2)
        with self.assertRaises(AccessError):
            booking.with_user(self.manager_1)._mark_as_paid()
        with self.assertRaises(AccessError):
            booking.with_user(self.manager_1b)._mark_as_paid()
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_status, 'unpaid')

    def test_customer_portal_user_cannot_mark_paid(self):
        booking = self._make_booking()
        with self.assertRaises(AccessError):
            booking.with_user(self.portal)._mark_as_paid()
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_status, 'unpaid')

    def test_public_rpc_path_for_transition_is_not_exposed(self):
        for method in ('_mark_as_paid', '_write_mark_as_paid',
                       '_lock_booking_row'):
            with self.assertRaises(AccessError, msg=method):
                get_public_method(self.Booking, method)

    def test_caller_cannot_spoof_audit_user(self):
        booking = self._make_booking()
        with self.assertRaises(TypeError):
            booking.with_user(self.manager_1)._mark_as_paid(
                paid_confirmed_by_id=self.admin.id)
        booking.with_user(self.manager_1)._mark_as_paid()
        booking.invalidate_recordset()
        self.assertEqual(booking.paid_confirmed_by_id, self.manager_1)

    def test_caller_cannot_spoof_audit_timestamp(self):
        booking = self._make_booking()
        spoofed_at = '2020-01-01 00:00:00'
        with self.assertRaises(TypeError):
            booking.with_user(self.manager_1)._mark_as_paid(
                paid_confirmed_at=spoofed_at)
        booking.with_user(self.manager_1)._mark_as_paid()
        booking.invalidate_recordset()
        self.assertNotEqual(
            fields.Datetime.to_string(booking.paid_confirmed_at), spoofed_at)

    def test_generic_write_cannot_spoof_audit_or_payment_fields(self):
        booking = self._make_booking()
        for user in (self.manager_1, self.admin):
            for vals in (
                {'payment_status': 'paid'},
                {'paid_confirmed_by_id': self.manager_1.id},
                {'paid_confirmed_at': fields.Datetime.now()},
            ):
                with self.assertRaises(AccessError, msg=(user, vals)):
                    booking.with_user(user).write(vals)
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_status, 'unpaid')
        self.assertFalse(booking.paid_confirmed_by_id)
        self.assertFalse(booking.paid_confirmed_at)

    # --- Eligibility negative cases ------------------------------------
    def test_pending_confirmation_booking_cannot_be_marked_paid(self):
        booking = self._make_booking(status='pending_confirmation')
        self._assert_not_allowed(booking, self.manager_1)
        self.assertEqual(booking.payment_status, 'unpaid')
        self.assertEqual(booking.booking_status, 'pending_confirmation')

    def test_confirmed_booking_cannot_be_marked_paid(self):
        booking = self._make_booking(status='confirmed')
        self._assert_not_allowed(booking, self.manager_1)
        self.assertEqual(booking.payment_status, 'unpaid')
        self.assertEqual(booking.booking_status, 'confirmed')

    def test_cancelled_booking_cannot_be_marked_paid(self):
        booking = self._make_booking(status='cancelled')
        self._assert_not_allowed(booking, self.manager_1)
        self.assertEqual(booking.payment_status, 'unpaid')
        self.assertEqual(booking.booking_status, 'cancelled')

    def test_draft_booking_cannot_be_marked_paid(self):
        booking = self._make_booking(status='draft')
        self._assert_not_allowed(booking, self.manager_1)
        self.assertEqual(booking.payment_status, 'unpaid')
        self.assertEqual(booking.booking_status, 'draft')

    def test_online_payment_booking_cannot_be_marked_paid(self):
        for pay_status in ('unpaid', 'pending', 'paid'):
            booking = self._make_booking(
                option='online', pay_status=pay_status)
            with self.subTest(pay_status=pay_status):
                self._assert_not_allowed(booking, self.manager_1)
                self.assertEqual(
                    booking.payment_status, pay_status)
                self.assertEqual(booking.booking_status, 'completed')

    def test_legacy_or_failed_payment_statuses_cannot_be_converted(self):
        for pay_status in ('failed', 'refunded', 'partially_paid',
                           'pending'):
            booking = self._make_booking(pay_status=pay_status)
            with self.subTest(pay_status=pay_status):
                self._assert_not_allowed(booking, self.manager_1)
                self.assertEqual(booking.payment_status, pay_status)
                self.assertEqual(booking.booking_status, 'completed')

    # --- ORM bypass protection -----------------------------------------
    def test_write_internal_cannot_set_payment_status_or_audit_fields(self):
        booking = self._make_booking()
        for user in (self.manager_1, self.admin):
            for vals in (
                {'payment_status': 'paid'},
                {'paid_confirmed_by_id': self.manager_1.id},
                {'paid_confirmed_at': fields.Datetime.now()},
            ):
                with self.assertRaises(AccessError, msg=(user, vals)):
                    booking.with_user(user)._write_internal(vals)
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_status, 'unpaid')
        self.assertFalse(booking.paid_confirmed_by_id)
        self.assertFalse(booking.paid_confirmed_at)

    def test_write_atomic_cannot_bypass_payment_protection(self):
        booking = self._make_booking()
        for vals in (
            {'payment_status': 'paid'},
            {'paid_confirmed_by_id': self.manager_1.id},
            {'paid_confirmed_at': fields.Datetime.now()},
            {'payment_option': 'online'},
        ):
            with self.assertRaises(AccessError, msg=vals):
                booking._write_atomic(vals)
            with self.assertRaises(AccessError, msg=vals):
                booking._write_atomic(
                    vals, token=self.Booking._ATOMIC_WRITE_TOKEN)
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_status, 'unpaid')
        self.assertEqual(booking.payment_option, 'pay_at_business')

    def test_write_lifecycle_cannot_bypass_payment_protection(self):
        booking = self._make_booking()
        for vals in (
            {'payment_status': 'paid'},
            {'paid_confirmed_by_id': self.manager_1.id},
            {'paid_confirmed_at': fields.Datetime.now()},
        ):
            with self.assertRaises(AccessError, msg=vals):
                booking._write_lifecycle(
                    vals, token=self.Booking._LIFECYCLE_WRITE_TOKEN)
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_status, 'unpaid')
        self.assertFalse(booking.paid_confirmed_by_id)
        self.assertFalse(booking.paid_confirmed_at)

    def test_write_mark_as_paid_requires_private_token_and_exact_values(self):
        booking = self._make_booking()
        vals = {
            'payment_status': 'paid',
            'paid_confirmed_by_id': self.manager_1.id,
            'paid_confirmed_at': fields.Datetime.now(),
        }
        with self.assertRaises(AccessError):
            booking._write_mark_as_paid(vals)
        with self.assertRaises(AccessError):
            booking._write_mark_as_paid(
                vals, token=object())
        with self.assertRaises(AccessError):
            booking._write_mark_as_paid(
                {'payment_status': 'paid'},
                token=self.Booking._MARK_AS_PAID_TOKEN)
        with self.assertRaises(AccessError):
            booking._write_mark_as_paid(
                dict(vals, payment_status='failed'),
                token=self.Booking._MARK_AS_PAID_TOKEN)
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_status, 'unpaid')

    def test_generic_create_cannot_inject_payment_status_or_audit_fields(self):
        start, end = self._next_slot()
        vals = {
            'business_id': self.business_1.id,
            'service_id': self.service_1.id,
            'staff_id': self.staff_1.id,
            'customer_id': self.customer.id,
            'start_datetime': start,
            'end_datetime': end,
            'booking_status': 'draft',
            'payment_status': 'paid',
            'payment_option': 'pay_at_business',
            'paid_confirmed_by_id': self.manager_1.id,
            'paid_confirmed_at': fields.Datetime.now(),
        }
        admin_booking = self.Booking.with_user(self.admin).create(vals)
        self.assertEqual(admin_booking.payment_status, 'unpaid')
        self.assertFalse(admin_booking.payment_option)
        self.assertFalse(admin_booking.paid_confirmed_by_id)
        self.assertFalse(admin_booking.paid_confirmed_at)
        start, end = self._next_slot()
        base = {k: v for k, v in vals.items() if k != 'name'}
        manager_vals = dict(
            base, start_datetime=start, end_datetime=end)
        manager_booking = self.Booking.with_user(
            self.manager_1).create(manager_vals)
        self.assertEqual(manager_booking.payment_status, 'unpaid')
        self.assertFalse(manager_booking.payment_option)
        self.assertFalse(manager_booking.paid_confirmed_by_id)
        self.assertFalse(manager_booking.paid_confirmed_at)

    # --- Business isolation --------------------------------------------
    def test_business_isolation_for_mark_as_paid(self):
        booking_a = self._make_booking()
        booking_b = self._make_booking(
            business=self.business_2, service=self.service_2,
            staff=self.staff_2)
        with self.assertRaises(AccessError):
            booking_a.with_user(self.manager_2)._mark_as_paid()
        with self.assertRaises(AccessError):
            booking_b.with_user(self.manager_1)._mark_as_paid()
        booking_a.with_user(self.manager_1)._mark_as_paid()
        booking_b.with_user(self.manager_2)._mark_as_paid()
        booking_a.invalidate_recordset()
        booking_b.invalidate_recordset()
        self.assertEqual(booking_a.payment_status, 'paid')
        self.assertEqual(booking_b.payment_status, 'paid')
        self.assertEqual(booking_a.paid_confirmed_by_id, self.manager_1)
        self.assertEqual(booking_b.paid_confirmed_by_id, self.manager_2)

    # --- Preservation of frozen payment contract -----------------------
    def test_frozen_payment_values_and_defaults_preserved(self):
        payment_values = [
            value for value, _label in
            self.Booking._fields['payment_status'].selection]
        for value in ('unpaid', 'pending', 'paid', 'failed',
                      'partially_paid', 'refunded'):
            self.assertIn(value, payment_values)
        option_values = [
            value for value, _label in
            self.Booking._fields['payment_option'].selection]
        self.assertEqual(option_values, ['online', 'pay_at_business'])
        self.assertTrue(self.business_1.payment_pay_at_business_enabled)
        self.assertFalse(self.business_1.payment_online_enabled)
        settings = self.env['res.config.settings'].create({})
        self.assertEqual(settings.payment_hold_minutes, 10)

    def test_not_allowed_error_is_validation_error(self):
        self.assertTrue(issubclass(MarkAsPaidNotAllowed, ValidationError))

    # --- F3: immutable payment_option snapshot -------------------------
    def test_generic_write_cannot_change_payment_option_for_any_user(self):
        # payment_option is an immutable server-controlled snapshot (F3).
        # Neither System Administrators nor ordinary internal users may
        # change it through generic write().
        booking = self._make_booking()
        for user in (self.manager_1, self.admin):
            for value in ('online', False):
                with self.assertRaises(AccessError, msg=(user, value)):
                    booking.with_user(user).write({'payment_option': value})
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_option, 'pay_at_business')

    def test_existing_payment_protections_remain_active_after_f3(self):
        booking = self._make_booking()
        for vals in (
            {'payment_option': 'online'},
            {'payment_status': 'paid'},
            {'paid_confirmed_by_id': self.manager_1.id},
            {'paid_confirmed_at': fields.Datetime.now()},
        ):
            with self.assertRaises(AccessError, msg=vals):
                booking.with_user(self.admin).write(vals)
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_option, 'pay_at_business')
        self.assertEqual(booking.payment_status, 'unpaid')
        booking.with_user(self.manager_1)._mark_as_paid()
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_status, 'paid')
        self.assertEqual(booking.booking_status, 'completed')

    def test_server_side_creation_path_can_initialize_payment_option(self):
        # Trusted server code uses the private _write_internal hook to set
        # the snapshot after creation; it is not RPC-callable.
        booking = self._make_booking(status='draft', option=None)
        self.assertFalse(booking.payment_option)
        booking._write_internal({'payment_option': 'pay_at_business'})
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_option, 'pay_at_business')

    def test_zero_payable_booking_keeps_null_payment_option(self):
        start, end = self._next_slot()
        booking = self.Booking.with_user(self.manager_1).create({
            'business_id': self.business_1.id,
            'service_id': self.service_1.id,
            'staff_id': self.staff_1.id,
            'customer_id': self.customer.id,
            'start_datetime': start,
            'end_datetime': end,
        })
        self.assertFalse(booking.payment_option)
        self.assertEqual(booking.payment_status, 'unpaid')
        self.assertEqual(booking.booking_status, 'draft')
        # A completed zero-payable booking (NULL option) is not eligible for
        # Mark as Paid.
        completed = self._make_booking(status='completed', option=None)
        self._assert_not_allowed(completed, self.manager_1)
        self.assertFalse(completed.payment_option)
        self.assertEqual(completed.payment_status, 'unpaid')
