# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class AppointmentQuestion(models.Model):
    """Custom customer question for bookings (PRD §11.5).

    One question record is reusable across multiple services of the
    same business (``service_ids``). Answers are persisted by
    ``appointment.answer`` (keyed by ``booking_id``, PRD §11.6), which
    reuses :meth:`validate_answer_value` so the booking stage enforces
    exactly the same server-side rules. Answers snapshot the question
    name and type, so editing or archiving a question never rewrites
    historical responses.

    ``sequence`` is an implementation addition (the PRD does not list
    an ordering field) following standard Odoo conventions.
    """
    _name = 'appointment.question'
    _description = 'Appointment Booking Question'
    _order = 'sequence, name, id'
    _check_company_auto = True

    name = fields.Char(required=True)
    question_type = fields.Selection(
        [('text', 'Text'),
         ('multiline_text', 'Multiline Text'),
         ('dropdown', 'Dropdown'),
         ('yesno', 'Yes/No')],
        required=True, default='text')
    is_required = fields.Boolean()
    selection_options = fields.Text(
        help="For Dropdown questions: one option per line. Shown to "
             "customers as the selectable values.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

    business_id = fields.Many2one(
        'appointment.business', required=True, ondelete='cascade',
        check_company=True, index=True)
    company_id = fields.Many2one(
        'res.company', related='business_id.company_id', store=True,
        readonly=True)
    service_ids = fields.Many2many(
        'appointment.service', string='Services',
        relation='knk_question_service_rel',
        column1='question_id', column2='service_id')

    @api.constrains('service_ids', 'business_id')
    def _check_service_business(self):
        """Linked services must belong to the question's business."""
        for question in self:
            for service in question.service_ids:
                if service.business_id != question.business_id:
                    raise ValidationError(_(
                        "Linked services must belong to the same "
                        "business as the question."))

    @api.constrains('question_type', 'selection_options')
    def _check_selection_options(self):
        """Dropdown questions must define at least one option."""
        for question in self:
            if question.question_type == 'dropdown' \
                    and not question._get_selection_options():
                raise ValidationError(_(
                    "Dropdown questions require at least one selection "
                    "option (one per line)."))

    def _get_selection_options(self):
        """Selection options as a list of non-empty lines."""
        return [line.strip() for line in (self.selection_options or '').splitlines()
                if line.strip()]

    def validate_answer_value(self, value):
        """Validate one customer answer against this question.

        Reusable by the future booking service when answers are
        persisted (PRD §11.6). Rules: a required question rejects
        empty answers; an optional question accepts empty; text types
        require strings; dropdown values must be listed options;
        yes/no requires a real boolean. Options configured on
        non-dropdown types are ignored. Returns True when valid.
        """
        self.ensure_one()
        if value is None or value == '':
            if self.is_required:
                raise ValidationError(_(
                    "An answer is required for question '%s'.", self.name))
            return True
        if self.question_type in ('text', 'multiline_text'):
            if not isinstance(value, str):
                raise ValidationError(_(
                    "Answer for question '%s' must be text.", self.name))
        elif self.question_type == 'dropdown':
            if value not in self._get_selection_options():
                raise ValidationError(_(
                    "Answer for question '%s' must be one of the "
                    "configured options.", self.name))
        elif self.question_type == 'yesno':
            if not isinstance(value, bool):
                raise ValidationError(_(
                    "Answer for question '%s' must be Yes or No.", self.name))
        return True
