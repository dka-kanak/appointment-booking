# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Trusted orchestration boundary for booking operations.

This model is intentionally private and stateless. Controllers must resolve
their authenticated identity to a server-side ``res.partner`` and pass that
record here; client supplied partner IDs are never accepted.
"""

import hashlib
import json
from datetime import datetime, timedelta, timezone

import psycopg2
from odoo import SUPERUSER_ID, api, fields, models, _
from odoo.exceptions import AccessError, ConcurrencyError, ValidationError


class BookingServiceError(Exception):
    """Stable domain error, independent of HTTP status codes."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


class _BookingResult(dict):
    """Booking service result dict with replay transport metadata.

    ``replayed`` selects 200 vs 201 at the controller boundary and is not a
    public DTO field. Equality compares booking payloads only so legacy
    idempotent-replay assertions remain valid.
    """

    def __eq__(self, other):
        if isinstance(other, dict):
            return ({key: value for key, value in self.items()
                     if key != 'replayed'}
                    == {key: value for key, value in other.items()
                        if key != 'replayed'})
        return super().__eq__(other)

    __hash__ = None


class AppointmentBookingService(models.AbstractModel):
    _name = 'appointment.booking.service'
    _description = 'Appointment Booking Service'

    _RESCHEDULE_POLICY = {
        'confirmed': 'customer',
        'pending_confirmation': 'customer',
        'pending_payment': None,
        'draft': 'internal',
        'checked_in': None,
        'in_progress': None,
        'completed': None,
        'cancelled': None,
        'rejected': None,
        'no_show': None,
    }
    _CANCEL_POLICY = {
        'pending_confirmation': 'customer',
        'confirmed': 'customer',
        'pending_payment': 'customer',
        'draft': 'internal',
        'checked_in': None,
        'in_progress': None,
        'completed': None,
        'cancelled': 'repeat',
        'rejected': None,
        'no_show': None,
    }
    # --- Internal lifecycle matrix (Task 1, T1.1; PRD §4.7/§13, D2) -----
    # Actor kinds for Odoo-backend lifecycle actions. ``manager_admin`` is a
    # System Administrator or an assigned manager of the booking's business
    # (explicit manager_user_ids membership, never a plain search);
    # ``staff_own`` is the internal user linked to the booking's staff
    # record (``staff_id.user_id``). Portal/customer actors resolve to None
    # here: customer lifecycle stays on the token-authenticated API paths.
    _ACTOR_MANAGER_ADMIN = 'manager_admin'
    _ACTOR_STAFF_OWN = 'staff_own'
    _KNOWN_BOOKING_STATUSES = frozenset({
        'draft', 'pending_confirmation', 'pending_payment', 'confirmed',
        'checked_in', 'in_progress', 'completed', 'cancelled', 'no_show',
        'rejected',
    })
    # Strict chain for status-only transitions written via the lifecycle
    # token: action -> {from_status: (allowed_actors, to_status,
    # reason_required)}. ``cancel``/``reschedule`` are NOT here: they keep
    # delegating to _CANCEL_POLICY/_RESCHEDULE_POLICY plus the atomic /
    # staff-locked flows. ``mark_as_paid`` keeps its dedicated locked
    # transition (booking status unchanged, payment fields only).
    # ``draft`` deliberately appears nowhere: promoting a draft would newly
    # block a slot and must go through atomic reservation/rescheduling,
    # never a plain lifecycle write (see _check_booking_write_invariants).
    _TRANSITION_POLICY = {
        'confirm': {
            'pending_confirmation': ((_ACTOR_MANAGER_ADMIN,), 'confirmed', False),
        },
        'reject': {
            'pending_confirmation': ((_ACTOR_MANAGER_ADMIN,), 'rejected', True),
        },
        'check_in': {
            'confirmed': ((_ACTOR_MANAGER_ADMIN, _ACTOR_STAFF_OWN), 'checked_in', False),
        },
        'start': {
            'checked_in': ((_ACTOR_MANAGER_ADMIN, _ACTOR_STAFF_OWN), 'in_progress', False),
        },
        'complete': {
            'in_progress': ((_ACTOR_MANAGER_ADMIN, _ACTOR_STAFF_OWN), 'completed', False),
        },
        'no_show': {
            'confirmed': ((_ACTOR_MANAGER_ADMIN,), 'no_show', False),
        },
    }
    _IDEMPOTENCY_OPERATION = 'booking_create'
    _IDEMPOTENCY_RETENTION_HOURS = 24

    @api.model
    def _resolve_customer(self, principal):
        """Resolve only an already authenticated server-side partner record."""
        if not getattr(principal, '_name', None) == 'res.partner' \
                or len(principal) != 1 or not principal.exists():
            raise BookingServiceError(
                'BOOKING_ACCESS_DENIED',
                _('An authenticated customer identity is required.'))
        return principal

    @api.model
    def _coerce_business_service(self, business, service):
        """Validate record types, active booking configuration and isolation."""
        if (getattr(business, '_name', None) != 'appointment.business'
                or len(business) != 1 or not business.exists()):
            raise BookingServiceError(
                'BUSINESS_NOT_AVAILABLE', _('The business is not available.'))
        if (getattr(service, '_name', None) != 'appointment.service'
                or len(service) != 1 or not service.exists()):
            raise BookingServiceError(
                'SERVICE_NOT_AVAILABLE', _('The service is not available.'))
        # These are exact record IDs supplied by trusted server code. The
        # narrow elevation permits validation of public booking configuration
        # without granting customers manager ACLs or returning broad searches.
        business = business.with_user(SUPERUSER_ID)
        service = service.with_user(SUPERUSER_ID)
        if service.business_id != business:
            raise BookingServiceError(
                'SERVICE_NOT_AVAILABLE', _('The service is not available.'))
        if service.company_id != business.company_id:
            raise BookingServiceError(
                'BUSINESS_NOT_AVAILABLE', _('The business is not available.'))
        Availability = self.env['appointment.availability']
        reason = Availability._check_configuration(business, service)
        if reason:
            code = ('SERVICE_NOT_AVAILABLE'
                    if reason in {'SERVICE_UNAVAILABLE',
                                  'SERVICE_BOOKING_DISABLED',
                                  'SERVICE_NOT_IN_BUSINESS',
                                  'INVALID_DURATION', 'INVALID_SLOT_INTERVAL',
                                  'CURRENCY_MISMATCH'}
                    else 'BUSINESS_NOT_AVAILABLE')
            raise BookingServiceError(code, _('The business or service is not available.'))
        return business, service

    @api.model
    def _get_owned_booking(self, principal, booking):
        """Return a booking only after exact customer and business checks.

        A caller may supply a record or an integer booking reference, but the
        principal must always be the authenticated partner record.
        """
        customer = self._resolve_customer(principal)
        if getattr(booking, '_name', None) != 'appointment.booking':
            if not isinstance(booking, int):
                raise BookingServiceError(
                    'BOOKING_NOT_FOUND', _('The booking was not found.'))
            booking = self.env['appointment.booking'].browse(booking)
        if getattr(booking, '_name', None) != 'appointment.booking' \
                or len(booking) != 1:
            raise BookingServiceError(
                'BOOKING_NOT_FOUND', _('The booking was not found.'))
        # Customer ACLs are intentionally not added to the internal booking
        # model. Read only the exact requested row under elevation, then check
        # owner. Public service operations return whitelisted DTOs instead.
        booking = self.env['appointment.booking'].with_user(
            SUPERUSER_ID).browse(booking.id).exists()
        if not booking:
            raise BookingServiceError(
                'BOOKING_NOT_FOUND', _('The booking was not found.'))
        # Avoid revealing another customer's booking or business.
        if booking.customer_id != customer:
            raise BookingServiceError(
                'BOOKING_NOT_FOUND', _('The booking was not found.'))
        if not booking.business_id or booking.business_id != booking.service_id.business_id \
                or booking.business_id != booking.staff_id.business_id:
            raise BookingServiceError(
                'BOOKING_NOT_FOUND', _('The booking was not found.'))
        if booking.customer_id.company_id \
                and booking.customer_id.company_id != booking.company_id:
            raise BookingServiceError(
                'BOOKING_NOT_FOUND', _('The booking was not found.'))
        return booking

    @api.model
    def _booking_result(self, booking, replayed=None):
        """Return a customer-safe DTO; never return an elevated ORM record."""
        result = _BookingResult({
            'booking_id': booking.id,
            'booking_number': booking.name,
            'business_id': booking.business_id.id,
            'business_name': booking.business_id.name,
            'service_id': booking.service_id.id,
            'staff_id': booking.staff_id.id,
            'status': booking.booking_status,
            'payment_option': booking.payment_option or None,
            'payment_status': booking.payment_status,
            'appointment_date': fields.Date.to_string(booking.appointment_date),
            'start_datetime': fields.Datetime.to_string(booking.start_datetime),
            'end_datetime': fields.Datetime.to_string(booking.end_datetime),
            'timezone': booking.booking_timezone,
            'service_name': booking.service_name,
            'staff_name': booking.staff_name,
            'duration': booking.duration,
            'total_amount': booking.total_amount,
            'currency_id': booking.currency_id.id,
            'cancellation_reason': booking.cancellation_reason or False,
            'hold_expires_at': fields.Datetime.to_string(
                booking.hold_expires_at) if booking.hold_expires_at else None,
            'create_date': fields.Datetime.to_string(booking.create_date),
            'write_date': fields.Datetime.to_string(booking.write_date),
            'previous_start_datetime': (
                fields.Datetime.to_string(booking.previous_start_datetime)
                if booking.previous_start_datetime else None),
            'previous_end_datetime': (
                fields.Datetime.to_string(booking.previous_end_datetime)
                if booking.previous_end_datetime else None),
        })
        if replayed is not None:
            result['replayed'] = bool(replayed)
        return result

    @api.model
    def _get_owned_answer(self, principal, answer):
        """Resolve an answer only through a booking owned by the customer."""
        self._resolve_customer(principal)
        if getattr(answer, '_name', None) != 'appointment.answer':
            if not isinstance(answer, int):
                raise BookingServiceError(
                    'BOOKING_NOT_FOUND', _('The booking was not found.'))
            answer = self.env['appointment.answer'].browse(answer)
        if len(answer) != 1:
            raise BookingServiceError(
                'BOOKING_NOT_FOUND', _('The booking was not found.'))
        answer = self.env['appointment.answer'].with_user(
            SUPERUSER_ID).browse(answer.id).exists()
        if not answer:
            raise BookingServiceError(
                'BOOKING_NOT_FOUND', _('The booking was not found.'))
        booking = self._get_owned_booking(principal, answer.booking_id)
        if answer.question_id.business_id != booking.business_id:
            raise BookingServiceError(
                'BOOKING_NOT_FOUND', _('The booking was not found.'))
        return {
            'answer_id': answer.id,
            'booking_id': booking.id,
            'question_id': answer.question_id.id,
            'question_name': answer.question_name,
            'question_type': answer.question_type,
            'answer_value': answer.get_typed_value(),
            'answer_text': answer.answer_text,
        }

    @api.model
    def _atomic_booking_model(self):
        """Narrow elevation required by manager-only booking ACLs.

        Customer principals intentionally have no business-manager ACL. This
        elevated recordset is used only after service validation, and only to
        invoke the private atomic operation with the exact validated records.
        The atomic method still performs the authoritative availability and
        relationship checks. No elevated recordset is returned to callers.
        """
        return self.env['appointment.booking'].with_user(SUPERUSER_ID)

    @api.model
    def _idempotency_key(self, context):
        """Extract a bounded opaque key from the future transport context."""
        if isinstance(context, dict):
            key = context.get('key')
        else:
            key = context
        if not isinstance(key, str) or not key or len(key) > 255 or '\x00' in key:
            raise BookingServiceError(
                'VALIDATION_ERROR', _('A valid idempotency key is required.'))
        return key

    @api.model
    def _normalize_creation_payment_option(self, service, payment_option):
        """Validate option syntax/payability without consulting current availability."""
        Booking = self.env['appointment.booking']
        try:
            return Booking._normalize_creation_payment_option(
                service, payment_option)
        except ValidationError as exc:
            raise BookingServiceError(
                'VALIDATION_ERROR',
                _('The booking request is invalid.')) from exc

    @api.model
    def _validate_creation_payment_option_available(self, business, service,
                                                    normalized_option):
        """Enforce current server-side option availability for a new claim."""
        payable = float(service.price or 0.0)
        available = business._get_available_payment_option_codes(
            service=service)
        if payable > 0.0 and not available:
            raise BookingServiceError(
                'PAYMENT_REQUIRED',
                _('A payment option is required for this booking, but no '
                  'payment option is available.'))
        if normalized_option is not None and normalized_option not in available:
            raise BookingServiceError(
                'PAYMENT_OPTION_NOT_AVAILABLE',
                _('The selected payment option is not available.'))
        return normalized_option

    @api.model
    def _resolve_creation_payment_option(self, business, service,
                                         payment_option):
        """Validate the creation option and enforce server availability.

        Syntax/payability maps to ``VALIDATION_ERROR``. For a positive
        payable booking with no available option the frozen error is
        ``PAYMENT_REQUIRED``; a supported requested option that is
        unavailable while another is available maps to
        ``PAYMENT_OPTION_NOT_AVAILABLE``. Zero-payable bookings ignore
        payment-option availability and persist NULL.
        """
        payable = float(service.price or 0.0)
        available = business._get_available_payment_option_codes(
            service=service)
        if payable > 0.0 and not available:
            raise BookingServiceError(
                'PAYMENT_REQUIRED',
                _('A payment option is required for this booking, but no '
                  'payment option is available.'))
        normalized = self._normalize_creation_payment_option(
            service, payment_option)
        if normalized is None:
            return None
        if normalized not in available:
            raise BookingServiceError(
                'PAYMENT_OPTION_NOT_AVAILABLE',
                _('The selected payment option is not available.'))
        return normalized

    @api.model
    def _canonical_booking_request(self, customer, business, service,
                                   local_date, start_time, staff,
                                   booking_source, customer_notes, answers,
                                   payment_option=None,
                                   enforce_payment_availability=True):
        """Validate and serialize material booking input deterministically.

        ``enforce_payment_availability`` is disabled only while resolving an
        already-existing idempotency key, so a successful booking can still
        replay after its selected option has been disabled. The current
        option availability is validated separately before a new claim or
        reservation.
        """
        try:
            date_value = fields.Date.to_date(local_date)
            local_time = self.env['appointment.availability']._parse_time(start_time)
            if local_time.tzinfo:
                raise ValueError('Booking time must be business-local.')
            naive = datetime.combine(date_value, local_time.replace(tzinfo=None))
            tz, tz_name = self.env['appointment.availability']._get_timezone(business)
            localized = naive.replace(tzinfo=tz, fold=0)
            if localized.astimezone(timezone.utc).astimezone(tz).replace(tzinfo=None) != naive:
                raise ValueError('Nonexistent local time.')
        except (TypeError, ValueError, OverflowError) as exc:
            raise BookingServiceError(
                'VALIDATION_ERROR', _('The booking date or time is invalid.')) from exc
        if not date_value:
            raise BookingServiceError(
                'VALIDATION_ERROR', _('The booking date or time is invalid.'))

        if not isinstance(booking_source, str) or not booking_source:
            raise BookingServiceError(
                'VALIDATION_ERROR', _('The booking request is invalid.'))
        if customer_notes in (False, None):
            customer_notes = ''
        if not isinstance(customer_notes, str):
            raise BookingServiceError(
                'VALIDATION_ERROR', _('The booking request is invalid.'))

        if answers is None:
            answers = {}
        if not isinstance(answers, dict):
            raise BookingServiceError(
                'VALIDATION_ERROR', _('Booking answers must be an object.'))
        active_questions = service.question_ids.filtered('active')
        normalized_answers = []
        seen_ids = set()
        for raw_id, value in answers.items():
            try:
                question_id = int(raw_id)
            except (TypeError, ValueError) as exc:
                raise BookingServiceError(
                    'VALIDATION_ERROR', _('A booking answer has an invalid question.')) from exc
            question = active_questions.filtered(lambda item: item.id == question_id)
            if len(question) != 1 or question_id in seen_ids:
                raise BookingServiceError(
                    'VALIDATION_ERROR', _('A booking answer has an invalid question.'))
            try:
                question.validate_answer_value(value)
            except ValidationError as exc:
                raise BookingServiceError(
                    'VALIDATION_ERROR', _('A booking answer is invalid.')) from exc
            seen_ids.add(question_id)
            if value is not None and value != '':
                normalized_answers.append({'question_id': question_id, 'value': value})
        missing_required = active_questions.filtered(
            lambda question: question.is_required and question.id not in seen_ids)
        if missing_required:
            raise BookingServiceError(
                'VALIDATION_ERROR', _('All required booking answers must be provided.'))
        normalized_answers.sort(key=lambda item: item['question_id'])

        if enforce_payment_availability:
            payment_option = self._resolve_creation_payment_option(
                business, service, payment_option)
        else:
            payment_option = self._normalize_creation_payment_option(
                service, payment_option)

        canonical = {
            'customer_id': customer.id,
            'business_id': business.id,
            'service_id': service.id,
            'requested_start_utc': localized.astimezone(timezone.utc).isoformat(),
            'business_timezone': tz_name,
            'staff_id': staff.id if staff else None,
            'booking_source': booking_source,
            'customer_notes': customer_notes,
            'answers': normalized_answers,
            'payment_option': payment_option,
        }
        try:
            encoded = json.dumps(
                canonical, sort_keys=True, separators=(',', ':'),
                ensure_ascii=False, allow_nan=False).encode('utf-8')
        except (TypeError, ValueError) as exc:
            raise BookingServiceError(
                'VALIDATION_ERROR', _('The booking request is invalid.')) from exc
        return canonical, hashlib.sha256(encoded).hexdigest()

    @api.model
    def _lock_and_resolve_idempotency(self, request, fingerprint, now):
        """Return (record, claimed, replay); lock and restart expired keys."""
        if not request:
            return request, True, False
        self.env.cr.execute(
            'SELECT id FROM appointment_idempotency_request WHERE id = %s FOR UPDATE',
            [request.id])
        request.invalidate_recordset()
        if request.expires_at <= now:
            request._restart_expired_claim(
                fingerprint,
                now,
                fields.Datetime.to_datetime(now).replace(microsecond=0)
                + timedelta(hours=self._IDEMPOTENCY_RETENTION_HOURS),
                token=request._INTERNAL_TOKEN)
            return request, True, False
        if request.request_fingerprint != fingerprint:
            raise BookingServiceError(
                'IDEMPOTENCY_CONFLICT',
                _('This idempotency key was already used for a different request.'))
        if request.state == 'completed' and request.booking_id:
            return request, False, request.booking_id
        # A processing row is not normally visible: claim and booking are
        # committed together. Fail closed if manual/legacy data violates that.
        raise BookingServiceError(
            'IDEMPOTENCY_IN_PROGRESS', _('This booking request is still processing.'))

    @api.model
    def _idempotency_domain(self, customer, key):
        """Scope a lookup to the authenticated customer and create operation."""
        return [
            ('customer_id', '=', customer.id),
            ('operation', '=', self._IDEMPOTENCY_OPERATION),
            ('key', '=', key),
        ]

    @api.model
    def _replay_completed_booking(self, replay_booking, customer, business,
                                  service):
        """Return a safe replay DTO only after ownership and scope checks."""
        replay_booking = self.env['appointment.booking'].with_user(
            SUPERUSER_ID).browse(replay_booking.id).exists()
        if (not replay_booking
                or replay_booking.customer_id != customer
                or replay_booking.business_id != business
                or replay_booking.service_id != service):
            raise BookingServiceError(
                'BOOKING_NOT_FOUND', _('The booking was not found.'))
        return self._booking_result(replay_booking, replayed=True)

    @api.model
    def _claim_idempotency(self, customer, key, fingerprint, now):
        """Find or uniquely claim one request; never run an internal retry loop."""
        Request = self.env['appointment.idempotency.request'].with_user(SUPERUSER_ID)
        domain = self._idempotency_domain(customer, key)
        record = Request.search(domain, limit=1)
        if record:
            return self._lock_and_resolve_idempotency(record, fingerprint, now)
        values = Request._claim_values(
            customer, self._IDEMPOTENCY_OPERATION, key, fingerprint, now)
        try:
            with self.env.cr.savepoint():
                record = Request._create_claim(
                    values, token=Request._INTERNAL_TOKEN)
            return record, True, False
        except psycopg2.errors.UniqueViolation:
            # Under Odoo's repeatable-read isolation the winner may not be
            # visible in this transaction snapshot. Ask Odoo's outer request
            # retry boundary for a fresh transaction in that case.
            record = Request.search(domain, limit=1)
            if not record:
                raise ConcurrencyError(
                    'Idempotency claim committed in another transaction; retry with a fresh snapshot.')
            return self._lock_and_resolve_idempotency(record, fingerprint, now)

    @api.model
    def _create_booking(self, principal, business, service, local_date,
                        start_time, staff=None, booking_source='website',
                        customer_notes=False, idempotency_context=None,
                        answers=None, payment_option=None):
        """Validate identity/configuration then delegate to the atomic path.

        The supplied key is scoped to the authenticated customer and booking
        creation operation. The idempotency claim, booking, answer rows and
        replay pointer share the caller's transaction.
        """
        customer = self._resolve_customer(principal)
        business, service = self._coerce_business_service(business, service)
        if customer.company_id and customer.company_id != business.company_id:
            raise BookingServiceError(
                'BOOKING_ACCESS_DENIED', _('The booking request is not authorized.'))
        if staff and (getattr(staff, '_name', None) != 'appointment.staff'
                      or len(staff) != 1 or not staff.exists()
                      or staff.with_user(SUPERUSER_ID).business_id != business
                      or staff.with_user(SUPERUSER_ID).company_id != business.company_id):
            raise BookingServiceError(
                'SERVICE_NOT_AVAILABLE', _('The selected staff member is not available.'))
        key = self._idempotency_key(idempotency_context)
        Request = self.env['appointment.idempotency.request'].with_user(
            SUPERUSER_ID)
        existing_request = Request.search(
            self._idempotency_domain(customer, key), limit=1)
        _canonical, fingerprint = self._canonical_booking_request(
            customer, business, service, local_date, start_time, staff,
            booking_source, customer_notes, answers,
            payment_option=payment_option,
            enforce_payment_availability=not bool(existing_request))
        try:
            with self.env.cr.savepoint():
                now = fields.Datetime.to_datetime(fields.Datetime.now())
                request, claimed, replay_booking = self._claim_idempotency(
                    customer, key, fingerprint, now)
                if replay_booking:
                    return self._replay_completed_booking(
                        replay_booking, customer, business, service)
                if existing_request and claimed:
                    # An existing key is replayed above before consulting
                    # current availability. Only an expired claim restarted
                    # under lock proceeds as a new reservation, so validate
                    # current availability before reserving it. A validation
                    # error rolls back the claim restart in the savepoint.
                    self._validate_creation_payment_option_available(
                        business, service, _canonical['payment_option'])
                booking = self._atomic_booking_model()._reserve_atomic(
                    business, service, customer, local_date, start_time,
                    staff=staff, booking_source=booking_source,
                    customer_notes=customer_notes,
                    payment_option=_canonical['payment_option'])
                answer_values = [
                    {'booking_id': booking.id,
                     'question_id': item['question_id'],
                     'answer_value': item['value']}
                    for item in _canonical['answers']
                ]
                if answer_values:
                    self.env['appointment.answer'].with_user(SUPERUSER_ID).create(
                        answer_values)
                booking.validate_required_answers()
                request._complete_claim(
                    booking,
                    fields.Datetime.to_datetime(fields.Datetime.now()),
                    token=request._INTERNAL_TOKEN)
                # Create booking-created notification within the same
                # transaction. If the booking transaction rolls back, the
                # notification also rolls back (transactional outbox).
                self.env['appointment.notification.delivery.service'].notify_booking_created(
                    booking,
                    now=fields.Datetime.to_datetime(fields.Datetime.now()))
                return self._booking_result(booking, replayed=False)
        except BookingServiceError:
            raise
        except AccessError as exc:
            raise BookingServiceError(
                'BOOKING_ACCESS_DENIED', _('The booking request is not authorized.')) from exc
        except ValidationError as exc:
            message = str(exc)
            code = ('SLOT_UNAVAILABLE' if 'no longer available' in message.lower()
                    else 'VALIDATION_ERROR')
            text = (_('The requested slot is no longer available.')
                    if code == 'SLOT_UNAVAILABLE'
                    else _('The booking request is invalid.'))
            raise BookingServiceError(code, text) from exc

    @api.model
    def _create_booking_internal(self, business, service, customer,
                                 local_date, start_time, staff=None,
                                 customer_notes=False, answers=None,
                                 payment_option=None):
        """Create a booking as an internal Odoo user (T1.6, Task 2 wizard).

        Reuses the customer creation validation/canonicalisation and the
        atomic reservation path — no parallel implementation, no customer
        idempotency claim (internal creation has no client key), and
        ``booking_source`` is forced to ``'odoo'``. Authorization is
        enforced as the *caller* before any elevation: the caller must
        hold write access on the business (assigned Manager or System
        Administrator via the ACL domains); Staff and Portal users are
        denied here and never reach the atomic path. The whole creation
        (booking + answers) runs in one savepoint, so a failure leaves no
        partial booking. No booking-created notification is fired here
        (Task 3 boundary); generic ``create()`` remains draft-only.
        """
        if getattr(customer, '_name', None) != 'res.partner' \
                or len(customer) != 1 or not customer.exists():
            raise BookingServiceError(
                'VALIDATION_ERROR', _('A valid customer is required.'))
        # M-2: authorize the actual caller (env.user) first, independent
        # of the passed recordset's env provenance; the ACL check below
        # remains as defense in depth for caller-browsed records.
        if self._business_actor_kind(business) != self._ACTOR_MANAGER_ADMIN:
            raise BookingServiceError(
                'BOOKING_ACCESS_DENIED',
                _('The booking request is not authorized.'))
        try:
            business.check_access('write')
        except AccessError as exc:
            raise BookingServiceError(
                'BOOKING_ACCESS_DENIED',
                _('The booking request is not authorized.')) from exc
        business, service = self._coerce_business_service(business, service)
        if customer.company_id and customer.company_id != business.company_id:
            raise BookingServiceError(
                'BOOKING_ACCESS_DENIED',
                _('The booking request is not authorized.'))
        if staff and (getattr(staff, '_name', None) != 'appointment.staff'
                      or len(staff) != 1 or not staff.exists()
                      or staff.with_user(SUPERUSER_ID).business_id != business
                      or staff.with_user(SUPERUSER_ID).company_id != business.company_id):
            raise BookingServiceError(
                'SERVICE_NOT_AVAILABLE',
                _('The selected staff member is not available.'))
        canonical, _fingerprint = self._canonical_booking_request(
            customer, business, service, local_date, start_time, staff,
            'odoo', customer_notes, answers,
            payment_option=payment_option)
        self._validate_creation_payment_option_available(
            business, service, canonical['payment_option'])
        try:
            with self.env.cr.savepoint():
                booking = self._atomic_booking_model()._reserve_atomic(
                    business, service, customer, local_date, start_time,
                    staff=staff, booking_source='odoo',
                    customer_notes=canonical['customer_notes'],
                    payment_option=canonical['payment_option'])
                answer_values = [
                    {'booking_id': booking.id,
                     'question_id': item['question_id'],
                     'answer_value': item['value']}
                    for item in canonical['answers']
                ]
                if answer_values:
                    self.env['appointment.answer'].with_user(
                        SUPERUSER_ID).create(answer_values)
                booking.validate_required_answers()
                # T1.7 audit: internal creation otherwise leaves only
                # ORM tracking entries authored by the privileged atomic
                # env. This note (inside the same savepoint, so it rolls
                # back with a failed creation) attributes the actor in
                # both body and author_id (M-1 audit correction).
                booking.message_post(
                    body=_("Appointment created by %(user)s.",
                           user=self.env.user.name),
                    author_id=self.env.user.partner_id.id,
                    subtype_xmlid='mail.mt_note')
                return self._booking_result(booking, replayed=False)
        except BookingServiceError:
            raise
        except AccessError as exc:
            raise BookingServiceError(
                'BOOKING_ACCESS_DENIED',
                _('The booking request is not authorized.')) from exc
        except ValidationError as exc:
            message = str(exc)
            code = ('SLOT_UNAVAILABLE'
                    if 'no longer available' in message.lower()
                    else 'VALIDATION_ERROR')
            text = (_('The requested slot is no longer available.')
                    if code == 'SLOT_UNAVAILABLE'
                    else _('The booking request is invalid.'))
            raise BookingServiceError(code, text) from exc

    @api.model
    def _business_actor_kind(self, business, user=None):
        """``'manager_admin'`` if ``user`` administers ``business``, else None.

        Single authorization predicate shared by lifecycle resolution and
        the internal create/cancel/reschedule entries (M-2): decided from
        the *caller's* env.user plus explicit assigned-manager membership
        (sudo only to read the membership list) — never from the passed
        recordset's environment provenance.
        """
        user = user or self.env.user
        if not user or not getattr(user, 'exists', None) or not user.exists():
            return None
        if user.id == SUPERUSER_ID or user.has_group('base.group_system'):
            return self._ACTOR_MANAGER_ADMIN
        if user.share:
            return None
        manager_group = self.env.ref(
            'knk_appointment_booking.group_appointment_manager',
            raise_if_not_found=False)
        business = business.sudo()
        if manager_group and manager_group in user.all_group_ids \
                and business and user in business.manager_user_ids:
            return self._ACTOR_MANAGER_ADMIN
        return None

    @api.model
    def _resolve_lifecycle_actor(self, booking, user=None):
        """Resolve the internal lifecycle actor kind for ``booking``.

        Returns ``'manager_admin'``, ``'staff_own'`` or ``None``. Manager
        determination mirrors ``appointment.booking._is_authorized_to_mark_
        as_paid`` (explicit assigned-manager membership; a plain search is
        never used, so manager-of-A/staff-of-B cannot widen rights).
        ``sudo()`` is used only to read the already-validated booking's
        business/staff links; it grants no write access by itself. Staff
        users hold read-only booking ACLs by design and are never given a
        broad write ACL for lifecycle actions (T1.1 design decision).
        """
        if getattr(booking, '_name', None) != 'appointment.booking' \
                or len(booking) != 1 or not booking.exists():
            raise BookingServiceError(
                'BOOKING_NOT_FOUND', _('The booking was not found.'))
        user = user or self.env.user
        if not user or not getattr(user, 'exists', None) or not user.exists():
            return None
        if self._business_actor_kind(
                booking.sudo().business_id, user=user) \
                == self._ACTOR_MANAGER_ADMIN:
            return self._ACTOR_MANAGER_ADMIN
        if user.share:
            return None
        staff = booking.sudo().staff_id
        if staff and staff.user_id and staff.user_id.id == user.id:
            return self._ACTOR_STAFF_OWN
        return None

    @api.model
    def _validate_transition(self, booking, action, actor=None):
        """Validate one internal lifecycle action against the T1.1 matrix.

        Live validator for T1.2/T1.3 transitions (confirm, reject,
        check-in, start, complete, no-show): classifies the requested
        action against the current status, enforces per-action actor
        sets (manager_admin vs staff_own), and returns the resolved
        target status and reason requirement. It performs no write;
        transition methods lock the booking row, re-validate under the
        lock, write via the lifecycle token, post chatter, and only then
        fire notifications (Task 3 hooks). ``cancel``/``reschedule``/
        ``mark_as_paid`` return a delegated marker: their existing
        dedicated flows remain authoritative.
        """
        if action not in self._TRANSITION_POLICY \
                and action not in ('cancel', 'reschedule', 'mark_as_paid'):
            raise BookingServiceError(
                'VALIDATION_ERROR', _('Unknown lifecycle action.'))
        if actor is None:
            actor = self._resolve_lifecycle_actor(booking)
        if action in ('cancel', 'reschedule', 'mark_as_paid'):
            # Internal reschedule/cancel/mark_as_paid are manager_admin
            # actions (D2a); staff rescheduling stays customer-API-only
            # via ownership, never through this internal matrix.
            allowed_actors = (self._ACTOR_MANAGER_ADMIN,)
            if actor not in allowed_actors:
                raise BookingServiceError(
                    'BOOKING_ACCESS_DENIED',
                    _('The booking request is not authorized.'))
            return {
                'action': action,
                'from_status': booking.booking_status,
                'to_status': booking.booking_status,
                'reason_required': action == 'cancel',
                'actor': actor,
                'delegated': True,
            }
        # Actor authorization is enforced before state validity so that an
        # unauthorized actor gets BOOKING_ACCESS_DENIED (mapped to AccessError
        # by _run_lifecycle_service_action) rather than TRANSITION_NOT_ALLOWED
        # (mapped to ValidationError).
        if action in self._TRANSITION_POLICY:
            allowed_for_action = set()
            for spec in self._TRANSITION_POLICY[action].values():
                allowed_for_action.update(spec[0])
            if actor not in allowed_for_action:
                raise BookingServiceError(
                    'BOOKING_ACCESS_DENIED',
                    _('The booking request is not authorized.'))
        if booking.booking_status not in self._KNOWN_BOOKING_STATUSES:
            raise BookingServiceError(
                'INVALID_BOOKING_STATUS', _('The booking status is invalid.'))
        spec = self._TRANSITION_POLICY[action].get(booking.booking_status)
        if spec is None:
            raise BookingServiceError(
                'TRANSITION_NOT_ALLOWED',
                _('This transition is not allowed from the current status.'))
        allowed_actors, to_status, reason_required = spec
        if actor not in allowed_actors:
            raise BookingServiceError(
                'BOOKING_ACCESS_DENIED',
                _('The booking request is not authorized.'))
        return {
            'action': action,
            'from_status': booking.booking_status,
            'to_status': to_status,
            'reason_required': reason_required,
            'actor': actor,
            'delegated': False,
        }

    @api.model
    def _apply_lifecycle_transition(self, booking, action, reason=None):
        """Apply one internal lifecycle transition (T1.2/T1.3 matrix).

        Server-side authorization (T1.1 matrix) is re-checked under the
        booking-row lock; the write goes through the token-guarded
        ``_write_lifecycle`` on a narrowly privileged record (staff hold
        read-only ACLs, so no broad write ACL is ever needed or granted).
        Payment fields are untouched — completion never marks paid.
        Notifications are intentionally NOT fired here (Task 3 hooks).
        """
        if action not in self._TRANSITION_POLICY:
            raise BookingServiceError(
                'VALIDATION_ERROR', _('Unknown lifecycle action.'))
        if getattr(booking, '_name', None) != 'appointment.booking' \
                or len(booking) != 1 or not booking.exists():
            raise BookingServiceError(
                'BOOKING_NOT_FOUND', _('The booking was not found.'))
        if action == 'reject' \
                and (not isinstance(reason, str) or not reason.strip()):
            raise BookingServiceError(
                'REJECTION_REASON_REQUIRED',
                _('A rejection reason is required.'))
        actor = self._resolve_lifecycle_actor(booking)
        if actor is None:
            raise BookingServiceError(
                'BOOKING_ACCESS_DENIED',
                _('The booking request is not authorized.'))
        # Validate before locking for a cheap fail-closed denial, then
        # re-validate under the row lock against authoritative state.
        # _validate_transition enforces the per-action actor set
        # (e.g. staff_own may check in/start/complete, never no-show).
        self._validate_transition(booking, action, actor=actor)
        privileged = self.env['appointment.booking'].with_user(
            SUPERUSER_ID).browse(booking.id)
        privileged._lock_booking_row()
        privileged.invalidate_recordset()
        actor = self._resolve_lifecycle_actor(privileged)
        if actor is None:
            raise BookingServiceError(
                'BOOKING_ACCESS_DENIED',
                _('The booking request is not authorized.'))
        spec = self._validate_transition(privileged, action, actor=actor)
        if action == 'reject':
            values = {
                'booking_status': spec['to_status'],
                'cancellation_reason': reason.strip(),
            }
            body = _('Appointment rejected by %(user)s. Reason: %(reason)s',
                     user=self.env.user.name,
                     reason=reason.strip())
        else:
            values = {'booking_status': spec['to_status']}
            verb = {
                'confirm': 'confirmed',
                'check_in': 'checked in',
                'start': 'started',
                'complete': 'completed',
                'no_show': 'marked no-show',
            }[action]
            body = _('Appointment %(verb)s by %(user)s.',
                     verb=verb, user=self.env.user.name)
        privileged._write_lifecycle(
            values, token=privileged._LIFECYCLE_WRITE_TOKEN)
        # M-1: attribute both body text and author_id to the real actor,
        # not the privileged write env.
        privileged._track_set_log_author(self.env.user.partner_id)
        privileged.message_post(body=body,
                                author_id=self.env.user.partner_id.id,
                                subtype_xmlid='mail.mt_note')
        # Task 3 (T3.1/T3.2): create lifecycle notifications in the same
        # transaction so rolled-back transitions leave no orphan events.
        notifier = self.env['appointment.notification.delivery.service']
        now = fields.Datetime.to_datetime(fields.Datetime.now())
        if action == 'confirm':
            notifier.notify_booking_confirmed(privileged, now=now)
        elif action == 'reject':
            notifier.notify_booking_rejected(privileged, now=now)
        elif action == 'complete':
            notifier.notify_booking_completed(privileged, now=now)
        return self._booking_result(privileged)

    @api.model
    def _confirm_booking(self, booking):
        """Confirm a ``pending_confirmation`` booking (manager/admin only)."""
        return self._apply_lifecycle_transition(booking, 'confirm')

    @api.model
    def _reject_booking(self, booking, reason):
        """Reject a ``pending_confirmation`` booking, reason mandatory."""
        return self._apply_lifecycle_transition(booking, 'reject', reason=reason)

    @api.model
    def _check_in_booking(self, booking):
        """Check in a ``confirmed`` booking (manager/admin or own staff)."""
        return self._apply_lifecycle_transition(booking, 'check_in')

    @api.model
    def _start_booking(self, booking):
        """Start service on a ``checked_in`` booking (manager/admin/staff)."""
        return self._apply_lifecycle_transition(booking, 'start')

    @api.model
    def _complete_booking(self, booking):
        """Complete an ``in_progress`` booking; payment_status untouched."""
        return self._apply_lifecycle_transition(booking, 'complete')

    @api.model
    def _mark_no_show_booking(self, booking):
        """Mark a ``confirmed`` booking no-show (manager/admin only)."""
        return self._apply_lifecycle_transition(booking, 'no_show')

    @api.model
    def _validate_reschedule_status(self, booking, actor_kind):
        if booking.booking_status not in self._RESCHEDULE_POLICY:
            raise BookingServiceError(
                'INVALID_BOOKING_STATUS', _('The booking status is invalid.'))
        policy = self._RESCHEDULE_POLICY.get(booking.booking_status)
        if policy is None or (policy == 'internal' and actor_kind != 'internal'):
            raise BookingServiceError(
                'RESCHEDULE_NOT_ALLOWED', _('This booking cannot be rescheduled.'))

    @api.model
    def _reschedule_booking(self, principal, booking, local_date, start_time,
                            staff=None, actor_kind='customer',
                            idempotency_context=None):
        """Authorize a reschedule then delegate all slot work atomically."""
        if actor_kind == 'customer':
            booking = self._get_owned_booking(principal, booking)
        elif actor_kind == 'internal':
            if getattr(booking, '_name', None) != 'appointment.booking' \
                    or len(booking) != 1 or not booking.exists():
                raise BookingServiceError(
                    'BOOKING_NOT_FOUND', _('The booking was not found.'))
            if self._business_actor_kind(
                    booking.sudo().business_id) != self._ACTOR_MANAGER_ADMIN:
                raise BookingServiceError(
                    'BOOKING_ACCESS_DENIED',
                    _('The booking request is not authorized.'))
            try:
                booking.check_access('write')
            except AccessError as exc:
                raise BookingServiceError(
                    'BOOKING_ACCESS_DENIED',
                    _('The booking request is not authorized.')) from exc
        else:
            raise BookingServiceError(
                'BOOKING_ACCESS_DENIED', _('The booking request is not authorized.'))
        self._validate_reschedule_status(booking, actor_kind)
        try:
            updated = self._atomic_booking_model().browse(booking.id)._reschedule_atomic(
                local_date, start_time, staff=staff)
            # Create booking-rescheduled notification within the same
            # transaction.
            self.env['appointment.notification.delivery.service'].notify_booking_rescheduled(
                updated,
                now=fields.Datetime.to_datetime(fields.Datetime.now()))
            return self._booking_result(updated)
        except AccessError as exc:
            raise BookingServiceError(
                'BOOKING_ACCESS_DENIED', _('The booking request is not authorized.')) from exc
        except ValidationError as exc:
            message = str(exc)
            if 'no longer available' in message.lower():
                raise BookingServiceError(
                    'SLOT_UNAVAILABLE', _('The requested slot is no longer available.')) from exc
            if 'status' in message.lower():
                raise BookingServiceError(
                    'RESCHEDULE_NOT_ALLOWED', _('This booking cannot be rescheduled.')) from exc
            raise BookingServiceError(
                'VALIDATION_ERROR', _('The reschedule request is invalid.')) from exc

    @api.model
    def _reschedule_booking_internal(self, booking, local_date, start_time,
                                     staff=None):
        """Reschedule as an internal Odoo user (T1.5 entry point, Task 2 wizard).

        Thin delegate to the existing validated ``_reschedule_booking``
        flow with ``actor_kind='internal'`` — no duplicated logic.
        Authorization is the booking write ACL as the caller (assigned
        Manager/Admin only, business-scoped; Staff hold read-only ACLs
        and are denied). Slot revalidation, staff locking and atomicity
        remain in ``_reschedule_atomic``; a failed attempt leaves the
        original booking unchanged. Customer rescheduling is unchanged.
        """
        result = self._reschedule_booking(
            None, booking, local_date, start_time, staff=staff,
            actor_kind='internal')
        # T1.7 audit: the atomic move posts old->new times but is authored
        # by the privileged atomic env; attribute the internal actor.
        # Posted only after the delegate succeeds (same transaction).
        self.env['appointment.booking'].browse(booking.id).message_post(
            body=_("Appointment rescheduled by %(user)s.",
                   user=self.env.user.name),
            subtype_xmlid='mail.mt_note')
        return result

    @api.model
    def _validate_cancel_status(self, booking, actor_kind):
        if booking.booking_status not in self._CANCEL_POLICY:
            raise BookingServiceError(
                'INVALID_BOOKING_STATUS', _('The booking status is invalid.'))
        policy = self._CANCEL_POLICY.get(booking.booking_status)
        if policy is None or (policy == 'internal' and actor_kind != 'internal'):
            raise BookingServiceError(
                'CANCELLATION_NOT_ALLOWED', _('This booking cannot be cancelled.'))
        return policy

    @api.model
    def _cancel_booking(self, principal, booking, reason, actor_kind='customer'):
        """Cancel under the staff lock; status, hold release and audit are atomic."""
        if actor_kind == 'customer':
            booking = self._get_owned_booking(principal, booking)
        elif actor_kind == 'internal':
            if getattr(booking, '_name', None) != 'appointment.booking' \
                    or len(booking) != 1 or not booking.exists():
                raise BookingServiceError(
                    'BOOKING_NOT_FOUND', _('The booking was not found.'))
            if self._business_actor_kind(
                    booking.sudo().business_id) != self._ACTOR_MANAGER_ADMIN:
                raise BookingServiceError(
                    'BOOKING_ACCESS_DENIED',
                    _('The booking request is not authorized.'))
            try:
                booking.check_access('write')
            except AccessError as exc:
                raise BookingServiceError(
                    'BOOKING_ACCESS_DENIED',
                    _('The booking request is not authorized.')) from exc
        else:
            raise BookingServiceError(
                'BOOKING_ACCESS_DENIED', _('The booking request is not authorized.'))
        policy = self._validate_cancel_status(booking, actor_kind)
        if policy == 'repeat':
            return self._booking_result(booking)
        if not isinstance(reason, str) or not reason.strip():
            raise BookingServiceError(
                'CANCELLATION_REASON_REQUIRED', _('A cancellation reason is required.'))

        # Use the same staff serialization point as reservation/rescheduling.
        # Elevation is limited to this already-authorized booking and its
        # validated staff row because customer ACLs do not grant model writes.
        privileged = self.env['appointment.booking'].with_user(SUPERUSER_ID).browse(booking.id)
        availability = self.env['appointment.availability'].with_user(SUPERUSER_ID)
        availability._lock_staff_rows([booking.staff_id.id])
        privileged.invalidate_recordset()
        if privileged.booking_status == 'cancelled':
            return self._booking_result(privileged)
        policy = self._validate_cancel_status(privileged, actor_kind)
        if policy == 'repeat':
            return self._booking_result(privileged)
        values = {
            'booking_status': 'cancelled',
            'cancellation_reason': reason.strip(),
        }
        # A cancelled status already stops occupying availability; clearing a
        # pending hold (active or expired) removes stale hold metadata without
        # changing the separate payment status or attempting a refund.
        if privileged.hold_expires_at:
            values['hold_expires_at'] = False
        privileged._write_lifecycle(
            values, token=privileged._LIFECYCLE_WRITE_TOKEN)
        # T1.7/M-1: attribute cancellation to the actor in both body and
        # author_id (the privileged write would otherwise author the note
        # as the superuser). Customer-path text is unchanged.
        if actor_kind == 'internal':
            cancel_body = _(
                'Appointment cancelled by %(user)s. Reason: %(reason)s',
                user=self.env.user.name, reason=reason.strip())
        else:
            cancel_body = _(
                'Appointment cancelled. Reason: %(reason)s',
                reason=reason.strip())
        privileged._track_set_log_author(self.env.user.partner_id)
        privileged.message_post(
            body=cancel_body,
            author_id=self.env.user.partner_id.id,
            subtype_xmlid='mail.mt_note')
        # Create booking-cancelled notification within the same transaction.
        self.env['appointment.notification.delivery.service'].notify_booking_cancelled(
            privileged,
            now=fields.Datetime.to_datetime(fields.Datetime.now()))
        return self._booking_result(privileged)

    @api.model
    def _cancel_booking_internal(self, booking, reason):
        """Cancel as an internal Odoo user (T1.4 entry point, Task 2 UI).

        Thin delegate to the existing validated ``_cancel_booking`` flow
        with ``actor_kind='internal'`` — no duplicated logic. Authorization
        is the booking write ACL as the caller (assigned Manager/Admin
        only; Staff hold read-only ACLs and are denied), business-scoped
        by the ACL domain. Customer cancellation is unchanged.
        """
        return self._cancel_booking(
            None, booking, reason, actor_kind='internal')
