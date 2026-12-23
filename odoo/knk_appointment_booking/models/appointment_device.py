# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Private customer device registrations for push notification delivery.

A device represents one authenticated customer's installation of the mobile
app.  The raw push token is never stored in plaintext: only its SHA-256
digest is indexed for lookup/uniqueness and an AES-GCM encrypted copy is
kept for future APNs/FCM delivery.  The encryption key comes exclusively
from the ``KNK_ABOOK_DEVICE_TOKEN_SECRET`` environment variable; nothing is
persisted to ``ir.config_parameter``.

Security properties:

* only hashes and encrypted ciphertext are persisted; the raw push token
  exists only in memory during registration/rotation;
* the model has no ACL entry, generic create/write/unlink calls raise
  ``AccessError`` and every helper is underscore-private, so it is not
  reachable through RPC;
* a token hash is globally unique: one physical device cannot be registered
  by two customers, and concurrent duplicate registration is serialized at
  the database level;
* device deregistration is soft deactivation (``active = False``), not row
  deletion, so audit history is preserved;
* customer deletion does not silently cascade-delete device records
  (``ondelete='restrict'``).
"""

import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError


DEVICE_TOKEN_ENV = 'KNK_ABOOK_DEVICE_TOKEN_SECRET'
DEVICE_TOKEN_MIN_KEY_BYTES = 32
DEVICE_TOKEN_KEY_VERSION = 1
DEVICE_TOKEN_NONCE_BYTES = 12

#: Exact PostgreSQL index name for the global uniqueness constraint on
#: ``appointment.device.device_token_hash`` (table ``appointment_device`` +
#: UniqueIndex key ``device_token_hash_uniq`` via Odoo's ``full_name``).
#: Only this exact name is mapped to the registration conflict; any other
#: or unidentified unique violation is re-raised untouched.
DEVICE_TOKEN_HASH_UNIQUE_INDEX = 'appointment_device_device_token_hash_uniq'


class DeviceTokenError(Exception):
    """Device token encryption material is missing, invalid or unsafe."""


def _device_encryption_key():
    """Return the device-token encryption key from the environment.

    Fails closed when the variable is unset, empty or too short.  The value
    is never logged and never included in exception messages.
    """
    raw = os.environ.get(DEVICE_TOKEN_ENV)
    if not raw or not raw.strip():
        raise DeviceTokenError(
            'Device token encryption is not configured: '
            'KNK_ABOOK_DEVICE_TOKEN_SECRET is missing.')
    key_bytes = raw.strip().encode('utf-8')
    if len(key_bytes) not in (16, 24, 32):
        raise DeviceTokenError(
            'Device token encryption key has an invalid length.')
    return key_bytes


def encrypt_device_token(raw_token):
    """Encrypt a raw push token with AES-GCM and return storage text.

    Storage format: ``key_version:nonce_base64:ciphertext_tag_base64`` where
    nonce is 12 random bytes and ciphertext_tag is the AES-GCM output
    (ciphertext + 16-byte authentication tag).
    """
    key = _device_encryption_key()
    aesgcm = AESGCM(key)
    nonce = os.urandom(DEVICE_TOKEN_NONCE_BYTES)
    ciphertext_tag = aesgcm.encrypt(nonce, raw_token.encode('utf-8'), None)
    return '%d:%s:%s' % (
        DEVICE_TOKEN_KEY_VERSION,
        base64.urlsafe_b64encode(nonce).rstrip(b'=').decode('ascii'),
        base64.urlsafe_b64encode(ciphertext_tag).rstrip(b'=').decode('ascii'))


def decrypt_device_token(stored):
    """Decrypt stored storage text back to the raw push token.

    Returns ``None`` when the stored value cannot be parsed or decrypted
    (corrupt or rotated key material).  Never raises for malformed input so
    callers can degrade gracefully.
    """
    if not isinstance(stored, str) or not stored:
        return None
    try:
        parts = stored.split(':')
        if len(parts) != 3:
            return None
        key_version = int(parts[0])
        if key_version != DEVICE_TOKEN_KEY_VERSION:
            return None
        nonce = base64.urlsafe_b64decode(parts[1] + '==')
        ciphertext_tag = base64.urlsafe_b64decode(parts[2] + '==')
        key = _device_encryption_key()
        aesgcm = AESGCM(key)
        raw = aesgcm.decrypt(nonce, ciphertext_tag, None)
        return raw.decode('utf-8')
    except Exception:
        return None


def normalize_device_token(raw_token):
    """Return the canonical, normalized form of a device push token.

    A single rule (leading/trailing whitespace stripped) is applied at the
    ONE place every hash, lock derivation and encryption depends on, so that
    registration and rotation derive the same hash and the same advisory-lock
    identity for equivalent input.  No other normalization is applied and no
    case folding is performed (opaque push tokens are case-sensitive).
    """
    if not isinstance(raw_token, str):
        raise ValidationError(_('The device token is invalid.'))
    return raw_token.strip()


def hash_device_token(raw_token):
    """Return the SHA-256 digest of a normalized device push token."""
    import hashlib
    normalized = normalize_device_token(raw_token)
    return hashlib.sha256(normalized.encode('utf-8')).hexdigest()


class AppointmentDevice(models.Model):
    _name = 'appointment.device'
    _description = 'Appointment Customer Device'
    _order = 'last_used_at desc, id desc'
    _rec_name = None

    _INTERNAL_TOKEN = object()

    _device_token_hash_uniq = models.UniqueIndex(
        '(device_token_hash)',
        "The device token digest must be unique globally.")
    _encryption_key_version_positive = models.Constraint(
        'CHECK(encryption_key_version >= 1)',
        "The encryption key version must be positive.")

    customer_id = fields.Many2one(
        'res.partner', required=True, index=True, ondelete='restrict',
        copy=False, groups='base.group_system',
        help="Server-side resolved customer identity. Never supplied by the "
             "client and never backed by a customer res.users account.")
    platform = fields.Selection(
        [('ios', 'iOS'), ('android', 'Android')],
        required=True, index=True, copy=False,
        help="Mobile platform. Android is the first-release platform; "
             "iOS is accepted for the later iOS rollout.")
    device_token_hash = fields.Char(
        required=True, size=64, index=True, copy=False,
        groups='base.group_system',
        help="SHA-256 digest of the normalized device push token. The raw "
             "token is never persisted.")
    encrypted_device_token = fields.Text(
        required=True, copy=False, groups='base.group_system',
        help="AES-GCM encrypted raw device token for future APNs/FCM "
             "delivery. The raw token is never stored or returned.")
    encryption_key_version = fields.Integer(
        required=True, default=1, copy=False,
        groups='base.group_system',
        help="Key version used to encrypt the device token.")
    device_name = fields.Char(copy=False,
        help="Client-friendly display name for the device.")
    app_version = fields.Char(copy=False,
        help="Client application version at registration time.")
    active = fields.Boolean(
        default=True, index=True, copy=False,
        help="Soft deactivation flag. Deregistration sets this to False; "
             "the row is retained for audit.")
    registered_at = fields.Datetime(
        required=True, default=fields.Datetime.now, index=True, copy=False)
    last_used_at = fields.Datetime(index=True, copy=False)
    revoked_at = fields.Datetime(copy=False)
    revoke_reason = fields.Selection(
        [('logout', 'Logout'),
         ('logout_all', 'Logout All Devices'),
         ('customer_deleted', 'Customer Deleted'),
         ('invalid_token', 'Invalid Push Token')],
        copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(
            _('Devices are managed by the device service.'))

    def write(self, vals):
        raise AccessError(
            _('Devices are managed by the device service.'))

    def unlink(self):
        raise AccessError(
            _('Devices are retained as audit evidence.'))

    def _check_internal(self, token):
        if token is not self._INTERNAL_TOKEN:
            raise AccessError(
                _('Devices are managed by the device service.'))

    def _write_internal(self, values, token=None):
        self._check_internal(token)
        return super().write(values)

    @api.model
    def _create_device(self, customer, platform, raw_token, device_name=None,
                       app_version=None, now=None, token=None):
        """Create or reuse one device registration for a customer.

        Returns ``(device, created)`` where ``created`` is True when a new
        row was inserted and False when an existing row was reused for a
        duplicate token registration by the same customer.

        A raw push token belongs to only one customer at a time: if the same
        token hash is already owned by a different customer, registration
        fails closed with a conflict.
        """
        self._check_internal(token)
        if getattr(customer, '_name', None) != 'res.partner' \
                or len(customer) != 1 or not customer.exists():
            raise ValidationError(
                _('The customer must be an existing partner record.'))
        if platform not in ('ios', 'android'):
            raise ValidationError(_('The device platform is invalid.'))
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())

        normalized_token = normalize_device_token(raw_token)
        token_hash = hash_device_token(normalized_token)
        encrypted = encrypt_device_token(normalized_token)

        # Serialize duplicate-token registration so concurrent requests
        # cannot both insert the same token hash.
        import hashlib
        digest = hashlib.sha256(
            f'device.token|{token_hash}'.encode('utf-8')).digest()
        lock_key = int.from_bytes(digest[:8], 'big', signed=True)
        self.env.cr.execute(
            'SELECT pg_advisory_xact_lock(%s)', [lock_key])

        # Search across ALL rows: the global unique index on
        # device_token_hash is not conditional on ``active``, so a
        # soft-deactivated row still owns its digest. Without active_test=False
        # a deactivated row would be missed here and the insert below would
        # hit the unique index instead of reactivating (same customer) or
        # failing closed (another customer).
        existing = self.with_context(active_test=False).search(
            [('device_token_hash', '=', token_hash)], limit=1)
        if existing:
            if existing.customer_id != customer:
                # Same physical device registered by a different customer:
                # fail closed, do not transfer ownership.
                raise ValidationError(
                    _('This device is already registered to another customer.'))
            # Same customer re-registering: update metadata, keep the row.
            return self._create_device_write(existing, {
                'platform': platform,
                'encrypted_device_token': encrypted,
                'encryption_key_version': DEVICE_TOKEN_KEY_VERSION,
                'device_name': device_name or existing.device_name,
                'app_version': app_version or existing.app_version,
                'active': True,
                'revoked_at': False,
                'revoke_reason': False,
                'last_used_at': now,
            }, token=token), False

        device = self._create_device_write(None, {
            'customer_id': customer.id,
            'platform': platform,
            'device_token_hash': token_hash,
            'encrypted_device_token': encrypted,
            'encryption_key_version': DEVICE_TOKEN_KEY_VERSION,
            'device_name': device_name or False,
            'app_version': app_version or False,
            'active': True,
            'registered_at': now,
            'last_used_at': now,
        }, token=token)
        return device, True

    def _create_device_write(self, existing, values, token=None):
        """Perform the registration write inside a savepoint backstop.

        The advisory lock serializes concurrent registrations for the same
        token hash, but a concurrent rotation (or a transaction whose snapshot
        predates a commit) can still make the write hit the global unique
        index.  Roll back to the savepoint and map ONLY the token-hash unique
        index violation to the documented registration conflict
        (``ValidationError`` -> 409 at the controller); any other or
        unidentified unique violation re-raises untouched so it cannot be
        misclassified.
        """
        import psycopg2
        try:
            with self.env.cr.savepoint():
                if existing is not None:
                    existing._write_internal(values, token=token)
                    existing.invalidate_recordset()
                    return existing
                return super(AppointmentDevice, self).create(values)
        except psycopg2.errors.UniqueViolation as exc:
            diag = getattr(exc, 'diag', None)
            constraint = (diag.constraint_name or '') if diag else ''
            if constraint != DEVICE_TOKEN_HASH_UNIQUE_INDEX:
                raise
            if existing is not None:
                existing.invalidate_recordset()
            # Raise the same conflict message the service maps to the
            # documented 409 DEVICE_TOKEN_CONFLICT so the race backstop
            # produces identical registration-conflict behavior.
            raise ValidationError(
                _('This device is already registered to another customer.')
            ) from None

    @api.model
    def _rotate_token(self, device, raw_token, now=None, token=None):
        """Atomically replace the device's encrypted token and hash.

        Returns the new device token hash.  The old token is no longer usable
        after a successful rotation.  The caller must ensure the device
        belongs to the correct customer before calling.

        Rotation preserves ``active``, ``revoked_at`` and ``revoke_reason``
        exactly: it never reactivates a deregistered device.  Explicit
        reactivation happens only via re-registration (_create_device).
        Hash and ciphertext are written in one internal write within the
        caller's transaction, so they can never diverge; any failure before
        commit leaves the old token fully valid.
        """
        self._check_internal(token)
        device.ensure_one()
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        if not device.exists():
            raise ValidationError(_('The device is invalid.'))
        normalized_token = normalize_device_token(raw_token)
        token_hash = hash_device_token(normalized_token)
        encrypted = encrypt_device_token(normalized_token)
        device._write_internal({
            'device_token_hash': token_hash,
            'encrypted_device_token': encrypted,
            'encryption_key_version': DEVICE_TOKEN_KEY_VERSION,
            'last_used_at': now,
        }, token=token)
        return token_hash

    @api.model
    def _deregister_device(self, device, reason='logout', now=None,
                           token=None):
        """Soft-deactivate one device registration.

        The row is retained for audit history; only ``active`` is set to
        False and revocation metadata is recorded.
        """
        self._check_internal(token)
        device.ensure_one()
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        device._write_internal({
            'active': False,
            'revoked_at': now,
            'revoke_reason': reason,
        }, token=token)
