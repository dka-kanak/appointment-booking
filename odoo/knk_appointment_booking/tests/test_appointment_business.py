# Part of Odoo. See LICENSE file for full copyright and licensing details.

from psycopg2 import IntegrityError

from odoo import SUPERUSER_ID
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user


class TestAppointmentBusiness(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Business = cls.env['appointment.business']
        cls.group_user = cls.env.ref('knk_appointment_booking.group_appointment_user')
        cls.group_manager = cls.env.ref(
            'knk_appointment_booking.group_appointment_manager')

        cls.manager_1 = new_test_user(
            cls.env, login='appt_manager_1', groups='knk_appointment_booking.group_appointment_manager')
        cls.manager_2 = new_test_user(
            cls.env, login='appt_manager_2', groups='knk_appointment_booking.group_appointment_manager')
        cls.plain_user = new_test_user(
            cls.env, login='appt_plain_user', groups='knk_appointment_booking.group_appointment_user')

        cls.business_1 = cls.Business.create({
            'name': 'Business One',
            'manager_user_ids': [(6, 0, [cls.manager_1.id])],
        })
        cls.business_2 = cls.Business.create({
            'name': 'Business Two',
            'manager_user_ids': [(6, 0, [cls.manager_2.id])],
        })

    # --- creation & defaults -------------------------------------------
    def test_business_creation_defaults(self):
        self.assertTrue(self.business_1.company_id)
        self.assertTrue(self.business_1.currency_id)
        self.assertTrue(self.business_1.active)
        self.assertTrue(self.business_1.booking_enabled)

    def test_name_required(self):
        with self.assertRaises(IntegrityError):
            with self.cr.savepoint():
                self.Business.create({})

    # --- manager assignment access -------------------------------------
    def test_manager_can_access_assigned_business(self):
        record = self.business_1.with_user(self.manager_1)
        self.assertEqual(record.name, 'Business One')
        record.write({'phone': '123'})
        self.assertEqual(record.phone, '123')

    def test_manager_cannot_access_other_business(self):
        with self.assertRaises(AccessError):
            self.business_2.with_user(self.manager_1).read(['name'])
        # Search must not leak the other business either.
        found = self.Business.with_user(self.manager_1).search([])
        self.assertEqual(found, self.business_1)

    def test_manager_cannot_modify_other_business(self):
        with self.assertRaises(AccessError):
            self.business_2.with_user(self.manager_1).write({'phone': '999'})

    def test_manager_multi_business_assignment(self):
        self.business_2.write({'manager_user_ids': [(4, self.manager_1.id)]})
        self.assertEqual(
            self.Business.with_user(self.manager_1).search([]),
            self.business_1 + self.business_2)

    def test_manager_create_requires_self_assignment(self):
        with self.assertRaises(AccessError):
            with self.cr.savepoint():
                self.Business.with_user(self.manager_1).create({
                    'name': 'Unguarded Business',
                })
        created = self.Business.with_user(self.manager_1).create({
            'name': 'Guarded Business',
            'manager_user_ids': [(6, 0, [self.manager_1.id])],
        })
        self.assertIn(self.manager_1.id, created.manager_user_ids.ids)

    # --- unassigned internal user --------------------------------------
    def test_unassigned_user_cannot_access_businesses(self):
        with self.assertRaises(AccessError):
            self.business_1.with_user(self.plain_user).read(['name'])
        self.assertFalse(self.Business.with_user(self.plain_user).search([]))

    def test_assigned_read_only_user_can_read_but_not_write(self):
        # Step 6B/H1: a pure Appointment User assigned via the dedicated
        # reader field reads the business but cannot write it.
        self.business_1.write({'user_user_ids': [(4, self.plain_user.id)]})
        record = self.business_1.with_user(self.plain_user)
        self.assertEqual(record.name, 'Business One')
        with self.assertRaises(AccessError):
            record.write({'phone': '1'})

    def test_reader_assignment_validation(self):
        portal_user = new_test_user(
            self.env, login='appt_reader_portal', groups='base.group_portal')
        with self.assertRaises(ValidationError):
            self.business_1.write({'user_user_ids': [(4, portal_user.id)]})
        outsider = new_test_user(self.env, login='appt_reader_outsider')
        with self.assertRaises(ValidationError):
            self.business_1.write({'user_user_ids': [(4, outsider.id)]})

    def test_reader_does_not_count_as_manager(self):
        self.business_1.write({'user_user_ids': [(4, self.plain_user.id)]})
        # Sole manager still cannot leave: the reader is not a manager.
        with self.assertRaises(ValidationError):
            self.business_1.with_user(self.manager_1).write(
                {'manager_user_ids': [(3, self.manager_1.id)]})
        # Removing the reader does not affect the manager assignment.
        self.business_1.write(
            {'user_user_ids': [(3, self.plain_user.id)]})
        self.assertEqual(self.business_1.manager_user_ids, self.manager_1)

    # --- assignment hardening (Step 4B: F2) -----------------------------
    def test_cannot_assign_portal_user_as_manager(self):
        portal_user = new_test_user(
            self.env, login='appt_portal', groups='base.group_portal')
        self.assertTrue(portal_user.share)
        with self.assertRaises(ValidationError):
            self.business_1.with_user(self.manager_1).write(
                {'manager_user_ids': [(4, portal_user.id)]})

    def test_cannot_assign_internal_user_without_manager_group(self):
        with self.assertRaises(ValidationError):
            self.business_1.with_user(self.manager_1).write(
                {'manager_user_ids': [(4, self.plain_user.id)]})

    def test_manager_cannot_remove_last_manager(self):
        # business_1's sole manager is manager_1: neither unlink-self
        # nor clear-all may orphan it.
        with self.assertRaises(ValidationError):
            self.business_1.with_user(self.manager_1).write(
                {'manager_user_ids': [(3, self.manager_1.id)]})
        with self.assertRaises(ValidationError):
            self.business_1.with_user(self.manager_1).write(
                {'manager_user_ids': [(6, 0, [])]})
        with self.assertRaises(ValidationError):
            self.business_1.with_user(self.manager_1).write(
                {'manager_user_ids': [(5, 0, 0)]})

    def test_manager_replace_all_keeps_remaining_manager(self):
        business = self.Business.create({
            'name': 'ReplaceAll Business',
            'manager_user_ids': [(6, 0, [self.manager_1.id, self.manager_2.id])],
        })
        business.with_user(self.manager_1).write(
            {'manager_user_ids': [(6, 0, [self.manager_2.id])]})
        self.assertEqual(business.manager_user_ids, self.manager_2)

    def test_ordered_unlink_then_link_same_manager(self):
        business = self.Business.create({
            'name': 'Ordered Business',
            'manager_user_ids': [(6, 0, [self.manager_1.id, self.manager_2.id])],
        })
        # Sequential semantics: unlink then re-link the same manager
        # leaves the assignment unchanged and must be allowed.
        business.with_user(self.manager_1).write(
            {'manager_user_ids': [(3, self.manager_1.id), (4, self.manager_1.id)]})
        self.assertEqual(
            set(business.manager_user_ids.ids),
            {self.manager_1.id, self.manager_2.id})

    def test_multi_record_write_cannot_orphan_one_business(self):
        business_a = self.Business.create({
            'name': 'Multi A',
            'manager_user_ids': [(6, 0, [self.manager_1.id])],
        })
        business_b = self.Business.create({
            'name': 'Multi B',
            'manager_user_ids': [(6, 0, [self.manager_1.id, self.manager_2.id])],
        })
        # Same vals for both records: business_a would be orphaned, so
        # the whole write must fail and leave both records unchanged.
        with self.assertRaises(ValidationError):
            (business_a + business_b).with_user(self.manager_1).write(
                {'manager_user_ids': [(3, self.manager_1.id)]})
        self.assertEqual(business_a.manager_user_ids, self.manager_1)
        self.assertEqual(
            set(business_b.manager_user_ids.ids),
            {self.manager_1.id, self.manager_2.id})

    def test_plain_id_list_and_recordset_assignment_forms(self):
        business = self.Business.create({
            'name': 'Forms Business',
            'manager_user_ids': [(6, 0, [self.manager_1.id, self.manager_2.id])],
        })
        # Recordset form = the resulting assignment itself (manager_1
        # stays assigned, so the write is permitted).
        business.with_user(self.manager_1).write(
            {'manager_user_ids': self.manager_1})
        self.assertEqual(business.manager_user_ids, self.manager_1)
        # Plain ID list form = replace-all (core semantics).
        business.with_user(self.manager_1).write(
            {'manager_user_ids': [self.manager_2.id]})
        self.assertEqual(business.manager_user_ids, self.manager_2)

    def test_malformed_manager_command_rejected_clearly(self):
        with self.assertRaises(ValidationError):
            self.business_1.with_user(self.manager_1).write(
                {'manager_user_ids': [(99, 0, 0)]})

    def test_manager_can_replace_self_if_replacement_remains(self):
        business = self.Business.create({
            'name': 'Shared Business',
            'manager_user_ids': [(6, 0, [self.manager_1.id, self.manager_2.id])],
        })
        business.with_user(self.manager_1).write(
            {'manager_user_ids': [(3, self.manager_1.id)]})
        self.assertEqual(business.manager_user_ids, self.manager_2)
        self.assertNotIn(
            business.id,
            self.Business.with_user(self.manager_1).search([]).ids)

    def test_admin_can_manage_assignments_including_orphan(self):
        # Exercise the base.group_system (System Administrator) pathway
        # explicitly, separately from any superuser bypass.
        admin = self.env.ref('base.user_admin')
        business = self.business_1.with_user(admin)
        business.write({'manager_user_ids': [(6, 0, [self.manager_2.id])]})
        self.assertEqual(business.manager_user_ids, self.manager_2)
        # Recovery path: an admin may also clear all managers.
        business.write({'manager_user_ids': [(6, 0, [])]})
        self.assertFalse(business.manager_user_ids)

    def test_superuser_can_manage_assignments(self):
        # Superuser pathway (SUPERUSER_ID) is distinct from group_system.
        business = self.Business.with_user(SUPERUSER_ID).create({
            'name': 'Superuser Business',
            'manager_user_ids': [(6, 0, [self.manager_1.id])],
        })
        business.with_user(SUPERUSER_ID).write(
            {'manager_user_ids': [(6, 0, [])]})
        self.assertFalse(business.manager_user_ids)

    # --- company reassignment hardening (Step 4B: F3) -------------------
    def test_manager_cannot_change_company(self):
        other_company = self.env['res.company'].create({'name': 'Other Co'})
        with self.assertRaises(ValidationError):
            self.business_1.with_user(self.manager_1).write(
                {'company_id': other_company.id})

    def test_admin_can_change_company(self):
        other_company = self.env['res.company'].create({'name': 'Other Co'})
        admin = self.env.ref('base.user_admin')
        self.business_1.with_user(admin).write(
            {'company_id': other_company.id})
        self.assertEqual(self.business_1.company_id, other_company)

    def test_manager_cannot_create_in_other_company(self):
        other_company = self.env['res.company'].create({'name': 'Other Co'})
        with self.assertRaises(ValidationError):
            self.Business.with_user(self.manager_1).create({
                'name': 'Foreign Business',
                'company_id': other_company.id,
                'manager_user_ids': [(6, 0, [self.manager_1.id])],
            })

    # --- unlink policy (Step 8B: managers archive-only) ----------------
    def test_manager_cannot_unlink_other_business(self):
        with self.assertRaises(AccessError):
            self.business_2.with_user(self.manager_1).unlink()

    def test_manager_cannot_unlink_own_assigned_business(self):
        business = self.Business.create({
            'name': 'Protected Business',
            'manager_user_ids': [(6, 0, [self.manager_1.id])],
        })
        with self.assertRaises(AccessError):
            business.with_user(self.manager_1).unlink()
        # Record still exists and manager CRUD (except unlink) works.
        self.assertTrue(self.Business.search([('id', '=', business.id)]))
        business.with_user(self.manager_1).write({'phone': '555'})
        self.assertEqual(business.phone, '555')

    def test_manager_can_archive_and_restore_business(self):
        business = self.business_1.with_user(self.manager_1)
        business.write({'active': False})
        self.assertFalse(self.Business.with_user(self.manager_1).search(
            [('id', '=', self.business_1.id)]))
        self.assertEqual(
            self.Business.with_user(self.manager_1).with_context(
                active_test=False).search([('id', '=', self.business_1.id)]),
            self.business_1)
        business.write({'active': True})
        self.assertEqual(
            self.Business.with_user(self.manager_1).search(
                [('id', '=', self.business_1.id)]),
            self.business_1)

    def test_admin_can_unlink_business(self):
        business = self.Business.create({
            'name': 'Admin Disposable Business',
            'manager_user_ids': [(6, 0, [self.manager_1.id])],
        })
        admin = self.env.ref('base.user_admin')
        business.with_user(admin).unlink()
        self.assertFalse(self.Business.search([('id', '=', business.id)]))

    # --- users without any Appointment Booking group --------------------
    def test_user_without_appointment_group_has_no_access(self):
        outsider = new_test_user(self.env, login='appt_no_group')
        self.assertFalse(
            outsider.has_group('knk_appointment_booking.group_appointment_user'))
        with self.assertRaises(AccessError):
            self.business_1.with_user(outsider).read(['name'])

    # --- system administrator -------------------------------------------
    def test_admin_can_access_all_businesses(self):
        admin = self.env.ref('base.user_admin')
        found = self.Business.with_user(admin).search([])
        self.assertIn(self.business_1.id, found.ids)
        self.assertIn(self.business_2.id, found.ids)

    # --- consistency ----------------------------------------------------
    def test_state_must_belong_to_country(self):
        country_in = self.env.ref('base.in')
        state_us = self.env['res.country.state'].search(
            [('country_id', '=', self.env.ref('base.us'))], limit=1)
        if not state_us or not country_in:
            self.skipTest('Country/state demo data not available')
        with self.assertRaises(ValidationError):
            self.business_1.write({
                'country_id': country_in.id,
                'state_id': state_us.id,
            })

    def test_company_consistency_with_partner(self):
        other_company = self.env['res.company'].create({'name': 'Other Co'})
        other_partner = self.env['res.partner'].create({
            'name': 'Other Company Partner',
            'company_id': other_company.id,
        })
        # business_1 belongs to the main company; assigning a partner of
        # another company must be rejected specifically by check_company,
        # which raises UserError in Odoo 20 (orm/models.py _check_company).
        # Enabled server-side by _check_company_auto = True (Step 4C/R1).
        with self.assertRaises(UserError):
            self.business_1.write({'partner_id': other_partner.id})

    def test_valid_same_company_references_accepted(self):
        # Positive counterpart: same-company/shared references pass
        # _check_company (shared partner has company_id=False, allowed).
        partner = self.env['res.partner'].create({'name': 'Own Partner'})
        calendar = self.env.company.resource_calendar_id
        self.business_1.write({
            'partner_id': partner.id,
            'working_schedule_id': calendar.id,
        })
        self.assertEqual(self.business_1.partner_id, partner)
        self.assertEqual(self.business_1.working_schedule_id, calendar)
