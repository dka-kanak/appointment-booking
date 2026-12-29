# Part of Odoo. See LICENSE file for full copyright and licensing details.

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user


class TestAppointmentAnswer(TransactionCase):
    """Question answers and historical snapshots (Step 9B)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Business = cls.env['appointment.business']
        cls.Service = cls.env['appointment.service']
        cls.Staff = cls.env['appointment.staff']
        cls.Question = cls.env['appointment.question']
        cls.Booking = cls.env['appointment.booking']
        cls.Answer = cls.env['appointment.answer']
        cls.Partner = cls.env['res.partner']

        cls.manager_1 = new_test_user(
            cls.env, login='ans_manager_1',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.manager_2 = new_test_user(
            cls.env, login='ans_manager_2',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.reader = new_test_user(
            cls.env, login='ans_reader',
            groups='knk_appointment_booking.group_appointment_user')
        cls.admin = cls.env.ref('base.user_admin')

        cls.business_1 = cls.Business.create({
            'name': 'Answer Business One',
            'manager_user_ids': [(6, 0, [cls.manager_1.id])],
            'user_user_ids': [(6, 0, [cls.reader.id])],
            'timezone': 'Asia/Kolkata',
        })
        cls.business_2 = cls.Business.create({
            'name': 'Answer Business Two',
            'manager_user_ids': [(6, 0, [cls.manager_2.id])],
            'timezone': 'UTC',
        })
        cls.service_1 = cls.Service.create({
            'name': 'Answer Service One',
            'business_id': cls.business_1.id,
            'duration': 45,
            'price': 500.0,
        })
        cls.service_1b = cls.Service.create({
            'name': 'Answer Service One B',
            'business_id': cls.business_1.id,
            'duration': 30,
            'price': 100.0,
        })
        cls.service_2 = cls.Service.create({
            'name': 'Answer Service Two',
            'business_id': cls.business_2.id,
            'duration': 60,
            'price': 900.0,
        })
        cls.staff_1 = cls.Staff.create({
            'name': 'Priya', 'business_id': cls.business_1.id,
            # Q5: the reader user is this staff member's login.
            'user_id': cls.reader.id})
        cls.staff_2 = cls.Staff.create({
            'name': 'Neha', 'business_id': cls.business_2.id})
        cls.service_1.write({'staff_ids': [(6, 0, [cls.staff_1.id])]})
        cls.service_2.write({'staff_ids': [(6, 0, [cls.staff_2.id])]})

        cls.q_text = cls.Question.create({
            'name': 'Allergies', 'business_id': cls.business_1.id,
            'question_type': 'text'})
        cls.q_text_required = cls.Question.create({
            'name': 'Medical Notes', 'business_id': cls.business_1.id,
            'question_type': 'text', 'is_required': True})
        cls.q_multiline = cls.Question.create({
            'name': 'Description', 'business_id': cls.business_1.id,
            'question_type': 'multiline_text'})
        cls.q_dropdown = cls.Question.create({
            'name': 'Preferred Time', 'business_id': cls.business_1.id,
            'question_type': 'dropdown',
            'selection_options': 'Morning\nAfternoon\nEvening'})
        cls.q_yesno = cls.Question.create({
            'name': 'First Visit', 'business_id': cls.business_1.id,
            'question_type': 'yesno'})
        cls.q_not_linked = cls.Question.create({
            'name': 'Not Linked', 'business_id': cls.business_1.id,
            'question_type': 'text'})
        cls.q_other_business = cls.Question.create({
            'name': 'Other Business Question',
            'business_id': cls.business_2.id,
            'question_type': 'text'})
        cls.service_1.write({'question_ids': [(6, 0, [
            cls.q_text.id, cls.q_text_required.id, cls.q_multiline.id,
            cls.q_dropdown.id, cls.q_yesno.id])]})
        cls.service_2.write({'question_ids': [(6, 0, [cls.q_other_business.id])]})

        cls.customer = cls.Partner.create({'name': 'Asha Verma'})
        cls.booking_1 = cls.Booking.create({
            'business_id': cls.business_1.id,
            'service_id': cls.service_1.id,
            'staff_id': cls.staff_1.id,
            'customer_id': cls.customer.id,
            'start_datetime': '2026-12-15 09:00:00',
            'end_datetime': '2026-12-15 09:45:00',
        })
        cls.booking_1b = cls.Booking.create({
            'business_id': cls.business_1.id,
            'service_id': cls.service_1.id,
            'staff_id': cls.staff_1.id,
            'customer_id': cls.customer.id,
            'start_datetime': '2026-12-15 10:00:00',
            'end_datetime': '2026-12-15 10:45:00',
        })
        cls.booking_2 = cls.Booking.create({
            'business_id': cls.business_2.id,
            'service_id': cls.service_2.id,
            'staff_id': cls.staff_2.id,
            'customer_id': cls.customer.id,
            'start_datetime': '2026-12-16 09:00:00',
            'end_datetime': '2026-12-16 10:00:00',
        })
        cls.answer_other = cls.Answer.create({
            'booking_id': cls.booking_2.id,
            'question_id': cls.q_other_business.id,
            'answer_value': 'Other business answer',
        })

    def _answer(self, question, value, booking=None):
        return self.Answer.create({
            'booking_id': (booking or self.booking_1).id,
            'question_id': question.id,
            'answer_value': value,
        })

    # --- typed answers --------------------------------------------------
    def test_text_answer(self):
        answer = self._answer(self.q_text, 'Sensitive skin')
        self.assertEqual(answer.get_typed_value(), 'Sensitive skin')
        self.assertEqual(answer.answer_text, 'Sensitive skin')
        self.assertEqual(answer.question_name, 'Allergies')
        self.assertEqual(answer.question_type, 'text')

    def test_multiline_answer(self):
        answer = self._answer(self.q_multiline, 'Line one\nLine two')
        self.assertEqual(answer.get_typed_value(), 'Line one\nLine two')
        self.assertEqual(answer.answer_text, 'Line one\nLine two')

    def test_dropdown_answer(self):
        answer = self._answer(self.q_dropdown, 'Afternoon')
        self.assertEqual(answer.get_typed_value(), 'Afternoon')
        self.assertEqual(answer.answer_text, 'Afternoon')

    def test_yesno_answers_keep_false(self):
        yes = self._answer(self.q_yesno, True)
        no = self._answer(self.q_yesno, False, booking=self.booking_1b)
        self.assertIs(yes.get_typed_value(), True)
        self.assertEqual(yes.answer_text, 'Yes')
        self.assertIs(no.get_typed_value(), False)
        self.assertEqual(no.answer_text, 'No')

    def test_numeric_zero_envelope_preserved(self):
        # No PRD question type accepts a number, but the JSON envelope must
        # still preserve a falsy numeric value for future/typed consumers.
        self.assertEqual(self.Answer._pack_value(0), {'value': 0})
        answer = self.Answer.new({'answer_value': {'value': 0}})
        self.assertEqual(answer.get_typed_value(), 0)

    def test_missing_value_returns_none_not_false(self):
        missing = self.Answer.new({'answer_value': False})
        self.assertIsNone(missing.get_typed_value())
        stored_false = self._answer(self.q_yesno, False,
                                    booking=self.booking_1b)
        self.assertIs(stored_false.get_typed_value(), False)

    # --- text / snapshot integrity (Step 9B-B) --------------------------
    def test_answer_text_ignores_forged_text_on_create(self):
        answer = self.Answer.with_user(self.manager_1).create({
            'booking_id': self.booking_1.id,
            'question_id': self.q_text.id,
            'answer_value': 'Typed answer',
            'answer_text': 'Forged text',
            'question_name': 'Forged question',
            'question_type': 'yesno',
        })
        self.assertEqual(answer.answer_text, 'Typed answer')
        self.assertEqual(answer.get_typed_value(), 'Typed answer')
        self.assertEqual(answer.question_name, 'Allergies')
        self.assertEqual(answer.question_type, 'text')

    def test_answer_text_follows_value_on_write(self):
        answer = self._answer(self.q_text, 'Original')
        answer.with_user(self.manager_1).write({
            'answer_value': 'Updated',
            'answer_text': 'Forged text',
        })
        self.assertEqual(answer.get_typed_value(), 'Updated')
        self.assertEqual(answer.answer_text, 'Updated')

    def test_answer_text_only_write_is_ignored(self):
        answer = self._answer(self.q_text, 'Original')
        answer.with_user(self.manager_1).write({'answer_text': 'Forged text'})
        self.assertEqual(answer.answer_text, 'Original')
        self.assertEqual(answer.get_typed_value(), 'Original')

    def test_clearing_optional_answer_clears_text(self):
        answer = self._answer(self.q_text, 'Something')
        answer.with_user(self.manager_1).write({'answer_value': ''})
        self.assertEqual(answer.get_typed_value(), '')
        self.assertEqual(answer.answer_text, '')

    def test_manager_cannot_modify_question_snapshots(self):
        answer = self._answer(self.q_text, 'Original')
        for name, value in (('question_name', 'Hacked'),
                            ('question_type', 'yesno')):
            with self.assertRaises(AccessError, msg=name):
                answer.with_user(self.manager_1).write({name: value})
        self.assertEqual(answer.question_name, 'Allergies')
        self.assertEqual(answer.question_type, 'text')

    def test_manager_noop_question_snapshots_allowed(self):
        answer = self._answer(self.q_text, 'Original')
        answer.with_user(self.manager_1).write({
            'question_name': answer.question_name,
            'question_type': answer.question_type,
        })
        self.assertEqual(answer.question_name, 'Allergies')

    def test_admin_can_modify_question_snapshots(self):
        answer = self._answer(self.q_text, 'Original')
        answer.with_user(self.admin).write({
            'question_name': 'Admin Rename',
            'question_type': 'multiline_text',
        })
        self.assertEqual(answer.question_name, 'Admin Rename')
        self.assertEqual(answer.question_type, 'multiline_text')
        self.assertEqual(answer.answer_text, 'Original')

    def test_question_change_refreshes_snapshots_and_text(self):
        answer = self._answer(self.q_text, 'Plain text')
        answer.write({'question_id': self.q_multiline.id})
        self.assertEqual(answer.question_name, 'Description')
        self.assertEqual(answer.question_type, 'multiline_text')
        self.assertEqual(answer.answer_text, 'Plain text')
        self.assertEqual(answer.get_typed_value(), 'Plain text')

    def test_invalid_text_type_rejected(self):
        with self.assertRaises(ValidationError):
            self._answer(self.q_text, 123)

    def test_invalid_dropdown_option_rejected(self):
        with self.assertRaises(ValidationError):
            self._answer(self.q_dropdown, 'Midnight')

    def test_invalid_yesno_type_rejected(self):
        with self.assertRaises(ValidationError):
            self._answer(self.q_yesno, 'yes')

    # --- required / empty ----------------------------------------------
    def test_optional_empty_answer_creates_no_row(self):
        answer = self._answer(self.q_text, '')
        self.assertFalse(answer)
        self.assertFalse(self.Answer.search([
            ('booking_id', '=', self.booking_1.id),
            ('question_id', '=', self.q_text.id)]))

    def test_required_missing_answer_detected(self):
        with self.assertRaises(ValidationError):
            self.booking_1.validate_required_answers()
        self._answer(self.q_text_required, 'None')
        self.assertTrue(self.booking_1.validate_required_answers())

    def test_required_empty_answer_rejected(self):
        with self.assertRaises(ValidationError):
            self._answer(self.q_text_required, '')

    # --- membership and duplicates --------------------------------------
    def test_question_must_belong_to_booking_service(self):
        with self.assertRaises(ValidationError):
            self._answer(self.q_not_linked, 'x')
        with self.assertRaises(ValidationError):
            self._answer(self.q_other_business, 'x')

    def test_duplicate_answer_rejected(self):
        self._answer(self.q_text, 'First')
        with self.assertRaises(ValidationError):
            self._answer(self.q_text, 'Second')

    # --- history / snapshots --------------------------------------------
    def test_snapshots_survive_question_edit_and_archive(self):
        answer = self._answer(self.q_text, 'Original answer')
        self.q_text.write({
            'name': 'Renamed Question',
            'question_type': 'multiline_text',
        })
        self.assertEqual(answer.question_name, 'Allergies')
        self.assertEqual(answer.question_type, 'text')
        self.assertEqual(answer.get_typed_value(), 'Original answer')
        self.q_text.write({'active': False})
        self.assertEqual(answer.question_name, 'Allergies')
        self.assertEqual(answer.answer_text, 'Original answer')

    def test_question_unlink_blocked_by_answer(self):
        self._answer(self.q_text, 'Protected')
        with self.assertRaises((IntegrityError, UserError)):
            with self.cr.savepoint():
                self.q_text.with_user(self.admin).unlink()
        self.assertTrue(self.Question.search([('id', '=', self.q_text.id)]))

    def test_booking_unlink_cascades_its_answers(self):
        booking = self.Booking.create({
            'business_id': self.business_1.id,
            'service_id': self.service_1.id,
            'staff_id': self.staff_1.id,
            'customer_id': self.customer.id,
            'start_datetime': '2026-12-15 11:00:00',
            'end_datetime': '2026-12-15 11:45:00',
        })
        answer = self.Answer.create({
            'booking_id': booking.id,
            'question_id': self.q_text.id,
            'answer_value': 'To be removed',
        })
        booking.with_user(self.admin).unlink()
        self.assertFalse(self.Answer.search([('id', '=', answer.id)]))

    # --- security: manager ----------------------------------------------
    def test_manager_can_manage_own_business_answers(self):
        answer = self.Answer.with_user(self.manager_1).create({
            'booking_id': self.booking_1.id,
            'question_id': self.q_text.id,
            'answer_value': 'Manager answer',
        })
        self.assertEqual(answer.with_user(self.manager_1).answer_text,
                         'Manager answer')
        answer.with_user(self.manager_1).write({'answer_value': 'Updated'})
        self.assertEqual(answer.get_typed_value(), 'Updated')
        with self.assertRaises(AccessError):
            answer.with_user(self.manager_1).unlink()

    def test_manager_cannot_access_other_business_answers(self):
        with self.assertRaises(AccessError):
            self.answer_other.with_user(self.manager_1).read(['answer_text'])
        with self.assertRaises(AccessError):
            with self.cr.savepoint():
                self.Answer.with_user(self.manager_1).create({
                    'booking_id': self.booking_2.id,
                    'question_id': self.q_other_business.id,
                    'answer_value': 'Intrusion',
                })

    # --- security: reader -----------------------------------------------
    def test_reader_has_no_answer_access(self):
        answer = self._answer(self.q_text, 'Secret')
        with self.assertRaises(AccessError):
            answer.with_user(self.reader).read(['answer_text'])
        with self.assertRaises(AccessError):
            with self.cr.savepoint():
                self.Answer.with_user(self.reader).create({
                    'booking_id': self.booking_1.id,
                    'question_id': self.q_text.id,
                    'answer_value': 'No',
                })
        # The reader can still read the booking itself (Step 6B pattern).
        self.assertEqual(self.booking_1.with_user(self.reader).name,
                         self.booking_1.name)

    # --- security: admin ------------------------------------------------
    def test_admin_can_access_and_unlink_answers(self):
        self.assertEqual(
            self.answer_other.with_user(self.admin).answer_text,
            'Other business answer')
        answer = self._answer(self.q_text, 'Admin removable')
        answer.with_user(self.admin).unlink()
        self.assertFalse(self.Answer.search([('id', '=', answer.id)]))
