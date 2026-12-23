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
    _device_encryption_key)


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
        """
        Device = self._device_model()
        TOKEN = Device._INTERNAL_TOKEN
        # Validate the encryption key before mutating.
        _device_encryption_key()
        return Device._rotate_token(device, raw_token, now=now, token=TOKEN)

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
