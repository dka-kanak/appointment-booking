# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class AppointmentServiceCategory(models.Model):
    """Service category within a business (PRD §4.4).

    Categories are business-scoped: ``business_id`` is required and
    ``company_id`` is derived from it (stored related) so automatic
    company-consistency checks (``_check_company_auto``) apply.
    Isolation is enforced by ``ir.access`` permissions on the
    business's manager assignment (see ``security/ir.access.csv``).
    """
    _name = 'appointment.service.category'
    _description = 'Appointment Service Category'
    _order = 'sequence, name, id'
    _check_company_auto = True

    # Step 6B/L2: no unique index on name — the PRD does not require
    # category-name uniqueness (only service *code* is unique, §4.3).
    name = fields.Char(required=True)
    description = fields.Text()
    image = fields.Image("Image")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

    business_id = fields.Many2one(
        'appointment.business', required=True, ondelete='cascade',
        check_company=True, index=True)
    company_id = fields.Many2one(
        'res.company', related='business_id.company_id', store=True,
        readonly=True)
