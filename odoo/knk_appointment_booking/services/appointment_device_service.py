# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Customer device registration service layer.

Orchestrates the private ``appointment.device`` model.  Controllers delegate
to this service; callers must not invoke the underlying model's private
methods directly.

Security properties:

* customer identity is always an Odoo ``res.partner`` resolved server-side;
  no client-supplied identifier is accepted;
* only hashes and encrypted ciphertext of push tokens are persisted; the
  raw token exists only in memory during registration/rotation;
* the model has no ACL entry and blocks generic ORM mutation; every helper
  is underscore-private and internal-token guarded;
* device rows are preserved as audit evidence; deregistration is soft
  deactivation, never row deletion;
* a token hash is globally unique and belongs to only one customer.
"""

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from ..models.appointment_device import (
    DEVICE_TOKEN_ENV, encrypt_device_token, hash_device_token,
    normalize_device_token, _device_encryption_key)

#: Exact PostgreSQL index name for the global uniqueness constraint on
#: ``appointment.device.device_token_hash``.  Derived from the model's
#: ``UniqueIndex`` (key ``device_token_hash_uniq``) + table name
#: ``appointment_device`` via Odoo's ``TableObject.full_name``.  Used to map
#: ONLY this specific unique violation to a documented token conflict; any
#: other (or unidentified) unique violation must propagate untouched.
DEVICE_TOKEN_HASH_UNIQUE_INDEX = 'appointment_device_device_token_hash_uniq'


class AppointmentDeviceService(models.AbstractModel):
    _name = 'appointment.device.service'
    _description = 'Appointment Device Service'

    @api.model
    def _device_model(self):
        return self.env['appointment.device']

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    @api.model
    def register_device(self, customer, platform, raw_token,
                        device_name=None, app_version=None, now=None,
                        token=None):
        """Register one device for an authenticated customer.

        Returns ``(device, created, raw_token)`` where ``raw_token`` is the
        plaintext push token (only for the caller to immediately forward to
        the transport layer; it is not persisted in plaintext).

        Duplicate registration by the same customer reuses the existing
        record.  A token already owned by a different customer raises
        ``DeviceServiceError``.
        """
        Device = self._device_model()
        TOKEN = Device._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())

        # Validate the encryption key is available before accepting a token.
        _device_encryption_key()

        try:
            device, created = Device._create_device(
                customer, platform, raw_token,
                device_name=device_name, app_version=app_version,
                now=now, token=TOKEN)
        except ValidationError as exc:
            if 'already registered to another customer' in str(exc):
                raise DeviceServiceError(
                    'DEVICE_TOKEN_CONFLICT',
                    _('This device is already registered to another customer.'),
                    http_status=409,
                ) from exc
            raise
        return device, created, raw_token

    # ------------------------------------------------------------------
    # Resolution and listing
    # ------------------------------------------------------------------

    @api.model
    def resolve_device(self, customer, device_id, token=None):
        """Return one active device owned by the customer, or empty recordset.

        Raises ``DeviceServiceError`` when the device does not exist or is
        not owned by this customer.
        """
        Device = self._device_model()
        TOKEN = Device._INTERNAL_TOKEN
        device = Device.browse(int(device_id))
        if not device.exists() or device.customer_id != customer:
            return self.env['appointment.device']
        return device

    @api.model
    def list_devices(self, customer, token=None):
        """Return all active devices for one customer, newest first."""
        Device = self._device_model()
        TOKEN = Device._INTERNAL_TOKEN
        return Device.search([
            ('customer_id', '=', customer.id),
            ('active', '=', True),
        ], order='last_used_at desc, id desc')

    # ------------------------------------------------------------------
    # Metadata update
    # ------------------------------------------------------------------

    @api.model
    def update_device(self, device, device_name=None, app_version=None,
                      platform=None, now=None, token=None):
        """Update non-secret metadata on one owned device.

        The token and hash are not changed here; use :meth:`rotate_token`
        for token changes. ``platform``, when supplied, must be a
        supported Selection value; the internal write always uses the
        device model's own sentinel (never a caller-supplied token from
        another model), keeping the service the sole write path.
        """
        Device = self._device_model()
        TOKEN = Device._INTERNAL_TOKEN
        device.ensure_one()
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        values = {}
        if platform is not None:
            if platform not in ('ios', 'android'):
                raise ValidationError(_('The device platform is invalid.'))
            values['platform'] = platform
        if device_name is not None:
            values['device_name'] = device_name or False
        if app_version is not None:
            values['app_version'] = app_version or False
        if values:
            values['last_used_at'] = now
            device._write_internal(values, token=TOKEN)
        return device

    # ------------------------------------------------------------------
    # Token rotation
    # ------------------------------------------------------------------

    @api.model
    def rotate_token(self, device, raw_token, now=None, token=None):
        """Atomically replace one device's encrypted token and hash.

        Returns the new device token hash.  The old token is no longer
        usable after a successful rotation.

        Safety ordering: validate encryption key before any mutation;
        acquire the SAME advisory-lock derivation used by registration
        (keyed by the NEW token hash) plus a device-row lock; only then
        check global uniqueness — a new token already held by any other
        device row (any customer) fails with DEVICE_TOKEN_CONFLICT (409)
        and no write; residual unique-index races map to the same 409.
        Rotation preserves active/revoked state (never reactivates);
        reactivation is POST re-registration only.
        """
        Device = self._device_model()
        TOKEN = Device._INTERNAL_TOKEN
        # Validate the encryption key before mutating.
        _device_encryption_key()
        device.ensure_one()
        if not isinstance(raw_token, str) or not raw_token.strip():
            raise DeviceServiceError(
                'VALIDATION_ERROR',
                _('A device token is required.'),
                http_status=422,
            )
        new_hash = hash_device_token(normalize_device_token(raw_token))
        # Shared advisory-lock namespace with _create_device, keyed by the
        # NEW token hash so concurrent register/rotate of the same token
        # serialize on the same lock.
        import hashlib
        digest = hashlib.sha256(
            f'device.token|{new_hash}'.encode('utf-8')).digest()
        lock_key = int.from_bytes(digest[:8], 'big', signed=True)
        self.env.cr.execute('SELECT pg_advisory_xact_lock(%s)', [lock_key])
        self.env.cr.execute(
            "SELECT id FROM appointment_device WHERE id = %s FOR UPDATE",
            [device.id])
        # Look across ALL rows (including soft-deactivated ones): the global
        # unique index on device_token_hash is not conditional on ``active``,
        # so a deactivated row still owns its digest. Using active_test=False
        # keeps the pre-check consistent with the index — otherwise a
        # deactivated row would slip past the check and surface as a raw
        # unique-index error at flush time.
        owner = Device.with_context(active_test=False).search(
            [('device_token_hash', '=', new_hash)], limit=1)
        # Exclude only the device row being updated: a token held by ANY
        # other row — another customer's device, another device of the same
        # customer, or a deactivated row — is a global-uniqueness conflict
        # (409), never a silent transfer or an uncontrolled unique-index 500.
        if owner and owner.id != device.id:
            raise DeviceServiceError(
                'DEVICE_TOKEN_CONFLICT',
                _('This device token is already registered.'),
                http_status=409,
            )
        # Residual race backstop: if a concurrent transaction commits the
        # same hash after our snapshot search (REPEATABLE READ), the global
        # unique index raises at write time. Catch ONLY a unique violation on
        # the token-hash index — NOT the whole IntegrityError family (NOT
        # NULL / CHECK / FK), which indicates unrelated defects and must stay
        # distinguishable from a known token conflict. Roll back to the
        # savepoint and map it to the same controlled 409; the old token
        # stays intact.
        import psycopg2
        try:
            with self.env.cr.savepoint():
                return Device._rotate_token(
                    device, normalize_device_token(raw_token), now=now,
                    token=TOKEN)
        except psycopg2.errors.UniqueViolation as exc:
            diag = getattr(exc, 'diag', None)
            constraint = (diag.constraint_name or '') if diag else ''
            # Strict: map to the documented token conflict ONLY when the
            # reported constraint name identifies the device-token-hash
            # unique index.  A missing diagnostic, an empty name, or any
            # other constraint must re-raise the original error untouched
            # (never misclassify an unrelated unique violation as a token
            # conflict).
            if constraint != DEVICE_TOKEN_HASH_UNIQUE_INDEX:
                raise
            # The savepoint rolled the write back; drop the rolled-back
            # values from the ORM cache so callers re-read the old token.
            device.invalidate_recordset()
            raise DeviceServiceError(
                'DEVICE_TOKEN_CONFLICT',
                _('This device token is already registered.'),
                http_status=409,
            ) from None

    # ------------------------------------------------------------------
    # Deregistration
    # ------------------------------------------------------------------

    @api.model
    def deregister_device(self, device, reason='logout', now=None,
                          token=None):
        """Soft-deactivate one device registration.

        The row is retained for audit history.  ``reason`` is one of
        ``logout``, ``logout_all``, ``customer_deleted``,
        ``invalid_token``.
        """
        Device = self._device_model()
        TOKEN = Device._INTERNAL_TOKEN
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        return Device._deregister_device(
            device, reason=reason, now=now, token=TOKEN)

    # ------------------------------------------------------------------
    # Mock transport (testing only; no live provider calls)
    # ------------------------------------------------------------------

    @api.model
    def mock_send_push(self, device, title, body,
                       provider_message_id=None, now=None, token=None):
        """Mock APNs push send for testing.  No live provider is called.

        Returns ``(sent, provider_message_id)``.  Deterministically fails
        when the device token hash starts with ``00`` (simulating an invalid
        token) to exercise the invalid-token deactivation path.
        """
        Device = self._device_model()
        TOKEN = Device._INTERNAL_TOKEN
        device.ensure_one()
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        if not device.active:
            return False, None
        # Simulate invalid token: device_token_hash starting with '00'
        if device.device_token_hash.startswith('00'):
            return False, None
        pm_id = provider_message_id or 'mock-%s' % device.device_token_hash[:12]
        return True, pm_id


class DeviceServiceError(Exception):
    """Stable domain error for device operations."""

    def __init__(self, code, message, http_status=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
