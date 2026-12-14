# Part of Odoo. See LICENSE file for full copyright and licensing details.

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user


class TestAppointmentQuestion(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Business = cls.env['appointment.business']
        cls.Service = cls.env['appointment.service']
        cls.Question = cls.env['appointment.question']

        cls.manager_1 = new_test_user(
            cls.env, login='q_manager_1',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.manager_2 = new_test_user(
            cls.env, login='q_manager_2',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.plain_user = new_test_user(
            cls.env, login='q_plain_user',
            groups='knk_appointment_booking.group_appointment_user')

        cls.business_1 = cls.Business.create({
            'name': 'Question Business One',
            'manager_user_ids': [(6, 0, [cls.manager_1.id])],
            'user_user_ids': [(6, 0, [cls.plain_user.id])],
        })
        cls.business_2 = cls.Business.create({
            'name': 'Question Business Two',
            'manager_user_ids': [(6, 0, [cls.manager_2.id])],
        })
        cls.service_1 = cls.Service.create({
            'name': 'Question Service One',
            'business_id': cls.business_1.id,
            'duration': 30,
        })
        cls.service_1b = cls.Service.create({
            'name': 'Question Service One B',
            'business_id': cls.business_1.id,
            'duration': 45,
        })
        cls.service_2 = cls.Service.create({
            'name': 'Question Service Two',
            'business_id': cls.business_2.id,
            'duration': 60,
        })
        cls.question_1 = cls.Question.create({
            'name': 'Any allergies?',
            'business_id': cls.business_1.id,
            'question_type': 'multiline_text',
            'is_required': True,
            'service_ids': [(6, 0, [cls.service_1.id])],
        })
        cls.question_2 = cls.Question.create({
            'name': 'Preferred contact',
            'business_id': cls.business_2.id,
            'question_type': 'dropdown',
            'selection_options': 'Call\nWhatsApp\nEmail',
        })

    # --- creation & defaults -------------------------------------------
    def test_question_creation_defaults(self):
        self.assertTrue(self.question_1.active)
        self.assertEqual(
            self.question_1.company_id, self.business_1.company_id)
        self.assertEqual(self.question_1.service_ids, self.service_1)

    def test_question_name_business_type_required(self):
        with self.assertRaises(IntegrityError):
            with self.cr.savepoint():
                self.Question.create({'business_id': self.business_1.id})
        with self.assertRaises(IntegrityError):
            with self.cr.savepoint():
                self.Question.create({'name': 'No Business Question'})

    def test_question_ordering_by_sequence(self):
        low = self.Question.create({
            'name': 'First Question', 'business_id': self.business_1.id,
            'sequence': 1})
        high = self.Question.create({
            'name': 'Last Question', 'business_id': self.business_1.id,
            'sequence': 99})
        found = self.Question.search(
            [('business_id', '=', self.business_1.id)])
        self.assertLess(found.ids.index(low.id), found.ids.index(high.id))

    def test_question_reused_across_services(self):
        self.question_1.write(
            {'service_ids': [(4, self.service_1b.id)]})
        self.assertEqual(
            set(self.question_1.service_ids.ids),
            {self.service_1.id, self.service_1b.id})
        self.assertIn(self.question_1.id, self.service_1b.question_ids.ids)

    # --- type/option configuration --------------------------------------
    def test_dropdown_requires_options(self):
        with self.assertRaises(ValidationError):
            self.Question.create({
                'name': 'Broken Dropdown',
                'business_id': self.business_1.id,
                'question_type': 'dropdown',
            })

    def test_dropdown_options_parsed(self):
        self.assertEqual(
            self.question_2._get_selection_options(),
            ['Call', 'WhatsApp', 'Email'])

    # --- business consistency -------------------------------------------
    def test_cross_business_service_assignment_rejected(self):
        with self.assertRaises(ValidationError):
            self.question_1.write({'service_ids': [(4, self.service_2.id)]})

    def test_cross_business_question_assignment_rejected_on_service(self):
        with self.assertRaises(ValidationError):
            self.service_1.write({'question_ids': [(4, self.question_2.id)]})

    def test_cross_business_on_create_rejected(self):
        with self.assertRaises(ValidationError):
            with self.cr.savepoint():
                self.Question.create({
                    'name': 'Bad Link',
                    'business_id': self.business_1.id,
                    'service_ids': [(6, 0, [self.service_2.id])],
                })

    # --- answer validation (reusable logic, PRD §11.6 persistence later) -
    def test_validate_text_answers(self):
        self.assertTrue(self.question_1.validate_answer_value('Peanuts'))
        with self.assertRaises(ValidationError):
            self.question_1.validate_answer_value(123)

    def test_validate_required_and_optional_empty(self):
        # question_1 is required multiline text.
        with self.assertRaises(ValidationError):
            self.question_1.validate_answer_value('')
        with self.assertRaises(ValidationError):
            self.question_1.validate_answer_value(None)
        optional = self.Question.create({
            'name': 'Optional Text', 'business_id': self.business_1.id,
            'question_type': 'text'})
        self.assertTrue(optional.validate_answer_value(''))
        self.assertTrue(optional.validate_answer_value(None))
        self.assertTrue(optional.validate_answer_value('hello'))

    def test_validate_dropdown_answers(self):
        self.assertTrue(self.question_2.validate_answer_value('WhatsApp'))
        with self.assertRaises(ValidationError):
            self.question_2.validate_answer_value('Carrier pigeon')

    def test_validate_yesno_answers(self):
        question = self.Question.create({
            'name': 'First visit?', 'business_id': self.business_1.id,
            'question_type': 'yesno', 'is_required': True})
        self.assertTrue(question.validate_answer_value(True))
        self.assertTrue(question.validate_answer_value(False))
        with self.assertRaises(ValidationError):
            question.validate_answer_value('yes')
        with self.assertRaises(ValidationError):
            question.validate_answer_value(1)

    # --- security ---------------------------------------------------------
    def test_manager_crud_on_assigned_business_questions(self):
        question = self.Question.with_user(self.manager_1).create({
            'name': 'Managed Question',
            'business_id': self.business_1.id,
            'service_ids': [(6, 0, [self.service_1.id])],
        })
        question.with_user(self.manager_1).write({'sequence': 5})
        self.assertEqual(question.sequence, 5)

    def test_manager_cannot_access_other_business_questions(self):
        with self.assertRaises(AccessError):
            self.question_2.with_user(self.manager_1).read(['name'])
        with self.assertRaises(AccessError):
            self.question_2.with_user(self.manager_1).write({'name': 'X'})
        with self.assertRaises(AccessError):
            with self.cr.savepoint():
                self.Question.with_user(self.manager_1).create({
                    'name': 'Intrusion',
                    'business_id': self.business_2.id,
                })
        self.assertEqual(
            self.Question.with_user(self.manager_1).search([]),
            self.question_1)

    def test_reader_read_only_access(self):
        self.assertEqual(
            self.question_1.with_user(self.plain_user).name,
            'Any allergies?')
        with self.assertRaises(AccessError):
            self.question_1.with_user(self.plain_user).write({'name': 'X'})
        with self.assertRaises(AccessError):
            self.question_1.with_user(self.plain_user).unlink()
        with self.assertRaises(AccessError):
            self.question_2.with_user(self.plain_user).read(['name'])

    def test_multi_business_manager_access(self):
        self.business_2.write({'manager_user_ids': [(4, self.manager_1.id)]})
        self.assertEqual(
            set(self.Question.with_user(self.manager_1).search([]).ids),
            {self.question_1.id, self.question_2.id})

    def test_admin_access_all_questions(self):
        admin = self.env.ref('base.user_admin')
        self.assertEqual(
            set(self.Question.with_user(admin).search([]).ids),
            {self.question_1.id, self.question_2.id})

    def test_unassigned_user_no_access(self):
        outsider = new_test_user(self.env, login='q_outsider')
        with self.assertRaises(AccessError):
            self.question_1.with_user(outsider).read(['name'])

    def test_question_unlink_policy(self):
        with self.assertRaises(AccessError):
            self.question_2.with_user(self.manager_1).unlink()
        own = self.Question.with_user(self.manager_1).create({
            'name': 'Disposable Question',
            'business_id': self.business_1.id,
        })
        with self.assertRaises(AccessError):
            own.with_user(self.manager_1).unlink()
        self.assertTrue(self.Question.search([('id', '=', own.id)]))
        # Archive/restore remains available to the manager.
        own.with_user(self.manager_1).write({'active': False})
        self.assertFalse(self.Question.search([('id', '=', own.id)]))
        own.with_user(self.manager_1).write({'active': True})
        self.assertEqual(self.Question.search([('id', '=', own.id)]), own)

    def test_admin_can_unlink_question(self):
        question = self.Question.create({
            'name': 'Admin Disposable Question',
            'business_id': self.business_1.id,
        })
        admin = self.env.ref('base.user_admin')
        question.with_user(admin).unlink()
        self.assertFalse(
            self.Question.search([('id', '=', question.id)]))

    # --- archive ------------------------------------------------------------
    def test_question_archive_behaviour(self):
        self.question_1.write({'active': False})
        self.assertFalse(
            self.Question.search([('id', '=', self.question_1.id)]))
        self.assertEqual(
            self.Question.with_context(active_test=False).search(
                [('id', '=', self.question_1.id)]),
            self.question_1)
