# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class AppointmentService(models.Model):
    """Bookable service offered by a business (PRD §4.3, §11.2).

    Deferred relationships (planned later stages, not faked here):
    - Booking questions — the ``appointment.question`` model
      (question/answer step).
    Duration/buffer/slot-interval values are expressed in **minutes**
    (unit proposal recorded in the Step 6 report; the PRD names the
    fields without units).
    """
    _name = 'appointment.service'
    _description = 'Appointment Service'
    _order = 'name, id'
    _check_company_auto = True

    _unique_code_per_business = models.UniqueIndex(
        '(business_id, code)',
        "A service with the same code already exists for this business.",
    )

    name = fields.Char(required=True)
    code = fields.Char(help="Unique service reference within the business (PRD §4.3).")
    image = fields.Image("Image")
    description = fields.Text()
    location = fields.Char(help="Where the service is provided (PRD §4.3).")

    business_id = fields.Many2one(
        'appointment.business', required=True, ondelete='cascade',
        check_company=True, index=True)
    company_id = fields.Many2one(
        'res.company', related='business_id.company_id', store=True,
        readonly=True)
    category_id = fields.Many2one(
        'appointment.service.category', ondelete='set null',
        check_company=True, index=True)

    duration = fields.Integer(
        required=True, default=30,
        help="Total service duration in minutes.")
    slot_interval = fields.Integer(
        default=0,
        help="Slot generation interval in minutes. 0 means the effective "
             "interval equals the service duration (Step 6B/L1); the "
             "stored value stays 0 and is interpreted by the booking engine.")
    buffer_before = fields.Integer(
        default=0, help="Preparation time before the service, in minutes.")
    buffer_after = fields.Integer(
        default=0, help="Cleanup/rest time after the service, in minutes.")

    price = fields.Monetary(
        currency_field='currency_id',
        help="Service price, always taken from Odoo (never trusted from the client).")
    # Step 6B/M1: currency defaults from the *business* (PRD §4.3
    # "Business currency"), filled server-side in create() when not
    # explicitly supplied — never silently overwriting an explicit value.
    currency_id = fields.Many2one(
        'res.currency', required=True)

    # Selection values are an implementation proposal mapping PRD §9's
    # paid modes (pay at business / full advance / partial advance).
    advance_payment_type = fields.Selection(
        [('none', 'No Advance Payment'),
         ('full', 'Full Advance Payment'),
         ('percentage', 'Partial Advance (Percentage)'),
         ('fixed', 'Partial Advance (Fixed Amount)')],
        default='none', required=True)
    # Step 6B/M2: percentage is a Float (never Monetary, whose currency
    # rounding corrupts percentages); amount stays Monetary for 'fixed'.
    # Semantics: 'none' = pay at business (both fields ignored);
    # 'full' = full service price due as advance (both fields ignored);
    # 'percentage' = advance_payment_percentage of the price;
    # 'fixed' = advance_payment_amount in the service currency.
    advance_payment_percentage = fields.Float(
        digits=(16, 2), default=0.0,
        help="Advance payment as a percentage of the service price "
             "(0-100); used only when advance_payment_type is 'percentage'.")
    advance_payment_amount = fields.Monetary(
        currency_field='currency_id', default=0.0,
        help="Fixed advance amount in the service currency; used only "
             "when advance_payment_type is 'fixed'.")

    # Step 7: staff assignment (PRD §4.3 Assigned Staff). Inverse side
    # is appointment.staff.service_ids (same relation table).
    staff_ids = fields.Many2many(
        'appointment.staff', string='Assigned Staff',
        relation='knk_service_staff_rel',
        column1='service_id', column2='staff_id')

    # Step 8: booking questions for this service (inverse side of
    # appointment.question.service_ids, same relation table).
    question_ids = fields.Many2many(
        'appointment.question', string='Booking Questions',
        relation='knk_question_service_rel',
        column1='service_id', column2='question_id')

    @api.constrains('question_ids', 'business_id')
    def _check_question_business(self):
        """Linked questions must belong to the same business."""
        for service in self:
            for question in service.question_ids:
                if question.business_id != service.business_id:
                    raise ValidationError(_(
                        "Linked questions must belong to the same "
                        "business as the service."))

    booking_enabled = fields.Boolean(default=True)
    active = fields.Boolean(default=True)

    @api.constrains('staff_ids', 'business_id')
    def _check_staff_business(self):
        """Assigned staff must belong to the same business as the service."""
        for service in self:
            for staff in service.staff_ids:
                if staff.business_id != service.business_id:
                    raise ValidationError(_(
                        "Assigned staff must belong to the same "
                        "business as the service."))

    @api.constrains('category_id', 'business_id')
    def _check_category_business(self):
        """A category must belong to the same business as the service.

        Company-level check_company alone is insufficient: two
        businesses can share a company, and cross-business category
        references must still be rejected (PRD §12 isolation).
        """
        for service in self:
            if service.category_id \
                    and service.category_id.business_id != service.business_id:
                raise ValidationError(_(
                    "The service category must belong to the same "
                    "business as the service."))

    @api.constrains('duration')
    def _check_duration(self):
        if self.filtered(lambda service: not service.duration or service.duration <= 0):
            raise ValidationError(_("Service duration must be positive."))

    def _get_allowed_payment_option_codes(self):
        """Return the payment option codes this service permits.

        The active contract defines no service-level payment requirement or
        restriction field (PRD §9.5). Legacy advance-payment fields are
        compatibility-only and do not restrict payment options. This
        server-side hook keeps business/service DTO derivation and booking
        creation aligned if an approved service-level restriction is added.
        """
        self.ensure_one()
        return {'online', 'pay_at_business'}

    def _effective_buffers(self, business=None):
        """Return the ``(before, after)`` buffer minutes used by this service.

        Approved decision: service buffers are authoritative. The business
        ``default_buffer`` is used only when *both* service buffers are zero;
        there is no per-side fallback (an explicit zero stays zero).
        """
        self.ensure_one()
        if self.buffer_before or self.buffer_after:
            return (
                max(0, self.buffer_before or 0),
                max(0, self.buffer_after or 0),
            )
        business = business or self.business_id
        default = max(0, (business.default_buffer or 0)) if business else 0
        return default, default

    @api.constrains('buffer_before', 'buffer_after', 'slot_interval')
    def _check_non_negative_durations(self):
        for service in self:
            if service.buffer_before < 0 or service.buffer_after < 0 \
                    or service.slot_interval < 0:
                raise ValidationError(_(
                    "Buffers and slot interval cannot be negative."))

    @api.constrains('price', 'advance_payment_amount',
                    'advance_payment_percentage', 'advance_payment_type')
    def _check_amounts(self):
        for service in self:
            if service.price < 0:
                raise ValidationError(_("Service price cannot be negative."))
            if service.advance_payment_amount < 0:
                raise ValidationError(_(
                    "Advance payment amount cannot be negative."))
            if service.advance_payment_type == 'percentage':
                if service.advance_payment_percentage < 0:
                    raise ValidationError(_(
                        "Advance payment percentage cannot be negative."))
                if service.advance_payment_percentage > 100:
                    raise ValidationError(_(
                        "Advance payment percentage cannot exceed 100."))

    @api.model_create_multi
    def create(self, vals_list):
        # Step 6B/M1: fill currency from the business when the caller
        # did not explicitly supply one (ORM and UI alike); an explicit
        # currency_id is always preserved.
        for vals in vals_list:
            if not vals.get('currency_id') and vals.get('business_id'):
                business = self.env['appointment.business'].browse(
                    vals['business_id'])
                if business.currency_id:
                    vals['currency_id'] = business.currency_id.id
        return super().create(vals_list)

    @api.onchange('business_id')
    def _onchange_business_id_currency(self):
        # UI convenience only (server-side defaulting lives in create()):
        # offer the newly selected business's currency.
        if self.business_id:
            self.currency_id = self.business_id.currency_id
