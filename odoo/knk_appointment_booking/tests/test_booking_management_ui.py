# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Task 2 Odoo Booking Management UI tests (T2.1–T2.6).

Covers:
- T2.1: Booking-form lifecycle action buttons, role visibility flags,
  server-side enforcement on direct RPC/object calls, invalid states,
  cross-business isolation, and mixed-role (manager of A / staff of B).
- T2.2: Rejection and cancellation reason wizard, mandatory validation,
  reason persistence on ``cancellation_reason``, unauthorized direct
  writes blocked, and chatter actor + reason attribution.
- T2.3: Atomic reschedule wizard, success/conflict/stale-availability/
  unauthorized/unsupported-state handling, original booking preserved on
  failure, calendar remains strictly read-only, and no direct scheduling
  field bypass.
- T2.4: Chatter/audit visibility, real actor attribution, no orphan
  messages on failed transitions.
- T2.5: Dashboard quick actions eligibility parity with backend policy,
  no action offered that the server would reject, empty/populated data,
  access denial for staff/portal.
- T2.6: Customer phone snapshot in booking form/list/dashboard Today
  list (including missing phone, cross-business isolation, chronological
  ordering, business timezone boundary, and Mark-as-Paid UI eligibility).
"""

from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import patch

from lxml import etree

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user


class TestBookingManagementUI(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Booking = cls.env['appointment.booking']
        cls.Business = cls.env['appointment.business']
        cls.Service = cls.env['appointment.service']
        cls.Staff = cls.env['appointment.staff']
        cls.Partner = cls.env['res.partner']
        cls.Dashboard = cls.env['appointment.dashboard']
        cls.ReasonWizard = cls.env['appointment.reason.wizard']
        cls.RescheduleWizard = cls.env['appointment.reschedule.wizard']

        cls.manager1 = new_test_user(
            cls.env, login='t2_manager1',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.manager2 = new_test_user(
            cls.env, login='t2_manager2',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.staff1_user = new_test_user(
            cls.env, login='t2_staff1',
            groups='knk_appointment_booking.group_appointment_user')
        cls.staff2_user = new_test_user(
            cls.env, login='t2_staff2',
            groups='knk_appointment_booking.group_appointment_user')
        cls.portal = new_test_user(
            cls.env, login='t2_portal', groups='base.group_portal')
        cls.admin = cls.env.ref('base.user_admin')

        cls.calendar = cls.env['resource.calendar'].create({
            'name': 'T2 Daily Schedule',
            'attendance_ids': [
                (0, 0, {
                    'dayofweek': str(day),
                    'hour_from': 8.0,
                    'hour_to': 20.0,
                })
                for day in range(7)
            ],
        })

        cls.business1 = cls.Business.create({
            'name': 'T2 Business One',
            'manager_user_ids': [(6, 0, [cls.manager1.id])],
            'user_user_ids': [(6, 0, [cls.staff1_user.id,
                                      cls.staff2_user.id])],
            'timezone': 'UTC',
            'booking_enabled': True,
            'confirmation_mode': 'manual',
            'working_schedule_id': cls.calendar.id,
            'advance_booking_limit': 60,
        })
        cls.business2 = cls.Business.create({
            'name': 'T2 Business Two',
            'manager_user_ids': [(6, 0, [cls.manager2.id])],
            'user_user_ids': [(6, 0, [cls.manager1.id])],
            'timezone': 'Asia/Kolkata',
            'booking_enabled': True,
            'confirmation_mode': 'manual',
            'working_schedule_id': cls.calendar.id,
            'advance_booking_limit': 60,
        })

        cls.service1 = cls.Service.create({
            'name': 'T2 Haircut',
            'business_id': cls.business1.id,
            'duration': 30,
            'price': 100.0,
            'booking_enabled': True,
            'currency_id': cls.business1.currency_id.id,
        })
        cls.service2 = cls.Service.create({
            'name': 'T2 Consultation',
            'business_id': cls.business2.id,
            'duration': 30,
            'price': 200.0,
            'booking_enabled': True,
            'currency_id': cls.business2.currency_id.id,
        })

        cls.staff1 = cls.Staff.create({
            'name': 'T2 Staff One',
            'business_id': cls.business1.id,
            'user_id': cls.staff1_user.id,
            'working_schedule_id': cls.calendar.id,
        })
        cls.staff2 = cls.Staff.create({
            'name': 'T2 Staff Two',
            'business_id': cls.business1.id,
            'user_id': cls.staff2_user.id,
            'working_schedule_id': cls.calendar.id,
        })
        # manager1 is also linked as staff on business2 (mixed-role probe)
        cls.staff_biz2 = cls.Staff.create({
            'name': 'T2 Biz2 Staff',
            'business_id': cls.business2.id,
            'user_id': cls.manager1.id,
            'working_schedule_id': cls.calendar.id,
        })
        cls.service1.write({'staff_ids': [(6, 0, [cls.staff1.id, cls.staff2.id])]})
        cls.service2.write({'staff_ids': [(6, 0, [cls.staff_biz2.id])]})

        cls.customer_with_phone = cls.Partner.create({
            'name': 'T2 Alice',
            'phone': '+91 98765 43210',
        })
        cls.customer_no_phone = cls.Partner.create({
            'name': 'T2 Bob',
            'phone': False,
        })
        cls._slot_seq = 0

    @classmethod
    def _next_future_date(cls):
        cls._slot_seq += 1
        return date.today() + timedelta(days=5 + cls._slot_seq)

    def _make_booking(self, business=None, service=None, staff=None,
                      customer=None, on_date=None, hour=10, minute=0,
                      status='pending_confirmation',
                      payment_option='pay_at_business',
                      payment_status='unpaid'):
        business = business or self.business1
        service = service or (
            self.service1 if business == self.business1 else self.service2)
        staff = staff or (
            self.staff1 if business == self.business1 else self.staff_biz2)
        customer = customer or self.customer_with_phone
        on_date = on_date or self._next_future_date()
        start_dt = datetime.combine(on_date, time(hour, minute))
        end_dt = start_dt + timedelta(minutes=service.duration)
        booking = self.Booking.create({
            'business_id': business.id,
            'service_id': service.id,
            'staff_id': staff.id,
            'customer_id': customer.id,
            'booking_timezone': 'UTC',
            'appointment_date': on_date,
            'start_datetime': fields.Datetime.to_string(start_dt),
            'end_datetime': fields.Datetime.to_string(end_dt),
        })
        self.env.cr.execute("""
            UPDATE appointment_booking
               SET booking_status = %s,
                   payment_option = %s,
                   payment_status = %s
             WHERE id = %s
        """, [status, payment_option, payment_status, booking.id])
        booking.invalidate_recordset()
        return booking

    # ------------------------------------------------------------------
    # T2.1 — Lifecycle buttons, role controls & XML view integrity
    # ------------------------------------------------------------------

    def test_booking_form_and_list_xml_structure(self):
        form_view = self.env.ref(
            'knk_appointment_booking.appointment_booking_form')
        list_view = self.env.ref(
            'knk_appointment_booking.appointment_booking_list')
        res = form_view.get_views(
            [(form_view.id, 'form'), (list_view.id, 'list')])
        form_arch = etree.fromstring(res['views']['form']['arch'])
        list_arch = etree.fromstring(res['views']['list']['arch'])

        header_buttons = form_arch.xpath('//header/button')
        button_names = [btn.get('name') for btn in header_buttons]
        # No duplicate buttons for the same action.
        self.assertEqual(len(button_names), len(set(button_names)))
        for expected in (
            'action_confirm_booking',
            'action_open_reject_wizard',
            'action_check_in_booking',
            'action_start_booking',
            'action_complete_booking',
            'action_open_reschedule_wizard',
            'action_mark_no_show_booking',
            'action_open_cancel_wizard',
            'action_mark_as_paid',
        ):
            self.assertIn(expected, button_names)
            self.assertTrue(hasattr(self.Booking, expected))

        # Statusbar and chatter present.
        self.assertTrue(form_arch.xpath(
            '//header/field[@name="booking_status"][@widget="statusbar"]'))
        self.assertTrue(form_arch.xpath('//chatter'))

        # Customer phone visible in form (single field, readonly) and list.
        form_phones = form_arch.xpath('//field[@name="customer_phone"]')
        self.assertEqual(len(form_phones), 1)
        self.assertEqual(form_phones[0].get('readonly'), '1')
        self.assertTrue(list_arch.xpath('//field[@name="customer_phone"]'))

        # Reason field is readonly on form.
        reason_nodes = form_arch.xpath('//field[@name="cancellation_reason"]')
        self.assertEqual(len(reason_nodes), 1)
        self.assertEqual(reason_nodes[0].get('readonly'), '1')

    def test_calendar_remains_readonly(self):
        cal_view = self.env.ref(
            'knk_appointment_booking.appointment_booking_calendar')
        arch = etree.fromstring(
            cal_view.get_views([(cal_view.id, 'calendar')])['views']['calendar']['arch'])
        for attr in ('create', 'edit', 'delete', 'quick_create'):
            self.assertEqual(arch.get(attr), '0')

    def test_wizard_views_and_actions_resolve(self):
        for xmlid in (
            'knk_appointment_booking.appointment_reason_wizard_form',
            'knk_appointment_booking.appointment_reason_wizard_action',
            'knk_appointment_booking.appointment_reschedule_wizard_form',
            'knk_appointment_booking.appointment_reschedule_wizard_action',
        ):
            self.env.ref(xmlid)
        manager_group = self.env.ref(
            'knk_appointment_booking.group_appointment_manager')
        for action_xmlid in (
            'knk_appointment_booking.appointment_reason_wizard_action',
            'knk_appointment_booking.appointment_reschedule_wizard_action',
        ):
            action = self.env.ref(action_xmlid)
            self.assertEqual(action.target, 'new')
            self.assertIn(manager_group, action.group_ids)

    def test_ui_action_flags_by_role_and_mixed_role(self):
        bk1 = self._make_booking(status='confirmed')
        bk2 = self._make_booking(
            business=self.business2, staff=self.staff_biz2, status='confirmed')

        # Manager of business1 on business1 booking: full access.
        b_mgr = bk1.with_user(self.manager1)
        self.assertTrue(b_mgr.can_manage_lifecycle)
        self.assertTrue(b_mgr.can_operate_booking)

        # Own staff on business1 booking: operational only.
        b_staff = bk1.with_user(self.staff1_user)
        b_staff.invalidate_recordset()
        self.assertFalse(b_staff.can_manage_lifecycle)
        self.assertTrue(b_staff.can_operate_booking)

        # Mixed role: manager1 is manager of business1 but staff_own on business2.
        b_mixed = bk2.with_user(self.manager1)
        self.assertFalse(b_mixed.can_manage_lifecycle)
        self.assertTrue(b_mixed.can_operate_booking)

    def test_manager_full_lifecycle_chain_via_button_methods(self):
        booking = self._make_booking(status='pending_confirmation')
        b_mgr = booking.with_user(self.manager1)

        self.assertTrue(b_mgr.action_confirm_booking())
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'confirmed')

        self.assertTrue(b_mgr.action_check_in_booking())
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'checked_in')

        self.assertTrue(b_mgr.action_start_booking())
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'in_progress')

        self.assertTrue(b_mgr.action_complete_booking())
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'completed')
        # Completion never alters payment status.
        self.assertEqual(booking.payment_status, 'unpaid')

        # Mark as Paid button eligibility remains intact.
        self.assertTrue(b_mgr.action_mark_as_paid())
        booking.invalidate_recordset()
        self.assertEqual(booking.payment_status, 'paid')
        self.assertEqual(booking.booking_status, 'completed')

    def test_staff_allowed_own_ops_and_denied_manager_actions(self):
        booking = self._make_booking(status='confirmed')
        b_staff = booking.with_user(self.staff1_user)

        # Staff cannot execute Manager-only actions even via direct calls.
        for method in (
            'action_confirm_booking',
            'action_open_reject_wizard',
            'action_mark_no_show_booking',
            'action_open_cancel_wizard',
            'action_open_reschedule_wizard',
            'action_mark_as_paid',
        ):
            with self.assertRaises(AccessError, msg=method):
                getattr(b_staff, method)()

        # Staff CAN run check-in -> start -> complete on own booking.
        b_staff.action_check_in_booking()
        b_staff.action_start_booking()
        b_staff.action_complete_booking()
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'completed')
        self.assertEqual(booking.payment_status, 'unpaid')

    def test_invalid_state_and_cross_business_denied(self):
        bk_confirmed = self._make_booking(status='confirmed')
        with self.assertRaises(ValidationError):
            bk_confirmed.with_user(self.manager1).action_confirm_booking()
        with self.assertRaises(ValidationError):
            bk_confirmed.with_user(self.manager1).action_complete_booking()

        bk_biz2 = self._make_booking(business=self.business2, status='pending_confirmation')
        # manager1 is staff of business2 (mixed-role probe): staff actions are
        # authorized but invalid from pending_confirmation -> ValidationError;
        # manager-only actions are unauthorized -> AccessError.
        for method in (
            'action_confirm_booking',
            'action_open_reject_wizard',
            'action_mark_no_show_booking',
            'action_open_cancel_wizard',
            'action_open_reschedule_wizard',
            'action_mark_as_paid',
        ):
            with self.assertRaises(AccessError, msg=method):
                getattr(bk_biz2.with_user(self.manager1), method)()
        for method in (
            'action_check_in_booking',
            'action_start_booking',
            'action_complete_booking',
        ):
            with self.assertRaises(ValidationError, msg=method):
                getattr(bk_biz2.with_user(self.manager1), method)()

    def test_no_show_action_manager_only_with_chatter(self):
        booking = self._make_booking(status='confirmed')
        booking.with_user(self.manager1).action_mark_no_show_booking()
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'no_show')
        notes = booking.message_ids.filtered(lambda m: 'no-show' in (m.body or '').lower())
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes.author_id, self.manager1.partner_id)

    # ------------------------------------------------------------------
    # T2.2 & T2.4 — Reason wizard, protection & chatter audit
    # ------------------------------------------------------------------

    def test_reject_wizard_requires_reason_persists_and_audits(self):
        booking = self._make_booking(status='pending_confirmation')
        action = booking.with_user(self.manager1).action_open_reject_wizard()
        self.assertEqual(action['res_model'], 'appointment.reason.wizard')
        self.assertEqual(action['target'], 'new')

        # Blank reason rejected; no orphan chatter note.
        before_count = len(booking.message_ids)
        wiz_blank = self.ReasonWizard.with_user(self.manager1).create({
            'booking_id': booking.id,
            'action_type': 'reject',
            'reason': '   ',
        })
        with self.assertRaises(ValidationError):
            wiz_blank.action_confirm()
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'pending_confirmation')
        self.assertEqual(len(booking.message_ids), before_count)

        # Valid rejection persists reason + real actor chatter note.
        wiz = self.ReasonWizard.with_user(self.manager1).create({
            'booking_id': booking.id,
            'action_type': 'reject',
            'reason': 'Staff unavailable',
        })
        res = wiz.action_confirm()
        self.assertEqual(res['type'], 'ir.actions.act_window_close')
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'rejected')
        self.assertEqual(booking.cancellation_reason, 'Staff unavailable')
        notes = booking.message_ids.filtered(
            lambda m: 'Staff unavailable' in (m.body or ''))
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes.author_id, self.manager1.partner_id)

    def test_cancel_wizard_and_direct_reason_write_blocked(self):
        booking = self._make_booking(status='confirmed')
        # Direct write of cancellation_reason blocked for manager & staff.
        with self.assertRaises(AccessError):
            booking.with_user(self.manager1).write(
                {'cancellation_reason': 'Bypass attempt'})
        with self.assertRaises(AccessError):
            booking.with_user(self.staff1_user).write(
                {'cancellation_reason': 'Staff bypass'})

        # Staff cannot create or confirm reason wizard.
        with self.assertRaises(AccessError):
            self.ReasonWizard.with_user(self.staff1_user).create({
                'booking_id': booking.id,
                'action_type': 'cancel',
                'reason': 'Unauthorized',
            })

        # Blank cancel reason rejected; no orphan chatter note.
        before_msgs = len(booking.message_ids)
        wiz_blank = self.ReasonWizard.with_user(self.manager1).create({
            'booking_id': booking.id,
            'action_type': 'cancel',
            'reason': '   ',
        })
        with self.assertRaises(ValidationError):
            wiz_blank.action_confirm()
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'confirmed')
        self.assertEqual(len(booking.message_ids), before_msgs)

        wiz = self.ReasonWizard.with_user(self.manager1).create({
            'booking_id': booking.id,
            'action_type': 'cancel',
            'reason': 'Customer requested cancel',
        })
        wiz.action_confirm()
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, 'cancelled')
        self.assertEqual(
            booking.cancellation_reason, 'Customer requested cancel')
        self.assertEqual(booking.payment_status, 'unpaid')
        notes = booking.message_ids.filtered(
            lambda m: 'Customer requested cancel' in (m.body or ''))
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes.author_id, self.manager1.partner_id)

        # Cancelling pending_payment clears hold_expires_at while leaving
        # payment_status untouched.
        bk_hold = self._make_booking(
            status='pending_payment', payment_option='online',
            payment_status='pending')
        self.env.cr.execute(
            "UPDATE appointment_booking SET hold_expires_at = %s WHERE id = %s",
            [fields.Datetime.to_string(
                datetime.now(timezone.utc).replace(tzinfo=None)
                + timedelta(minutes=10)), bk_hold.id])
        bk_hold.invalidate_recordset(['hold_expires_at'])
        self.ReasonWizard.with_user(self.manager1).create({
            'booking_id': bk_hold.id,
            'action_type': 'cancel',
            'reason': 'Hold cancelled internally',
        }).action_confirm()
        bk_hold.invalidate_recordset()
        self.assertEqual(bk_hold.booking_status, 'cancelled')
        self.assertFalse(bk_hold.hold_expires_at)
        self.assertEqual(bk_hold.payment_status, 'pending')

    # ------------------------------------------------------------------
    # T2.3 — Atomic reschedule wizard
    # ------------------------------------------------------------------

    def test_reschedule_wizard_success_and_atomic_delegate(self):
        target_date = self._next_future_date()
        booking = self._make_booking(
            on_date=target_date, hour=10, minute=0, status='confirmed')
        action = booking.with_user(self.manager1).action_open_reschedule_wizard()
        self.assertEqual(action['res_model'], 'appointment.reschedule.wizard')
        self.assertEqual(action['target'], 'new')

        wiz = self.RescheduleWizard.with_user(self.manager1).with_context(
            default_booking_id=booking.id).create({
                'booking_id': booking.id,
                'new_date': target_date,
                'new_time': '14:00',
                'staff_id': self.staff1.id,
            })
        self.assertTrue(wiz.available_slot_info)
        res = wiz.action_confirm()
        self.assertEqual(res['type'], 'ir.actions.act_window_close')
        booking.invalidate_recordset()
        self.assertEqual(booking.appointment_date, target_date)
        self.assertEqual(booking.staff_id, self.staff1)
        self.assertEqual(booking.booking_status, 'confirmed')
        self.assertEqual(booking.start_datetime.hour, 14)
        self.assertEqual(booking.end_datetime.hour, 14)
        self.assertEqual(booking.end_datetime.minute, 30)
        self.assertTrue(booking.message_ids.filtered(
            lambda m: 'rescheduled' in (m.body or '').lower()))

    def test_reschedule_wizard_occupied_slot_and_bad_time_preserve_original(self):
        target_date = self._next_future_date()
        booking = self._make_booking(
            on_date=target_date, hour=10, minute=0, status='confirmed')
        self._make_booking(
            on_date=target_date, hour=15, minute=0, status='confirmed')
        orig_start = booking.start_datetime
        orig_end = booking.end_datetime
        orig_date = booking.appointment_date
        orig_staff = booking.staff_id
        orig_msgs = len(booking.message_ids)

        wiz = self.RescheduleWizard.with_user(self.manager1).create({
            'booking_id': booking.id,
            'new_date': target_date,
            'new_time': '15:00',
            'staff_id': self.staff1.id,
        })
        with self.assertRaises(ValidationError):
            wiz.action_confirm()

        for bad_time in ('abc', '25:99'):
            wiz_bad = self.RescheduleWizard.with_user(self.manager1).create({
                'booking_id': booking.id,
                'new_date': target_date,
                'new_time': bad_time,
                'staff_id': self.staff1.id,
            })
            with self.assertRaises(ValidationError) as err:
                wiz_bad.action_confirm()
            self.assertIn('HH:MM', str(err.exception))

        booking.invalidate_recordset()
        self.assertEqual(booking.start_datetime, orig_start)
        self.assertEqual(booking.end_datetime, orig_end)
        self.assertEqual(booking.appointment_date, orig_date)
        self.assertEqual(booking.staff_id, orig_staff)
        self.assertEqual(len(booking.message_ids), orig_msgs)

    def test_reschedule_wizard_invalid_state_and_unauthorized_denied(self):
        target_date = self._next_future_date()
        completed = self._make_booking(
            on_date=target_date, hour=11, minute=0, status='completed')
        with self.assertRaises(ValidationError):
            completed.with_user(self.manager1).action_open_reschedule_wizard()

        wiz_completed = self.RescheduleWizard.with_user(self.manager1).create({
            'booking_id': completed.id,
            'new_date': target_date,
            'new_time': '16:00',
            'staff_id': self.staff1.id,
        })
        with self.assertRaises(ValidationError):
            wiz_completed.action_confirm()

        confirmed = self._make_booking(
            on_date=target_date, hour=12, minute=0, status='confirmed')
        with self.assertRaises(AccessError):
            self.RescheduleWizard.with_user(self.staff1_user).create({
                'booking_id': confirmed.id,
                'new_date': target_date,
                'new_time': '16:00',
                'staff_id': self.staff1.id,
            })

    def test_reschedule_wizard_calls_task1_service_only(self):
        target_date = self._next_future_date()
        booking = self._make_booking(
            on_date=target_date, hour=10, minute=0, status='confirmed')
        wiz = self.RescheduleWizard.with_user(self.manager1).create({
            'booking_id': booking.id,
            'new_date': target_date,
            'new_time': '13:00',
            'staff_id': self.staff1.id,
        })
        BookingService = type(self.env['appointment.booking.service'])
        orig = BookingService._reschedule_booking_internal
        with patch.object(
            BookingService, '_reschedule_booking_internal',
            autospec=True,
            side_effect=orig,
        ) as mocked:
            wiz.action_confirm()
            self.assertEqual(mocked.call_count, 1)
            _svc, called_booking, called_date, called_time = mocked.call_args.args
            self.assertEqual(called_booking.id, booking.id)
            self.assertEqual(called_date, target_date)
            self.assertEqual(called_time, '13:00')
            self.assertEqual(mocked.call_args.kwargs.get('staff'), self.staff1)

    # ------------------------------------------------------------------
    # T2.5 & T2.6 — Dashboard quick actions, phone & Today list
    # ------------------------------------------------------------------

    def test_dashboard_quick_actions_and_customer_phone(self):
        today = datetime.now(timezone.utc).date()
        bk_pending = self._make_booking(
            customer=self.customer_with_phone, on_date=today,
            hour=11, status='pending_confirmation')
        bk_confirmed = self._make_booking(
            customer=self.customer_no_phone, on_date=today,
            hour=9, status='confirmed')
        bk_in_prog = self._make_booking(
            customer=self.customer_with_phone, on_date=today,
            hour=12, status='in_progress')
        bk_completed_unpaid = self._make_booking(
            customer=self.customer_with_phone, on_date=today,
            hour=13, status='completed', payment_option='pay_at_business',
            payment_status='unpaid')
        bk_completed_paid = self._make_booking(
            customer=self.customer_with_phone, on_date=today,
            hour=14, status='completed', payment_option='pay_at_business',
            payment_status='paid')
        bk_completed_online = self._make_booking(
            customer=self.customer_with_phone, on_date=today,
            hour=15, status='completed', payment_option='online',
            payment_status='unpaid')
        bk_draft = self._make_booking(
            customer=self.customer_no_phone, on_date=today,
            hour=8, status='draft')
        bk_checked_in = self._make_booking(
            customer=self.customer_with_phone, on_date=today,
            hour=16, status='checked_in')
        bk_pending_pay = self._make_booking(
            customer=self.customer_with_phone, on_date=today,
            hour=17, status='pending_payment', payment_option='online',
            payment_status='pending')
        bk_cancelled = self._make_booking(
            customer=self.customer_with_phone, on_date=today,
            hour=18, status='cancelled')
        bk_rejected = self._make_booking(
            customer=self.customer_with_phone, on_date=today,
            hour=19, status='rejected')
        bk_no_show = self._make_booking(
            customer=self.customer_with_phone, on_date=today,
            hour=20, status='no_show')
        bk_other_biz = self._make_booking(
            business=self.business2, on_date=today,
            hour=10, status='pending_confirmation')

        dash = self.Dashboard.with_user(self.manager1).create({})
        data = dash.get_dashboard_data({'range': 'today'})
        rows = data['recent_appointments']
        by_id = {row['id']: row for row in rows}

        # Cross-business isolation.
        self.assertNotIn(bk_other_biz.id, by_id)

        # Chronological ordering for Today.
        ordered_ids = [row['id'] for row in rows]
        self.assertEqual(
            ordered_ids,
            [bk_draft.id, bk_confirmed.id, bk_pending.id, bk_in_prog.id,
             bk_completed_unpaid.id, bk_completed_paid.id,
             bk_completed_online.id, bk_checked_in.id, bk_pending_pay.id,
             bk_cancelled.id, bk_rejected.id, bk_no_show.id])

        # Customer phone snapshot present, missing phone handled cleanly.
        self.assertEqual(by_id[bk_pending.id]['customer_phone'], '+91 98765 43210')
        self.assertEqual(by_id[bk_confirmed.id]['customer_phone'], '')

        # Action eligibility matches backend policy exactly across all statuses.
        pending_actions = by_id[bk_pending.id]['actions']
        self.assertTrue(pending_actions['can_confirm'])
        self.assertTrue(pending_actions['can_reject'])
        self.assertTrue(pending_actions['can_reschedule'])
        self.assertTrue(pending_actions['can_cancel'])
        self.assertFalse(pending_actions['can_complete'])
        self.assertFalse(pending_actions['can_mark_paid'])

        confirmed_actions = by_id[bk_confirmed.id]['actions']
        self.assertFalse(confirmed_actions['can_confirm'])
        self.assertTrue(confirmed_actions['can_check_in'])
        self.assertFalse(confirmed_actions['can_complete'])
        self.assertTrue(confirmed_actions['can_reschedule'])
        self.assertTrue(confirmed_actions['can_cancel'])

        checked_in_actions = by_id[bk_checked_in.id]['actions']
        self.assertTrue(checked_in_actions['can_start'])
        self.assertFalse(checked_in_actions['can_complete'])
        self.assertFalse(checked_in_actions['can_cancel'])

        in_prog_actions = by_id[bk_in_prog.id]['actions']
        self.assertTrue(in_prog_actions['can_complete'])
        self.assertFalse(in_prog_actions['can_reschedule'])
        self.assertFalse(in_prog_actions['can_cancel'])
        self.assertFalse(in_prog_actions['can_mark_paid'])

        unpaid_actions = by_id[bk_completed_unpaid.id]['actions']
        self.assertTrue(unpaid_actions['can_mark_paid'])
        self.assertFalse(unpaid_actions['can_cancel'])
        self.assertFalse(unpaid_actions['can_complete'])

        self.assertFalse(by_id[bk_completed_paid.id]['actions']['can_mark_paid'])
        self.assertFalse(by_id[bk_completed_online.id]['actions']['can_mark_paid'])

        draft_actions = by_id[bk_draft.id]['actions']
        self.assertTrue(draft_actions['can_reschedule'])
        self.assertTrue(draft_actions['can_cancel'])
        self.assertFalse(draft_actions['can_confirm'])

        pending_pay_actions = by_id[bk_pending_pay.id]['actions']
        self.assertTrue(pending_pay_actions['can_cancel'])
        self.assertFalse(pending_pay_actions['can_reschedule'])
        self.assertFalse(pending_pay_actions['can_confirm'])

        for term_bk in (bk_cancelled, bk_rejected, bk_no_show):
            term_actions = by_id[term_bk.id]['actions']
            self.assertTrue(term_actions['can_view'])
            for key in ('can_confirm', 'can_reject', 'can_check_in',
                        'can_start', 'can_complete', 'can_reschedule',
                        'can_cancel', 'can_mark_paid'):
                self.assertFalse(term_actions[key], msg=f'{term_bk.booking_status}.{key}')

    def test_dashboard_empty_dataset_and_staff_denied(self):
        empty_mgr = new_test_user(
            self.env, login='t2_empty_mgr',
            groups='knk_appointment_booking.group_appointment_manager')
        self.Business.create({
            'name': 'T2 Empty Business',
            'manager_user_ids': [(6, 0, [empty_mgr.id])],
            'timezone': 'UTC',
        })
        dash = self.Dashboard.with_user(empty_mgr).create({})
        data = dash.get_dashboard_data({'range': 'today'})
        self.assertEqual(data['recent_appointments'], [])
        self.assertEqual(data['kpis']['total'], 0)

        with self.assertRaises(AccessError):
            self.Dashboard.with_user(self.staff1_user).create({})
        with self.assertRaises(AccessError):
            self.Dashboard.with_user(self.portal).create({})

    def test_reschedule_wizard_stale_availability_after_open(self):
        target_date = self._next_future_date()
        booking = self._make_booking(
            on_date=target_date, hour=10, minute=0, status='confirmed')
        orig_start = booking.start_datetime
        orig_end = booking.end_datetime

        # Open/create wizard while 14:00 is still free.
        wiz = self.RescheduleWizard.with_user(self.manager1).create({
            'booking_id': booking.id,
            'new_date': target_date,
            'new_time': '14:00',
            'staff_id': self.staff1.id,
        })
        self.assertIn('14:00', wiz.available_slot_info or '')

        # Another booking takes 14:00 before the manager submits.
        self._make_booking(
            on_date=target_date, hour=14, minute=0, status='confirmed')
        before_msgs = len(booking.message_ids)

        with self.assertRaises(ValidationError):
            wiz.action_confirm()
        booking.invalidate_recordset()
        self.assertEqual(booking.start_datetime, orig_start)
        self.assertEqual(booking.end_datetime, orig_end)
        self.assertEqual(len(booking.message_ids), before_msgs)

    def test_dashboard_today_timezone_boundary_filtering(self):
        # 2026-12-30 20:00 UTC is 2026-12-30 in UTC and 2026-12-31 in IST.
        fixed_now = datetime(2026, 12, 30, 20, 0, tzinfo=timezone.utc)
        bk_ist_today = self._make_booking(
            business=self.business2, staff=self.staff_biz2,
            on_date=date(2026, 12, 31), hour=9, status='confirmed')
        bk_ist_yesterday = self._make_booking(
            business=self.business2, staff=self.staff_biz2,
            on_date=date(2026, 12, 30), hour=9, status='confirmed')
        bk_utc_today = self._make_booking(
            business=self.business1, staff=self.staff1,
            on_date=date(2026, 12, 30), hour=9, status='confirmed')
        bk_utc_tomorrow = self._make_booking(
            business=self.business1, staff=self.staff1,
            on_date=date(2026, 12, 31), hour=9, status='confirmed')

        DashboardCls = type(self.env['appointment.dashboard'])
        orig = DashboardCls._business_today

        def fake_today(tz_name, now=None):
            return orig(tz_name, now=now or fixed_now)

        with patch.object(DashboardCls, '_business_today', staticmethod(fake_today)):
            dash_ist = self.Dashboard.with_user(self.manager2).create({})
            ist_ids = {r['id'] for r in dash_ist.get_dashboard_data({'range': 'today'})['recent_appointments']}
            dash_utc = self.Dashboard.with_user(self.manager1).create({})
            utc_ids = {r['id'] for r in dash_utc.get_dashboard_data({'range': 'today'})['recent_appointments']}
            dash_admin = self.Dashboard.with_user(self.admin).create({})
            admin_ids = {r['id'] for r in dash_admin.get_dashboard_data({'range': 'today'})['recent_appointments']}

        self.assertIn(bk_ist_today.id, ist_ids)
        self.assertNotIn(bk_ist_yesterday.id, ist_ids)
        self.assertIn(bk_utc_today.id, utc_ids)
        self.assertNotIn(bk_utc_tomorrow.id, utc_ids)
        self.assertIn(bk_ist_today.id, admin_ids)
        self.assertIn(bk_utc_today.id, admin_ids)
        self.assertNotIn(bk_ist_yesterday.id, admin_ids)
        self.assertNotIn(bk_utc_tomorrow.id, admin_ids)

    def test_cross_business_manager_denied_on_wizards_and_actions(self):
        booking = self._make_booking(status='pending_confirmation')
        with self.assertRaises(AccessError):
            self.ReasonWizard.with_user(self.manager2).with_context(
                default_booking_id=booking.id).default_get(['booking_id', 'action_type'])
        with self.assertRaises(AccessError):
            self.RescheduleWizard.with_user(self.manager2).with_context(
                default_booking_id=booking.id).default_get(['booking_id', 'new_date'])
        with self.assertRaises(AccessError):
            self.ReasonWizard.with_user(self.manager2).create({
                'booking_id': booking.id,
                'action_type': 'reject',
                'reason': 'Cross-business attempt',
            }).action_confirm()
        with self.assertRaises(AccessError):
            self.RescheduleWizard.with_user(self.manager2).create({
                'booking_id': booking.id,
                'new_date': self._next_future_date(),
                'new_time': '14:00',
            }).action_confirm()

    def test_wizard_model_access_rules_and_button_groups(self):
        form_view = self.env.ref(
            'knk_appointment_booking.appointment_booking_form')
        arch = etree.fromstring(
            form_view.get_views([(form_view.id, 'form')])['views']['form']['arch'])
        manager_only = {
            'action_confirm_booking',
            'action_open_reject_wizard',
            'action_open_reschedule_wizard',
            'action_mark_no_show_booking',
            'action_open_cancel_wizard',
            'action_mark_as_paid',
        }
        for btn in arch.xpath('//header/button'):
            if btn.get('name') in manager_only:
                # Odoo 20 may strip `groups` from get_views() output; when
                # present, verify manager-only restriction; always verify
                # the computed-field invisibility condition.
                groups = btn.get('groups') or ''
                if groups:
                    self.assertIn('group_appointment_manager', groups)
                    self.assertNotIn('group_appointment_user', groups)
                self.assertIn('can_manage_lifecycle', btn.get('invisible') or '')

        # Staff and Portal have zero access to both wizards at ACL level.
        for model in (self.ReasonWizard, self.RescheduleWizard):
            for user in (self.staff1_user, self.portal):
                with self.assertRaises(AccessError):
                    model.with_user(user).search([])

    # ------------------------------------------------------------------
    # Wizard direct create()/write()/related-field security regressions
    # ------------------------------------------------------------------

    def test_authorized_manager_can_create_and_read_own_wizards(self):
        target_date = self._next_future_date()
        booking = self._make_booking(
            on_date=target_date, hour=10, minute=0,
            status='pending_confirmation')

        reason_wiz = self.ReasonWizard.with_user(self.manager1).create({
            'booking_id': booking.id,
            'action_type': 'reject',
            'reason': 'Legitimate rejection',
        })
        reason_data = reason_wiz.read(['booking_id', 'booking_status'])[0]
        self.assertEqual(reason_data['booking_status'], 'pending_confirmation')

        resched_wiz = self.RescheduleWizard.with_user(self.manager1).create({
            'booking_id': booking.id,
            'new_date': target_date,
            'new_time': '14:00',
            'staff_id': self.staff1.id,
        })
        resched_data = resched_wiz.read([
            'business_id', 'service_id', 'current_staff_id',
            'current_start_datetime', 'current_end_datetime',
            'booking_timezone',
        ])[0]
        self.assertEqual(resched_data['business_id'][0], self.business1.id)
        self.assertEqual(resched_data['service_id'][0], self.service1.id)
        self.assertEqual(resched_data['current_staff_id'][0], self.staff1.id)
        self.assertEqual(resched_data['booking_timezone'], 'UTC')

    def test_cross_business_direct_wizard_create_write_and_read_blocked(self):
        target_date = self._next_future_date()
        bk_biz1 = self._make_booking(
            business=self.business1, on_date=target_date,
            status='pending_confirmation')
        bk_biz2 = self._make_booking(
            business=self.business2, staff=self.staff_biz2,
            on_date=target_date, status='pending_confirmation')

        # Direct create() (bypassing default_get) denied for manager2.
        with self.assertRaises(AccessError):
            self.ReasonWizard.with_user(self.manager2).create({
                'booking_id': bk_biz1.id,
                'action_type': 'reject',
                'reason': 'Probe',
            })
        with self.assertRaises(AccessError):
            self.RescheduleWizard.with_user(self.manager2).create({
                'booking_id': bk_biz1.id,
                'new_date': target_date,
                'new_time': '14:00',
            })
        # Context-supplied default_booking_id cannot bypass create() guard.
        with self.assertRaises(AccessError):
            self.ReasonWizard.with_user(self.manager2).with_context(
                default_booking_id=bk_biz1.id).create({
                    'action_type': 'reject',
                    'reason': 'Probe via context',
                })
        with self.assertRaises(AccessError):
            self.RescheduleWizard.with_user(self.manager2).with_context(
                default_booking_id=bk_biz1.id).create({
                    'new_date': target_date,
                    'new_time': '14:00',
                })
        # Mixed-role manager1 (manager of biz1, staff of biz2) also denied.
        with self.assertRaises(AccessError):
            self.ReasonWizard.with_user(self.manager1).create({
                'booking_id': bk_biz2.id,
                'action_type': 'reject',
                'reason': 'Mixed-role probe',
            })
        with self.assertRaises(AccessError):
            self.RescheduleWizard.with_user(self.manager1).create({
                'booking_id': bk_biz2.id,
                'new_date': target_date,
                'new_time': '14:00',
            })

        # Repointing an authorized wizard via write({'booking_id': ...}) denied.
        own_reason_wiz = self.ReasonWizard.with_user(self.manager2).create({
            'booking_id': bk_biz2.id,
            'action_type': 'reject',
            'reason': 'Own business',
        })
        with self.assertRaises(AccessError):
            own_reason_wiz.write({'booking_id': bk_biz1.id})
        own_resched_wiz = self.RescheduleWizard.with_user(self.manager2).create({
            'booking_id': bk_biz2.id,
            'new_date': target_date,
            'new_time': '14:00',
        })
        with self.assertRaises(AccessError):
            own_resched_wiz.write({'booking_id': bk_biz1.id})

        # Defense in depth: even if a wizard record pointing to bk_biz1 exists
        # with create_uid=manager2 (e.g., after manager revocation), reading
        # related fields fails closed because compute_sudo=False.
        revoked_reason = self.ReasonWizard.sudo().create({
            'booking_id': bk_biz1.id,
            'action_type': 'reject',
            'reason': 'Revoked test',
        })
        self.env.cr.execute(
            "UPDATE appointment_reason_wizard SET create_uid = %s WHERE id = %s",
            [self.manager2.id, revoked_reason.id])
        revoked_reason.invalidate_recordset()
        with self.assertRaises(AccessError):
            revoked_reason.with_user(self.manager2).read(['booking_status'])

        revoked_resched = self.RescheduleWizard.sudo().create({
            'booking_id': bk_biz1.id,
            'new_date': target_date,
            'new_time': '14:00',
        })
        self.env.cr.execute(
            "UPDATE appointment_reschedule_wizard SET create_uid = %s WHERE id = %s",
            [self.manager2.id, revoked_resched.id])
        revoked_resched.invalidate_recordset()
        with self.assertRaises(AccessError):
            revoked_resched.with_user(self.manager2).read([
                'business_id', 'service_id', 'current_staff_id',
                'current_start_datetime', 'current_end_datetime',
                'booking_timezone',
            ])

        # Original bookings remain completely untouched.
        bk_biz1.invalidate_recordset()
        bk_biz2.invalidate_recordset()
        self.assertEqual(bk_biz1.booking_status, 'pending_confirmation')
        self.assertEqual(bk_biz2.booking_status, 'pending_confirmation')

