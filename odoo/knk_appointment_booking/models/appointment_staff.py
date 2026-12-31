# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class AppointmentStaff(models.Model):
    """Staff member of a business (PRD §4.5, §11.3).

    Schedule architecture: working hours are **not** duplicated here.
    ``working_schedule_id`` reuses the existing ``resource.calendar``
    model — weekly attendances define working days/intervals, gaps
    between intervals are breaks (lunch/tea), missing weekdays are
    weekly offs, and ``resource.calendar.leaves`` on that calendar
    records leave/unavailable periods. This staff schedule is
    individual and distinct from the business-level default schedule
    (``appointment.business.working_schedule_id``); the availability
    engine (later step) resolves staff availability from the staff
    member's own schedule and falls back to the business schedule.

    Deferred (documented, not faked):
    - ``employee_id`` (``hr.employee``): the core module stays free of
      the optional ``hr`` dependency; an optional HR integration
      module can add this link later (PRD §11.3 "where appropriate").
    """
    _name = 'appointment.staff'
    _description = 'Appointment Staff'
    _order = 'name, id'
    _check_company_auto = True

    name = fields.Char(required=True)
    profile_image = fields.Image("Profile Image")
    description = fields.Text(string="Description/Bio")
    specialization = fields.Char(
        string="Specialization",
        help="Professional specialization shown to customers when set "
             "(PRD §4.5, §5.9).")
    experience_years = fields.Integer(
        string="Experience (Years)",
        help="Years of professional experience shown to customers when "
             "set. Must not be negative.")
    phone = fields.Char(string="Contact Number")
    email = fields.Char()

    business_id = fields.Many2one(
        'appointment.business', required=True, ondelete='cascade',
        check_company=True, index=True)
    company_id = fields.Many2one(
        'res.company', related='business_id.company_id', store=True,
        readonly=True)

    # Existing Odoo resource/user links (reuse, no duplicate data).
    resource_id = fields.Many2one(
        'resource.resource', string='Resource', ondelete='set null',
        check_company=True,
        help="Optional existing resource record for this staff member.")
    user_id = fields.Many2one(
        'res.users', string='Odoo User', ondelete='set null',
        help="Optional internal Odoo user linked to this staff member.")

    # Inverse side of appointment.service.staff_ids (same relation).
    service_ids = fields.Many2many(
        'appointment.service', string='Assigned Services',
        relation='knk_service_staff_rel',
        column1='staff_id', column2='service_id')

    working_schedule_id = fields.Many2one(
        'resource.calendar', string='Working Schedule',
        ondelete='set null', check_company=True,
        help="This staff member's individual working schedule "
             "(resource calendar). Distinct from the business-level "
             "default working schedule.")

    booking_enabled = fields.Boolean(
        default=True, string="Online Booking Enabled",
        help="Whether customers can book appointments with this staff member online.")
    active = fields.Boolean(default=True)

    @api.constrains('experience_years')
    def _check_experience_years(self):
        for staff in self:
            if staff.experience_years and staff.experience_years < 0:
                raise ValidationError(_(
                    "Experience (years) cannot be negative."))

    @api.constrains('service_ids', 'business_id')
    def _check_service_business(self):
        """Assigned services must belong to the same business."""
        for staff in self:
            for service in staff.service_ids:
                if service.business_id != staff.business_id:
                    raise ValidationError(_(
                        "Assigned services must belong to the same "
                        "business as the staff member."))
