# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import SUPERUSER_ID, api, fields, models, _
from odoo.exceptions import AccessError, ValidationError


class AppointmentAnswer(models.Model):
    """Customer answer to a custom booking question (PRD §11.6).

    Reuses :meth:`appointment.question.validate_answer_value` so the
    exact same server-side rules apply here and in the later booking
    submission step.

    Storage of ``answer_value`` (approved decision D6): Odoo 20's
    ``fields.Json`` stores the typed answer. Because the core ``Json``
    field converts *falsy* Python values (``False``, ``0``, ``''``) to
    SQL NULL, a bare ``False`` (a Yes/No "No") would be lost. The typed
    value is therefore stored in a one-key JSON object::

        {"value": <typed value>}

    ``answer_text`` always holds the human-readable rendering, and it is
    always derived from the validated typed value: a caller-supplied
    ``answer_text`` is ignored (on create and on write), so the two
    representations can never diverge. Clearing an optional answer also
    clears its text. :meth:`get_typed_value` returns the typed value for
    consumers (booking service / API stage).

    Snapshot fields ``question_name`` and ``question_type`` preserve
    the question as it was answered; editing or archiving the question
    never rewrites historical answers. Non-admin users cannot overwrite
    these snapshots directly (the snapshots are refreshed only when the
    answer is legitimately moved to another question).

    Deletion rules: an answer cascades only when its own booking is
    deleted (administrator-only deletion), while deleting a referenced
    question is blocked by ``ondelete='restrict'``.
    """
    _name = 'appointment.answer'
    _description = 'Appointment Question Answer'
    _order = 'booking_id, id'

    _unique_answer_per_question = models.UniqueIndex(
        '(booking_id, question_id)',
        "Only one answer per question is allowed for a booking.",
    )

    booking_id = fields.Many2one(
        'appointment.booking', string='Booking', required=True,
        ondelete='cascade', index=True)
    question_id = fields.Many2one(
        'appointment.question', string='Question', required=True,
        ondelete='restrict', index=True)
    # Historical snapshots (D7).
    question_name = fields.Char(string='Question Name (Snapshot)', readonly=True)
    question_type = fields.Char(string='Question Type (Snapshot)', readonly=True)
    answer_text = fields.Text(
        help="Human-readable answer (text, selected option, or Yes/No).")
    answer_value = fields.Json(
        help="Typed answer, stored as {'value': <typed value>} so that "
             "boolean False survives Odoo 20's Json falsy handling.")

    # --- Helpers ------------------------------------------------------
    def _is_system_admin(self):
        if self.env.uid == SUPERUSER_ID:
            return True
        return self.env.user.has_group('base.group_system')

    @api.model
    def _pack_value(self, value):
        """Store a typed value in a JSON object (see class docstring)."""
        return {'value': value}

    def get_typed_value(self):
        """Return the typed answer value (unwrap the JSON envelope).

        A missing/NULL stored value returns ``None`` (distinct from a real
        Yes/No ``False``, which is always stored as ``{"value": false}``).
        """
        self.ensure_one()
        value = self.answer_value
        if value is False or value is None:
            return None
        if isinstance(value, dict) and set(value) == {'value'}:
            return value['value']
        return value

    @api.model
    def _render_answer_text(self, question, value):
        if question.question_type == 'yesno':
            return _('Yes') if value else _('No')
        return str(value)

    @api.model
    def _check_booking_access(self, booking):
        """Non-admins may only answer bookings they can write."""
        if not self._is_system_admin():
            booking.check_access('write')

    @api.model
    def _validate_answer(self, booking, question, value):
        """Validate question membership, duplicates and value type."""
        if question not in booking.service_id.question_ids:
            raise ValidationError(_(
                "Question '%(question)s' does not belong to the service "
                "of this booking.", question=question.name))
        question.validate_answer_value(value)

    @api.model
    def _is_empty_value(self, value):
        # ``False`` is a valid Yes/No answer, so only None and '' are empty.
        return value is None or value == ''

    # --- CRUD ---------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        Booking = self.env['appointment.booking']
        Question = self.env['appointment.question']
        prepared = []
        seen = set()
        for vals in vals_list:
            booking_id = vals.get('booking_id')
            question_id = vals.get('question_id')
            # Leave missing required references to the database: this keeps
            # the usual IntegrityError behaviour for malformed records.
            if not booking_id or not question_id:
                prepared.append(vals)
                continue
            booking = Booking.browse(booking_id)
            question = Question.browse(question_id)
            self._check_booking_access(booking)

            key = (booking.id, question.id)
            if key in seen or self.search_count([
                    ('booking_id', '=', booking.id),
                    ('question_id', '=', question.id)]):
                raise ValidationError(_(
                    "An answer for question '%(question)s' already exists "
                    "for this booking.", question=question.name))
            seen.add(key)

            value = vals.get('answer_value')
            self._validate_answer(booking, question, value)
            if self._is_empty_value(value):
                # Optional empty answers must not create empty rows.
                # (A required empty answer already raised above.)
                continue

            vals = dict(vals)
            # Snapshots and the human-readable text always come from the
            # real question and the validated typed value; caller values
            # are ignored so they cannot be forged.
            vals['question_name'] = question.name
            vals['question_type'] = question.question_type
            vals['answer_value'] = self._pack_value(value)
            vals['answer_text'] = self._render_answer_text(question, value)
            prepared.append(vals)
        return super().create(prepared)

    def write(self, vals):
        Booking = self.env['appointment.booking']
        Question = self.env['appointment.question']
        vals = dict(vals)
        is_admin = self._is_system_admin()

        # ``answer_text`` is never caller-controlled: it is always derived
        # from the validated typed value below.
        vals.pop('answer_text', None)

        # Question snapshots can only be refreshed through a real question
        # change. A bare write is accepted as a no-op when it matches the
        # current value and rejected when it would actually change it.
        # Administrators keep full access.
        if 'question_id' in vals:
            vals.pop('question_name', None)
            vals.pop('question_type', None)
        elif not is_admin:
            for fname in ('question_name', 'question_type'):
                if fname not in vals:
                    continue
                if any((record[fname] or False) != (vals[fname] or False)
                       for record in self):
                    raise AccessError(_(
                        "The question snapshot fields of an answer cannot "
                        "be changed directly."))
                vals.pop(fname)

        for answer in self:
            answer_vals = dict(vals)
            booking = Booking.browse(
                answer_vals.get('booking_id', answer.booking_id.id))
            question = Question.browse(
                answer_vals.get('question_id', answer.question_id.id))
            # Cross-business hardening when moving an answer to another
            # booking (the ACL write domain is evaluated on the original
            # record only).
            if 'booking_id' in answer_vals:
                self._check_booking_access(booking)
            if 'booking_id' in answer_vals or 'question_id' in answer_vals:
                if question not in booking.service_id.question_ids:
                    raise ValidationError(_(
                        "Question '%(question)s' does not belong to the "
                        "service of this booking.", question=question.name))
                duplicate = self.search_count([
                    ('booking_id', '=', booking.id),
                    ('question_id', '=', question.id),
                    ('id', '!=', answer.id),
                ])
                if duplicate:
                    raise ValidationError(_(
                        "An answer for question '%(question)s' already "
                        "exists for this booking.", question=question.name))
                if 'question_id' in answer_vals:
                    answer_vals['question_name'] = question.name
                    answer_vals['question_type'] = question.question_type
            if 'answer_value' in answer_vals:
                value = answer_vals['answer_value']
                question.validate_answer_value(value)
                answer_vals['answer_value'] = self._pack_value(value)
                answer_vals['answer_text'] = (
                    '' if self._is_empty_value(value)
                    else self._render_answer_text(question, value))
            elif 'question_id' in answer_vals or 'booking_id' in answer_vals:
                # A moved answer must still be valid for its new question;
                # its text must follow the (possibly new) question type.
                typed = answer.get_typed_value()
                question.validate_answer_value(typed)
                if 'question_id' in answer_vals:
                    answer_vals['answer_text'] = (
                        '' if self._is_empty_value(typed)
                        else self._render_answer_text(question, typed))
            if answer_vals:
                super(AppointmentAnswer, answer).write(answer_vals)
        return True

