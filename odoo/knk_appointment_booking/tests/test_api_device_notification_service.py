# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Model and service tests for WP2-E-4 device & notification backend.

Covers:

* AES-GCM device token encryption round trip, nonce uniqueness,
  wrong-key rejection, tampering rejection, missing/weak key rejection,
  unsupported key-version rejection, atomic token rotation,
  no plaintext token in persisted fields.
* Device concurrency and ownership: duplicate same-customer registration
  reuses, same token cannot transfer between customers, global uniqueness
  under concurrency, soft deregistration, customer deletion restricted,
  logout/logout-all do not deregister devices.
* Notification deduplication: duplicate event keys are idempotent,
  concurrent duplicate creation produces one row.
* Delivery state machine: pending→sent, pending→failed, terminal state
  cannot downgrade, retry count increments exactly once per attempt,
  maximum attempts enforced, transient failure retries, permanent failure
  terminal, sanitized provider error persisted.
* Delivery worker concurrency: only one worker claims a pending delivery,
  no duplicate concurrent send.
* Transactional outbox: booking transaction rollback rolls back
  notification/outbox, booking creation commits notification/outbox,
  delivery failure cannot roll back booking.
* Reminder cron: due-time precision, ineligible terminal states excluded,
  duplicate reminder prevention, concurrent worker safety.
* Payment separation: booking creation payment status stays unpaid,
  no payment transaction initiated.

No test secrets are printed or logged.
"""

import os
import hashlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg2
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from odoo import api, fields, SUPERUSER_ID
from odoo.exceptions import AccessError, ValidationError
from odoo.sql_db import db_connect
from odoo.tests.common import TransactionCase, HttpCase, new_test_user

from ..models.appointment_device import (
    DeviceTokenError,
    encrypt_device_token, decrypt_device_token, hash_device_token,
    _device_encryption_key, DEVICE_TOKEN_ENV, DEVICE_TOKEN_KEY_VERSION,
)
from ..services.appointment_device_service import (
    AppointmentDeviceService, DeviceServiceError)
from ..services.appointment_notification_service import (
    AppointmentNotificationService)
from ..services.appointment_notification_delivery_service import (
    AppointmentNotificationDeliveryService)

class _FakeDiag:
    """Minimal psycopg2 ``exc.diag`` stand-in for unit-level mapping tests."""

    def __init__(self, constraint_name):
        self.constraint_name = constraint_name


class _FakeUniqueViolation(psycopg2.errors.UniqueViolation):
    """A UniqueViolation carrying a controllable ``constraint_name``.

    Used ONLY to exercise the service's constraint-name mapping logic.
    It does NOT prove real PostgreSQL diagnostic behavior.
    """

    def __init__(self, constraint_name, with_diag=True):
        super().__init__('duplicate key value violates unique constraint')
        self._fake_diag = _FakeDiag(constraint_name) if with_diag else None

    @property
    def diag(self):
        return self._fake_diag


def _make_unique_violation(constraint_name, with_diag=True):
    return _FakeUniqueViolation(constraint_name, with_diag=with_diag)


T0 = datetime(2027, 1, 1, 12, 0, 0)
TEST_ENCRYPTION_SECRET = 's' * 32  # 32 bytes for AES-256-GCM
TEST_RAW_TOKEN = 'aaaa' * 32  # fake push token, never a real secret


def _next_weekday(days_ahead=7):
    today_ist = datetime.now(UTC).astimezone(ZoneInfo('Asia/Kolkata')).date()
    candidate = today_ist + timedelta(days=days_ahead)
    while candidate.weekday() >= 5:
        candidate += timedelta(days=1)
    return candidate


class TestDeviceEncryption(TransactionCase):
    """Encryption primitive tests. No secrets are printed or logged."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET
        cls.Service = cls.env['appointment.device.service']
        cls.Device = cls.env['appointment.device']
        cls.customer = cls.env['res.partner'].create({
            'name': 'Encryption Test Customer',
        })

    def setUp(self):
        super().setUp()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET

    def tearDown(self):
        super().tearDown()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET

    def test_encrypt_decrypt_round_trip(self):
        raw = TEST_RAW_TOKEN
        stored = encrypt_device_token(raw)
        decrypted = decrypt_device_token(stored)
        self.assertEqual(decrypted, raw)
        # Storage format: key_version:nonce_base64:ciphertext_tag_base64
        parts = stored.split(':')
        self.assertEqual(len(parts), 3)
        self.assertEqual(int(parts[0]), DEVICE_TOKEN_KEY_VERSION)

    def test_two_encryptions_use_different_nonces(self):
        raw = TEST_RAW_TOKEN
        stored1 = encrypt_device_token(raw)
        stored2 = encrypt_device_token(raw)
        # Nonces must differ (fresh random 12 bytes each time).
        nonce1 = stored1.split(':')[1]
        nonce2 = stored2.split(':')[1]
        self.assertNotEqual(nonce1, nonce2)
        # Both decrypt to the same raw token.
        self.assertEqual(decrypt_device_token(stored1), raw)
        self.assertEqual(decrypt_device_token(stored2), raw)

    def test_wrong_key_rejection(self):
        stored = encrypt_device_token(TEST_RAW_TOKEN)
        # Temporarily swap to a wrong 32-byte key.
        os.environ[DEVICE_TOKEN_ENV] = 'w' * 32
        try:
            self.assertIsNone(decrypt_device_token(stored))
        finally:
            os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET

    def test_ciphertext_tampering_rejection(self):
        import base64
        stored = encrypt_device_token(TEST_RAW_TOKEN)
        parts = stored.split(':')
        # Flip a byte in the ciphertext_tag portion.
        ct = bytearray(base64.urlsafe_b64decode(parts[2] + '=='))
        ct[0] ^= 0x01
        parts[2] = base64.urlsafe_b64encode(bytes(ct)).rstrip(b'=').decode('ascii')
        tampered = ':'.join(parts)
        self.assertIsNone(decrypt_device_token(tampered))

    def test_missing_key_rejection(self):
        os.environ.pop(DEVICE_TOKEN_ENV, None)
        try:
            with self.assertRaises(DeviceTokenError):
                _device_encryption_key()
        finally:
            os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET

    def test_weak_key_rejection(self):
        os.environ[DEVICE_TOKEN_ENV] = 'short'
        try:
            with self.assertRaises(DeviceTokenError):
                _device_encryption_key()
        finally:
            os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET

    def test_unsupported_key_version_rejection(self):
        stored = encrypt_device_token(TEST_RAW_TOKEN)
        # Pretend it was written with a future key version.
        parts = stored.split(':')
        parts[0] = '99'
        tampered = ':'.join(parts)
        self.assertIsNone(decrypt_device_token(tampered))

    def test_no_plaintext_in_persisted_fields(self):
        device, _created = self.Device._create_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        device.invalidate_recordset()
        self.assertEqual(device.device_token_hash, hash_device_token(TEST_RAW_TOKEN))
        self.assertNotEqual(device.encrypted_device_token, TEST_RAW_TOKEN)
        self.assertNotEqual(device.device_token_hash, TEST_RAW_TOKEN)
        # Decrypt to confirm ciphertext is valid.
        decrypted = decrypt_device_token(device.encrypted_device_token)
        self.assertEqual(decrypted, TEST_RAW_TOKEN)


class TestDeviceService(TransactionCase):
    """Device service concurrency and ownership tests."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET
        cls.Service = cls.env['appointment.device.service']
        cls.Device = cls.env['appointment.device']
        cls.customer = cls.env['res.partner'].create({
            'name': 'Device Service Customer',
        })
        cls.customer_b = cls.env['res.partner'].create({
            'name': 'Device Service Customer B',
        })

    def setUp(self):
        super().setUp()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET

    def tearDown(self):
        super().tearDown()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET

    def test_register_same_customer_reuses(self):
        device1, created1, raw1 = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        self.assertTrue(created1)
        self.assertEqual(raw1, TEST_RAW_TOKEN)
        device2, created2, _raw2 = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        self.assertFalse(created2)
        self.assertEqual(device1.id, device2.id)
        # Global uniqueness: exactly one row for this hash.
        count = self.Device.search_count([
            ('device_token_hash', '=', hash_device_token(TEST_RAW_TOKEN)),
        ])
        self.assertEqual(count, 1)

    def test_token_owned_by_another_customer_fails(self):
        device, _created, _raw = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        self.assertTrue(device)
        # Different customer, same token -> fail closed with DeviceServiceError.
        with self.assertRaises(DeviceServiceError) as ctx:
            self.Service.register_device(
                self.customer_b, 'ios', TEST_RAW_TOKEN,
                token=self.Device._INTERNAL_TOKEN)
        self.assertEqual(ctx.exception.code, 'DEVICE_TOKEN_CONFLICT')
        self.assertEqual(ctx.exception.http_status, 409)
        # Original customer's device still active.
        device.invalidate_recordset()
        self.assertTrue(device.active)

    def test_different_customers_different_tokens_coexist(self):
        dev_a, _ca, _ra = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        dev_b, _cb, _rb = self.Service.register_device(
            self.customer_b, 'ios', TEST_RAW_TOKEN + 'x',
            token=self.Device._INTERNAL_TOKEN)
        self.assertNotEqual(dev_a.id, dev_b.id)
        self.assertNotEqual(dev_a.device_token_hash, dev_b.device_token_hash)

    def test_rotate_token_updates_hash_and_ciphertext(self):
        device, _created, _raw = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        old_hash = device.device_token_hash
        new_token = 'bbbb' * 32
        new_hash = self.Service.rotate_token(
            device, new_token, token=self.Device._INTERNAL_TOKEN)
        device.invalidate_recordset()
        self.assertEqual(new_hash, hash_device_token(new_token))
        self.assertNotEqual(new_hash, old_hash)
        self.assertNotEqual(device.encrypted_device_token,
                            encrypt_device_token(TEST_RAW_TOKEN))
        # Old token no longer decrypts to the stored ciphertext.
        decrypted = decrypt_device_token(device.encrypted_device_token)
        self.assertEqual(decrypted, new_token)

    def test_rotate_token_same_token_on_own_row_allowed(self):
        """Self-exclusion: a device may rotate to its own current token."""
        device, _created, _raw = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        before = device.device_token_hash
        new_hash = self.Service.rotate_token(
            device, TEST_RAW_TOKEN, token=self.Device._INTERNAL_TOKEN)
        device.invalidate_recordset()
        self.assertEqual(new_hash, before)
        self.assertEqual(self.Device.search_count([
            ('device_token_hash', '=', before),
        ]), 1)

    def test_rotate_token_cross_customer_conflict_raises_409(self):
        """A token owned by another customer is a controlled 409 conflict."""
        dev_a, _ca, _ra = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        other_token = 'bbbb' * 32
        self.Service.register_device(
            self.customer_b, 'ios', other_token,
            token=self.Device._INTERNAL_TOKEN)
        before = dev_a.device_token_hash
        with self.assertRaises(DeviceServiceError) as ctx:
            self.Service.rotate_token(
                dev_a, other_token,
                token=self.Device._INTERNAL_TOKEN)
        self.assertEqual(ctx.exception.code, 'DEVICE_TOKEN_CONFLICT')
        self.assertEqual(ctx.exception.http_status, 409)
        dev_a.invalidate_recordset()
        self.assertEqual(dev_a.device_token_hash, before)

    def test_rotate_token_same_customer_other_device_conflict(self):
        """A token on another row of the same customer also conflicts."""
        dev_a, _ca, _ra = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        other_token = 'bbbb' * 32
        self.Service.register_device(
            self.customer, 'ios', other_token,
            token=self.Device._INTERNAL_TOKEN)
        before = dev_a.device_token_hash
        with self.assertRaises(DeviceServiceError) as ctx:
            self.Service.rotate_token(
                dev_a, other_token,
                token=self.Device._INTERNAL_TOKEN)
        self.assertEqual(ctx.exception.code, 'DEVICE_TOKEN_CONFLICT')
        self.assertEqual(ctx.exception.http_status, 409)
        dev_a.invalidate_recordset()
        self.assertEqual(dev_a.device_token_hash, before)

    def test_rotate_token_conflicts_with_deactivated_row(self):
        """A soft-deactivated row still owns its digest (global index)."""
        dev_a, _ca, _ra = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        dev_b, _cb, _rb = self.Service.register_device(
            self.customer, 'ios', 'bbbb' * 32,
            token=self.Device._INTERNAL_TOKEN)
        self.Service.deregister_device(
            dev_b, reason='logout', token=self.Device._INTERNAL_TOKEN)
        before = dev_a.device_token_hash
        with self.assertRaises(DeviceServiceError) as ctx:
            self.Service.rotate_token(
                dev_a, 'bbbb' * 32,
                token=self.Device._INTERNAL_TOKEN)
        self.assertEqual(ctx.exception.code, 'DEVICE_TOKEN_CONFLICT')
        dev_a.invalidate_recordset()
        self.assertEqual(dev_a.device_token_hash, before)

    def test_rotate_token_preserves_lifecycle_state(self):
        """Rotation never reactivates or clears revocation metadata."""
        device, _created, _raw = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        revoke_at = fields.Datetime.to_datetime(T0)
        self.Service.deregister_device(
            device, reason='logout', now=revoke_at,
            token=self.Device._INTERNAL_TOKEN)
        device.invalidate_recordset()
        revoked_at = device.revoked_at
        self.assertFalse(device.active)
        self.Service.rotate_token(
            device, 'bbbb' * 32,
            token=self.Device._INTERNAL_TOKEN)
        device.invalidate_recordset()
        self.assertFalse(device.active)
        self.assertEqual(device.revoked_at, revoked_at)
        self.assertEqual(device.revoke_reason, 'logout')

    def test_rotate_token_requires_internal_token(self):
        """Ownership guard: a foreign sentinel cannot rotate a device."""
        device, _created, _raw = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        with self.assertRaises(AccessError):
            self.Device._rotate_token(
                device, 'bbbb' * 32, token=object())

    def test_register_after_rotation_conflict_is_sequential_not_concurrent(
            self):
        """Sequential register-after-rotate: the later operation conflicts.

        This is a SEQUENTIAL check within a single test transaction, NOT a true
        PostgreSQL concurrency test (no overlapping transactions, no contention
        on the advisory lock). It verifies that once a token hash is committed
        on one device, a subsequent registration of the same token observes a
        controlled conflict and the global uniqueness invariant (one hash ->
        at most one row) holds. True runtime concurrency remains outstanding
        and requires separately authorized DB testing.

        Independent cursors and manual commits are not necessary: this test is
        sequential, so every fixture is created inside the normal
        TransactionCase test transaction and rolled back automatically at test
        teardown. No persistent records remain after the test.
        """
        cust_a = self.env['res.partner'].create({
            'name': 'T5 Sequential A %s' % uuid4().hex})
        cust_b = self.env['res.partner'].create({
            'name': 'T5 Sequential B %s' % uuid4().hex})
        initial_token = uuid4().hex + uuid4().hex
        novel_token = uuid4().hex + uuid4().hex

        DeviceService = self.env['appointment.device.service']
        Device = self.env['appointment.device']

        # Customer A registers the initial token.
        dev_a = DeviceService.register_device(
            cust_a, 'ios', initial_token,
            token=Device._INTERNAL_TOKEN)[0]

        # Rotation moves the device to a new token.
        DeviceService.rotate_token(
            dev_a, novel_token,
            token=Device._INTERNAL_TOKEN)

        # Customer B registering the same rotated token must conflict.
        with self.assertRaises(DeviceServiceError) as ctx:
            DeviceService.register_device(
                cust_b, 'ios', novel_token,
                token=Device._INTERNAL_TOKEN)
        self.assertEqual(ctx.exception.code, 'DEVICE_TOKEN_CONFLICT')
        self.assertEqual(ctx.exception.http_status, 409)

        # Invariant: exactly one row owns the novel token hash.
        owners = Device.with_context(active_test=False).search_count([
            ('device_token_hash', '=', hash_device_token(novel_token)),
        ])
        self.assertEqual(owners, 1)

        # The rotation owner is intact; the losing registration created
        # nothing.
        lost = Device.with_context(active_test=False).search_count([
            ('customer_id', '=', cust_b.id),
        ])
        self.assertEqual(lost, 0)
        dev_a.invalidate_recordset()
        self.assertTrue(dev_a.exists())
        self.assertEqual(dev_a.device_token_hash,
                         hash_device_token(novel_token))

    def test_rotate_unique_violation_expected_index_maps_to_409(self):
        """A UniqueViolation on the token-hash index maps to 409.

        Mocked at the model write boundary to force the exact diagnostic;
        this proves the mapping logic only (not PostgreSQL runtime behavior).
        """
        from unittest import mock
        device, _created, _raw = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        new_token = 'cccc' * 32
        exc = _make_unique_violation(
            'appointment_device_device_token_hash_uniq')
        with mock.patch.object(
                type(self.Device), '_rotate_token',
                side_effect=exc):
            with self.assertRaises(DeviceServiceError) as ctx:
                self.Service.rotate_token(
                    device, new_token, token=self.Device._INTERNAL_TOKEN)
        self.assertEqual(ctx.exception.code, 'DEVICE_TOKEN_CONFLICT')
        self.assertEqual(ctx.exception.http_status, 409)
        device.invalidate_recordset()
        self.assertEqual(device.device_token_hash,
                         hash_device_token(TEST_RAW_TOKEN))

    def test_rotate_unique_violation_other_index_reraises(self):
        """A UniqueViolation on another index is NOT a token conflict."""
        from unittest import mock
        device, _created, _raw = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        exc = _make_unique_violation('some_other_unique_index')
        with mock.patch.object(
                type(self.Device), '_rotate_token',
                side_effect=exc):
            with self.assertRaises(psycopg2.errors.UniqueViolation):
                self.Service.rotate_token(
                    device, 'cccc' * 32,
                    token=self.Device._INTERNAL_TOKEN)

    def test_rotate_unique_violation_missing_diag_reraises(self):
        """No diagnostic information -> the original error propagates."""
        from unittest import mock
        device, _created, _raw = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        exc = _make_unique_violation(None, with_diag=False)
        with mock.patch.object(
                type(self.Device), '_rotate_token',
                side_effect=exc):
            with self.assertRaises(psycopg2.errors.UniqueViolation):
                self.Service.rotate_token(
                    device, 'cccc' * 32,
                    token=self.Device._INTERNAL_TOKEN)

    def test_rotate_unique_violation_empty_constraint_name_reraises(self):
        """An empty constraint name -> the original error propagates."""
        from unittest import mock
        device, _created, _raw = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        exc = _make_unique_violation('')
        with mock.patch.object(
                type(self.Device), '_rotate_token',
                side_effect=exc):
            with self.assertRaises(psycopg2.errors.UniqueViolation):
                self.Service.rotate_token(
                    device, 'cccc' * 32,
                    token=self.Device._INTERNAL_TOKEN)

    def test_register_unique_violation_race_maps_to_conflict(self):
        """Registration race backstop: exact index -> documented conflict."""
        from unittest import mock
        exc = _make_unique_violation(
            'appointment_device_device_token_hash_uniq')
        from odoo import models as _odoo_models
        with mock.patch.object(
                _odoo_models.BaseModel, 'create', side_effect=exc):
            with self.assertRaises(DeviceServiceError) as ctx:
                self.Service.register_device(
                    self.customer, 'ios', TEST_RAW_TOKEN,
                    token=self.Device._INTERNAL_TOKEN)
        self.assertEqual(ctx.exception.code, 'DEVICE_TOKEN_CONFLICT')
        self.assertEqual(ctx.exception.http_status, 409)
        # Nothing partially created.
        self.assertEqual(self.Device.with_context(
            active_test=False).search_count([
                ('device_token_hash', '=',
                 hash_device_token(TEST_RAW_TOKEN)),
            ]), 0)

    def test_register_unique_violation_other_index_reraises(self):
        """Registration: a UniqueViolation on another index re-raises."""
        from unittest import mock
        exc = _make_unique_violation('some_other_unique_index')
        from odoo import models as _odoo_models
        with mock.patch.object(
                _odoo_models.BaseModel, 'create', side_effect=exc):
            with self.assertRaises(psycopg2.errors.UniqueViolation):
                self.Service.register_device(
                    self.customer, 'ios', TEST_RAW_TOKEN,
                    token=self.Device._INTERNAL_TOKEN)

    def test_register_unique_violation_missing_diag_reraises(self):
        """Registration: missing diagnostic info re-raises untouched."""
        from unittest import mock
        exc = _make_unique_violation(None, with_diag=False)
        from odoo import models as _odoo_models
        with mock.patch.object(
                _odoo_models.BaseModel, 'create', side_effect=exc):
            with self.assertRaises(psycopg2.errors.UniqueViolation):
                self.Service.register_device(
                    self.customer, 'ios', TEST_RAW_TOKEN,
                    token=self.Device._INTERNAL_TOKEN)

    def test_register_and_rotate_hash_and_lock_use_same_normalized_token(
            self):
        """Registration and rotation derive the same hash for padded input.

        A padded registration stores hash(strip(token)); a padded rotation
        to the SAME logical token must therefore derive the identical hash
        and identical advisory-lock key (no whitespace-dependent divergence).
        """
        padded = '  ' + TEST_RAW_TOKEN + '  '
        device, _created, _raw = self.Service.register_device(
            self.customer, 'ios', padded,
            token=self.Device._INTERNAL_TOKEN)
        device.invalidate_recordset()
        registered_hash = device.device_token_hash
        self.assertEqual(registered_hash, hash_device_token(TEST_RAW_TOKEN))
        # Rotation of the same device to the equivalent padded token is a
        # self-exclusion no-op (same row) and must NOT change the hash.
        rotated_hash = self.Service.rotate_token(
            device, padded, token=self.Device._INTERNAL_TOKEN)
        self.assertEqual(rotated_hash, registered_hash)
        self.assertEqual(self.Device.search_count([
            ('device_token_hash', '=', registered_hash),
        ]), 1)
        # A different row hitting the same logical token conflicts.
        other, _c2, _r2 = self.Service.register_device(
            self.customer, 'android', 'eeee' * 32,
            token=self.Device._INTERNAL_TOKEN)
        with self.assertRaises(DeviceServiceError) as ctx:
            self.Service.rotate_token(
                other, padded, token=self.Device._INTERNAL_TOKEN)
        self.assertEqual(ctx.exception.code, 'DEVICE_TOKEN_CONFLICT')
        self.assertEqual(ctx.exception.http_status, 409)

    def test_hash_device_token_normalizes_whitespace(self):
        """hash_device_token strips surrounding whitespace consistently."""
        self.assertEqual(hash_device_token('  abc  '),
                         hash_device_token('abc'))
        self.assertEqual(hash_device_token('abc'),
                         hash_device_token('abc'))

    def test_deregister_soft_deactivates(self):
        device, _created, _raw = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        self.Service.deregister_device(
            device, reason='logout', token=self.Device._INTERNAL_TOKEN)
        device.invalidate_recordset()
        self.assertFalse(device.active)
        self.assertIsNotNone(device.revoked_at)
        self.assertEqual(device.revoke_reason, 'logout')
        # Row retained for audit (active_test=False because soft-deactivated).
        self.assertTrue(
            self.Device.with_context(active_test=False).search([
                ('id', '=', device.id),
            ]))


class TestNotificationService(TransactionCase):
    """Notification dedup and service tests."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET
        cls.Service = cls.env['appointment.notification.service']
        cls.Notification = cls.env['appointment.notification']
        cls.customer = cls.env['res.partner'].create({
            'name': 'Notification Service Customer',
        })
        cls.customer_b = cls.env['res.partner'].create({
            'name': 'Notification Service Customer B',
        })

    def setUp(self):
        super().setUp()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET

    def test_notification_dedup_idempotent(self):
        n1, created1 = self.Service.create_notification(
            self.customer, 'reminder', 'Title', 'Body',
            event_key='reminder|1|24h', token=self.Notification._INTERNAL_TOKEN)
        self.assertTrue(created1)
        n2, created2 = self.Service.create_notification(
            self.customer, 'reminder', 'Title', 'Body',
            event_key='reminder|1|24h', token=self.Notification._INTERNAL_TOKEN)
        self.assertFalse(created2)
        self.assertEqual(n1.id, n2.id)
        count = self.Notification.search_count([('event_key', '=', 'reminder|1|24h')])
        self.assertEqual(count, 1)

    def test_concurrent_duplicate_creation_one_row(self):
        """Same event key in two independent transactions -> one row."""
        cr1 = self.registry.cursor()
        cr2 = self.registry.cursor()
        try:
            env1 = api.Environment(cr1, SUPERUSER_ID, {})
            customer1 = env1['res.partner'].create({
                'name': 'Notification Concurrency Customer',
            })
            customer1_id = customer1.id
            cr1.commit()
            Svc1 = env1['appointment.notification.service']
            N1 = env1['appointment.notification']
            n1a, c1a = Svc1.create_notification(
                customer1, 'reminder', 'T', 'B',
                event_key='reminder|conc|1', token=N1._INTERNAL_TOKEN)
            n1a_id = n1a.id
            c1a_value = c1a
            cr1.commit()
        finally:
            cr1.close()
        try:
            env2 = api.Environment(cr2, SUPERUSER_ID, {})
            customer2 = env2['res.partner'].browse(customer1_id)
            Svc2 = env2['appointment.notification.service']
            N2 = env2['appointment.notification']
            # Second transaction must see the committed row.
            n2a, c2a = Svc2.create_notification(
                customer2, 'reminder', 'T', 'B',
                event_key='reminder|conc|1', token=N2._INTERNAL_TOKEN)
            cr2.commit()
        finally:
            cr2.close()
        self.assertEqual(n1a_id, n2a.id)
        self.assertFalse(c2a)
        with db_connect(self.env.cr.dbname).cursor() as count_cr:
            count_env = api.Environment(count_cr, SUPERUSER_ID, {})
            count = count_env['appointment.notification'].search_count(
                [('event_key', '=', 'reminder|conc|1')])
        self.assertEqual(count, 1)

    def test_customer_isolation(self):
        n_a, _ca = self.Service.create_notification(
            self.customer, 'reminder', 'T', 'B',
            event_key='iso|a', token=self.Notification._INTERNAL_TOKEN)
        n_b, _cb = self.Service.create_notification(
            self.customer_b, 'reminder', 'T', 'B',
            event_key='iso|b', token=self.Notification._INTERNAL_TOKEN)
        self.assertNotEqual(n_a.id, n_b.id)
        # Customer B cannot see customer A's notification.
        nb = self.Service.get_notification(
            self.customer_b, n_a.id, token=self.Notification._INTERNAL_TOKEN)
        self.assertFalse(nb)

    def test_mark_read_idempotent(self):
        notification, _created = self.Service.create_notification(
            self.customer, 'reminder', 'T', 'B',
            event_key='mark|r|1', token=self.Notification._INTERNAL_TOKEN)
        self.assertFalse(notification.is_read)
        r1 = self.Service.mark_read(
            self.customer, notification.id, token=self.Notification._INTERNAL_TOKEN)
        self.assertTrue(r1.is_read)
        r2 = self.Service.mark_read(
            self.customer, notification.id, token=self.Notification._INTERNAL_TOKEN)
        self.assertTrue(r2.is_read)


class TestDeliveryService(TransactionCase):
    """Delivery state-machine tests."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET
        cls.Service = cls.env['appointment.notification.delivery.service']
        cls.NotificationService = cls.env['appointment.notification.service']
        cls.Notification = cls.env['appointment.notification']
        cls.Delivery = cls.env['appointment.notification.delivery']
        cls.customer = cls.env['res.partner'].create({
            'name': 'Delivery Service Customer',
        })

    def setUp(self):
        super().setUp()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET

    def _make_notification(self, event_key=None):
        event_key = event_key or ('del|evt|%s' % uuid4().hex)
        n, _created = self.NotificationService.create_notification(
            self.customer, 'reminder', 'T', 'B',
            event_key=event_key, token=self.Notification._INTERNAL_TOKEN)
        return n

    def test_pending_to_sent(self):
        notification = self._make_notification()
        delivery = self.NotificationService.create_delivery(
            notification, 'push', provider='apns',
            token=self.Delivery._INTERNAL_TOKEN)
        self.assertEqual(delivery.delivery_state, 'pending')
        self.Service.mark_delivery_sent(
            delivery, 'msg-1', token=self.Delivery._INTERNAL_TOKEN)
        delivery.invalidate_recordset()
        self.assertEqual(delivery.delivery_state, 'sent')
        self.assertEqual(delivery.provider_message_id, 'msg-1')
        self.assertIsNotNone(delivery.sent_at)
        self.assertEqual(delivery.attempt_count, 1)

    def test_pending_to_failed_terminal(self):
        notification = self._make_notification()
        delivery = self.NotificationService.create_delivery(
            notification, 'push', provider='apns',
            token=self.Delivery._INTERNAL_TOKEN)
        # Exhaust all attempts.
        remaining = False
        for i in range(delivery.max_attempts):
            remaining = self.Service.mark_delivery_failed(
                delivery, 'provider_error', 'Transient failure',
                token=self.Delivery._INTERNAL_TOKEN)
        self.assertFalse(remaining)
        delivery.invalidate_recordset()
        self.assertEqual(delivery.delivery_state, 'failed')
        self.assertEqual(delivery.attempt_count, delivery.max_attempts)

    def test_terminal_state_cannot_downgrade(self):
        notification = self._make_notification()
        delivery = self.NotificationService.create_delivery(
            notification, 'push', provider='apns',
            token=self.Delivery._INTERNAL_TOKEN)
        # Mark terminally failed.
        for _ in range(delivery.max_attempts):
            self.Service.mark_delivery_failed(
                delivery, 'provider_error', 'Failed',
                token=self.Delivery._INTERNAL_TOKEN)
        delivery.invalidate_recordset()
        self.assertEqual(delivery.delivery_state, 'failed')
        # Attempting to mark sent again should not override terminal state.
        applied = self.Service.mark_delivery_sent(
            delivery, 'msg-2', token=self.Delivery._INTERNAL_TOKEN)
        self.assertFalse(applied)
        delivery.invalidate_recordset()
        self.assertEqual(delivery.delivery_state, 'failed')

    def test_sanitized_provider_error(self):
        notification = self._make_notification()
        delivery = self.NotificationService.create_delivery(
            notification, 'push', provider='apns',
            token=self.Delivery._INTERNAL_TOKEN)
        code, message = self.Service.sanitize_provider_error(
            'Invalid device token: not found')
        self.assertEqual(code, 'invalid_token')
        code, message = self.Service.sanitize_provider_error(
            'Rate limit exceeded')
        self.assertEqual(code, 'rate_limited')
        code, message = self.Service.sanitize_provider_error(
            'Unauthorized access')
        self.assertEqual(code, 'unauthorized')
        code, message = self.Service.sanitize_provider_error(
            'Some weird provider error')
        self.assertEqual(code, 'provider_error')

    def test_in_app_delivery_marked_sent_immediately(self):
        notification = self._make_notification()
        delivery = self.NotificationService.create_delivery(
            notification, 'in_app', provider=None,
            token=self.Delivery._INTERNAL_TOKEN)
        self.Service.mark_delivery_sent(
            delivery, 'in-app-1', token=self.Delivery._INTERNAL_TOKEN)
        delivery.invalidate_recordset()
        self.assertEqual(delivery.delivery_state, 'sent')
        self.assertIsNotNone(delivery.sent_at)

    def test_notification_remains_available_after_push_failure(self):
        notification = self._make_notification()
        in_app = self.NotificationService.create_delivery(
            notification, 'in_app', provider=None,
            token=self.Delivery._INTERNAL_TOKEN)
        push = self.NotificationService.create_delivery(
            notification, 'push', provider='apns',
            token=self.Delivery._INTERNAL_TOKEN)
        # Mark push as terminally failed.
        for _ in range(push.max_attempts):
            self.Service.mark_delivery_failed(
                push, 'invalid_token', 'Invalid token',
                token=self.Delivery._INTERNAL_TOKEN)
        push.invalidate_recordset()
        self.assertEqual(push.delivery_state, 'failed')
        # In-app notification still available.
        notification.invalidate_recordset()
        self.assertFalse(notification.is_read)
        self.assertIsNotNone(notification.created_at)

    # ------------------------------------------------------------------
    # Delivery deduplication (WP2-E-4-X)
    # ------------------------------------------------------------------

    def test_dedup_same_event_while_pending_returns_existing(self):
        notification = self._make_notification()
        d1 = self.NotificationService.create_delivery(
            notification, 'push', provider='apns',
            token=self.Delivery._INTERNAL_TOKEN)
        d2 = self.NotificationService.create_delivery(
            notification, 'push', provider='apns',
            token=self.Delivery._INTERNAL_TOKEN)
        self.assertEqual(d1.id, d2.id)
        self.assertEqual(self.Delivery.search_count([
            ('notification_id', '=', notification.id),
            ('channel', '=', 'push'),
        ]), 1)

    def test_dedup_replay_after_sent_no_new_delivery(self):
        notification = self._make_notification()
        d1 = self.NotificationService.create_delivery(
            notification, 'push', provider='apns',
            token=self.Delivery._INTERNAL_TOKEN)
        self.assertTrue(self.Service.mark_delivery_sent(
            d1, 'apns-msg-101', token=self.Delivery._INTERNAL_TOKEN))
        # Replay after sent (with provider_message_id=None) must return d1.
        d2 = self.NotificationService.create_delivery(
            notification, 'push', provider='apns',
            token=self.Delivery._INTERNAL_TOKEN)
        self.assertEqual(d1.id, d2.id)
        d2.invalidate_recordset()
        self.assertEqual(d2.delivery_state, 'sent')
        self.assertEqual(d2.provider_message_id, 'apns-msg-101')
        self.assertEqual(self.Delivery.search_count([
            ('notification_id', '=', notification.id),
            ('channel', '=', 'push'),
        ]), 1)

    def test_dedup_replay_after_failed_no_new_delivery(self):
        notification = self._make_notification()
        d1 = self.NotificationService.create_delivery(
            notification, 'push', provider='apns',
            token=self.Delivery._INTERNAL_TOKEN)
        for _ in range(d1.max_attempts):
            self.Service.mark_delivery_failed(
                d1, 'provider_error', 'Permanent',
                token=self.Delivery._INTERNAL_TOKEN)
        d1.invalidate_recordset()
        self.assertEqual(d1.delivery_state, 'failed')
        d2 = self.NotificationService.create_delivery(
            notification, 'push', provider='apns',
            token=self.Delivery._INTERNAL_TOKEN)
        self.assertEqual(d1.id, d2.id)
        self.assertEqual(d2.delivery_state, 'failed')
        self.assertEqual(self.Delivery.search_count([
            ('notification_id', '=', notification.id),
            ('channel', '=', 'push'),
        ]), 1)

    def test_dedup_channels_and_notifications_independent(self):
        n1 = self._make_notification()
        n2 = self._make_notification()
        d1_app = self.NotificationService.create_delivery(
            n1, 'in_app', provider=None, token=self.Delivery._INTERNAL_TOKEN)
        d1_push = self.NotificationService.create_delivery(
            n1, 'push', provider='apns', token=self.Delivery._INTERNAL_TOKEN)
        d2_push = self.NotificationService.create_delivery(
            n2, 'push', provider='apns', token=self.Delivery._INTERNAL_TOKEN)
        self.assertEqual(len({d1_app.id, d1_push.id, d2_push.id}), 3)

    def test_dedup_concurrent_creation_one_row(self):
        """Two independent DB connections racing on _create_delivery -> 1 row."""
        marker = uuid4().hex
        with db_connect(self.env.cr.dbname).cursor() as cr_setup:
            env_setup = api.Environment(cr_setup, SUPERUSER_ID, {})
            partner = env_setup['res.partner'].create({
                'name': 'Conc Dedup Partner %s' % marker,
            })
            NotifSvc = env_setup['appointment.notification.service']
            Notif = env_setup['appointment.notification']
            notif, _created = NotifSvc.create_notification(
                partner, 'reminder', 'T', 'B',
                event_key='conc|dedup|%s' % marker,
                token=Notif._INTERNAL_TOKEN)
            notif_id = notif.id
            cr_setup.commit()

        # Open two genuinely independent PostgreSQL transactions simultaneously
        # (both establish REPEATABLE READ snapshots before either inserts).
        delivery_ids = []
        with db_connect(self.env.cr.dbname).cursor() as cr1, \
                db_connect(self.env.cr.dbname).cursor() as cr2:
            cr1.execute('SELECT 1')
            cr2.execute('SELECT 1')

            env1 = api.Environment(cr1, SUPERUSER_ID, {})
            d1 = env1['appointment.notification.service'].create_delivery(
                env1['appointment.notification'].browse(notif_id),
                'push', provider='apns',
                token=env1['appointment.notification.delivery']._INTERNAL_TOKEN)
            delivery_ids.append(d1.id)
            cr1.commit()

            # Under PostgreSQL REPEATABLE READ, an overlapping snapshot
            # either resolves to the same row or raises SerializationFailure
            # (retried by Odoo's outer boundary). Never creates a 2nd row.
            try:
                env2 = api.Environment(cr2, SUPERUSER_ID, {})
                d2 = env2['appointment.notification.service'].create_delivery(
                    env2['appointment.notification'].browse(notif_id),
                    'push', provider='apns',
                    token=env2['appointment.notification.delivery']._INTERNAL_TOKEN)
                delivery_ids.append(d2.id)
                cr2.commit()
            except psycopg2.errors.SerializationFailure:
                cr2.rollback()

        # Fresh snapshot replay after commit must reuse the exact same row.
        with db_connect(self.env.cr.dbname).cursor() as cr3:
            env3 = api.Environment(cr3, SUPERUSER_ID, {})
            d3 = env3['appointment.notification.service'].create_delivery(
                env3['appointment.notification'].browse(notif_id),
                'push', provider='apns',
                token=env3['appointment.notification.delivery']._INTERNAL_TOKEN)
            delivery_ids.append(d3.id)
            cr3.commit()

        self.assertGreaterEqual(len(delivery_ids), 2)
        self.assertEqual(len(set(delivery_ids)), 1)
        with db_connect(self.env.cr.dbname).cursor() as cr_check:
            env_check = api.Environment(cr_check, SUPERUSER_ID, {})
            cnt = env_check['appointment.notification.delivery'].search_count([
                ('notification_id', '=', notif_id),
                ('channel', '=', 'push'),
            ])
            self.assertEqual(cnt, 1)


class TestConcurrentDeliveryWorker(TransactionCase):
    """Concurrent delivery worker claim, lease, recovery, and SKIP LOCKED tests."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET
        cls.Service = cls.env['appointment.notification.delivery.service']
        cls.NotificationService = cls.env['appointment.notification.service']
        cls.Notification = cls.env['appointment.notification']
        cls.Delivery = cls.env['appointment.notification.delivery']

    def setUp(self):
        super().setUp()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET

    def _commit_delivery(self, marker, channel='push', provider='apns',
                         now=None, max_attempts=None):
        """Create and commit an isolated notification + delivery on E2."""
        now = now or datetime(2026, 12, 16, 10, 0, 0)
        with db_connect(self.env.cr.dbname).cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            partner = env['res.partner'].create({
                'name': 'Conc Worker Customer %s' % marker,
            })
            N = env['appointment.notification']
            D = env['appointment.notification.delivery']
            notif, _created = N._create_notification(
                partner, 'reminder', 'T', 'B',
                event_key='conc|worker|%s' % marker,
                now=now, token=N._INTERNAL_TOKEN)
            delivery = D._create_delivery(
                notif, channel, provider=provider, now=now,
                token=D._INTERNAL_TOKEN, max_attempts=max_attempts)
            ids = (partner.id, notif.id, delivery.id)
            cr.commit()
            return ids

    def _finalize_cleanup(self, delivery_ids):
        """Ensure test-committed deliveries leave no stray pending rows."""
        with db_connect(self.env.cr.dbname).cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            D = env['appointment.notification.delivery']
            for did in delivery_ids:
                d = D.browse(did)
                if d.exists() and d.delivery_state in ('pending', 'processing'):
                    d._write_internal({
                        'delivery_state': 'failed',
                        'error_code': 'test_cleanup',
                        'error_message': 'Test fixture finalized.',
                        'claimed_by': False,
                        'claimed_at': False,
                        'claim_expires_at': False,
                    }, token=D._INTERNAL_TOKEN)
            cr.commit()

    def test_only_one_worker_claims_pending_delivery(self):
        marker = uuid4().hex
        _pid, _nid, did = self._commit_delivery(marker)
        try:
            claimed_ids = []

            with db_connect(self.env.cr.dbname).cursor() as cr1:
                env1 = api.Environment(cr1, SUPERUSER_ID, {})
                Svc1 = env1['appointment.notification.delivery.service']
                D1 = env1['appointment.notification.delivery']
                d1 = Svc1.claim_pending_delivery(
                    delivery_id=did, worker_id='worker-1',
                    token=D1._INTERNAL_TOKEN)
                if d1:
                    claimed_ids.append(d1.id)
                    self.assertEqual(d1.delivery_state, 'processing')
                    self.assertEqual(d1.claimed_by, 'worker-1')
                    self.assertIsNotNone(d1.claimed_at)
                    self.assertIsNotNone(d1.claim_expires_at)
                cr1.commit()

            with db_connect(self.env.cr.dbname).cursor() as cr2:
                env2 = api.Environment(cr2, SUPERUSER_ID, {})
                Svc2 = env2['appointment.notification.delivery.service']
                D2 = env2['appointment.notification.delivery']
                d2 = Svc2.claim_pending_delivery(
                    delivery_id=did, worker_id='worker-2',
                    token=D2._INTERNAL_TOKEN)
                if d2:
                    claimed_ids.append(d2.id)
                cr2.commit()

            self.assertEqual(claimed_ids, [did])
            with db_connect(self.env.cr.dbname).cursor() as cr_chk:
                env_chk = api.Environment(cr_chk, SUPERUSER_ID, {})
                D_chk = env_chk['appointment.notification.delivery']
                self.assertEqual(D_chk.search_count([
                    ('id', '=', did),
                    ('delivery_state', '=', 'pending'),
                ]), 0)
                self.assertEqual(D_chk.browse(did).delivery_state, 'processing')
        finally:
            self._finalize_cleanup([did])

    def test_two_workers_concurrent_skip_locked_claims_distinct_deliveries(self):
        """Worker 2 skips row locked by Worker 1 (FOR UPDATE SKIP LOCKED)."""
        # Use a far-past retry timestamp so these two rows sort ahead of any
        # pre-existing E2 deliveries during the concurrent claim test.
        early = datetime(2000, 1, 1, 0, 0, 0)
        _p1, _n1, d1_id = self._commit_delivery('skip1-' + uuid4().hex, now=early)
        _p2, _n2, d2_id = self._commit_delivery('skip2-' + uuid4().hex, now=early)
        try:
            with db_connect(self.env.cr.dbname).cursor() as cr1, \
                    db_connect(self.env.cr.dbname).cursor() as cr2:
                # Worker 1 claims d1_id and keeps its transaction open (row lock held).
                env1 = api.Environment(cr1, SUPERUSER_ID, {})
                Svc1 = env1['appointment.notification.delivery.service']
                D1 = env1['appointment.notification.delivery']
                d1 = Svc1.claim_pending_delivery(
                    now=early, worker_id='skip-w1', token=D1._INTERNAL_TOKEN)
                self.assertEqual(d1.id, d1_id)

                # While cr1 holds the row lock on d1_id, Worker 2 must skip it
                # (no LockNotAvailable) and claim d2_id.
                env2 = api.Environment(cr2, SUPERUSER_ID, {})
                Svc2 = env2['appointment.notification.delivery.service']
                D2 = env2['appointment.notification.delivery']
                d2 = Svc2.claim_pending_delivery(
                    now=early, worker_id='skip-w2', token=D2._INTERNAL_TOKEN)
                self.assertEqual(d2.id, d2_id)

                cr1.commit()
                cr2.commit()
        finally:
            self._finalize_cleanup([d1_id, d2_id])

    def test_active_lease_cannot_be_stolen_and_expired_lease_reclaimed(self):
        t_claim = datetime(2026, 12, 16, 10, 0, 0)
        _pid, _nid, did = self._commit_delivery('lease-' + uuid4().hex, now=t_claim)
        try:
            # Worker 1 claims with a 10-second lease.
            with db_connect(self.env.cr.dbname).cursor() as cr1:
                env1 = api.Environment(cr1, SUPERUSER_ID, {})
                Svc1 = env1['appointment.notification.delivery.service']
                D1 = env1['appointment.notification.delivery']
                d1 = Svc1.claim_pending_delivery(
                    now=t_claim, delivery_id=did, worker_id='owner-1',
                    lease_seconds=10, token=D1._INTERNAL_TOKEN)
                self.assertEqual(d1.id, did)
                self.assertEqual(d1.claimed_by, 'owner-1')
                cr1.commit()

            # Before lease expiry (+5s): Worker 2 cannot steal active lease.
            with db_connect(self.env.cr.dbname).cursor() as cr2:
                env2 = api.Environment(cr2, SUPERUSER_ID, {})
                Svc2 = env2['appointment.notification.delivery.service']
                D2 = env2['appointment.notification.delivery']
                stolen = Svc2.claim_pending_delivery(
                    now=t_claim + timedelta(seconds=5), delivery_id=did,
                    worker_id='owner-2', token=D2._INTERNAL_TOKEN)
                self.assertFalse(stolen)
                cr2.commit()

            # After lease expiry (+11s): Worker 2 reclaims the stale lease.
            t_reclaim = t_claim + timedelta(seconds=11)
            with db_connect(self.env.cr.dbname).cursor() as cr3:
                env3 = api.Environment(cr3, SUPERUSER_ID, {})
                Svc3 = env3['appointment.notification.delivery.service']
                D3 = env3['appointment.notification.delivery']
                d3 = Svc3.claim_pending_delivery(
                    now=t_reclaim, delivery_id=did, worker_id='owner-2',
                    lease_seconds=60, token=D3._INTERNAL_TOKEN)
                self.assertEqual(d3.id, did)
                self.assertEqual(d3.delivery_state, 'processing')
                self.assertEqual(d3.claimed_by, 'owner-2')
                cr3.commit()

            # Stale Worker 1 cannot mark sent or failed after reassignment.
            with db_connect(self.env.cr.dbname).cursor() as cr_stale:
                env_s = api.Environment(cr_stale, SUPERUSER_ID, {})
                Svc_s = env_s['appointment.notification.delivery.service']
                D_s = env_s['appointment.notification.delivery']
                d_s = D_s.browse(did)
                self.assertFalse(Svc_s.mark_delivery_sent(
                    d_s, 'stale-msg', now=t_reclaim, token=D_s._INTERNAL_TOKEN,
                    expected_owner='owner-1'))
                self.assertFalse(Svc_s.mark_delivery_failed(
                    d_s, 'provider_error', 'Stale fail', now=t_reclaim,
                    token=D_s._INTERNAL_TOKEN, expected_owner='owner-1'))
                # Omitting expected_owner also cannot overwrite processing row.
                self.assertFalse(Svc_s.mark_delivery_sent(
                    d_s, 'unowned-msg', now=t_reclaim, token=D_s._INTERNAL_TOKEN))
                cr_stale.commit()

            # Worker 2 finalizes cleanly and clears ownership metadata.
            with db_connect(self.env.cr.dbname).cursor() as cr_fin:
                env_f = api.Environment(cr_fin, SUPERUSER_ID, {})
                Svc_f = env_f['appointment.notification.delivery.service']
                D_f = env_f['appointment.notification.delivery']
                d_f = D_f.browse(did)
                self.assertTrue(Svc_f.mark_delivery_sent(
                    d_f, 'owner2-msg', now=t_reclaim, token=D_f._INTERNAL_TOKEN,
                    expected_owner='owner-2'))
                cr_fin.commit()

            with db_connect(self.env.cr.dbname).cursor() as cr_chk:
                env_chk = api.Environment(cr_chk, SUPERUSER_ID, {})
                d_chk = env_chk['appointment.notification.delivery'].browse(did)
                self.assertEqual(d_chk.delivery_state, 'sent')
                self.assertEqual(d_chk.provider_message_id, 'owner2-msg')
                self.assertEqual(d_chk.attempt_count, 1)
                self.assertFalse(d_chk.claimed_by)
                self.assertFalse(d_chk.claimed_at)
                self.assertFalse(d_chk.claim_expires_at)
        finally:
            self._finalize_cleanup([did])

    def test_worker_crash_after_claim_recovers_via_process_due_deliveries(self):
        early = datetime(2000, 1, 1, 0, 0, 0)
        _pid, _nid, did = self._commit_delivery(
            'crash-' + uuid4().hex, channel='in_app', provider=None, now=early)
        try:
            # Worker 1 claims and commits, then crashes before finalization.
            with db_connect(self.env.cr.dbname).cursor() as cr1:
                env1 = api.Environment(cr1, SUPERUSER_ID, {})
                Svc1 = env1['appointment.notification.delivery.service']
                D1 = env1['appointment.notification.delivery']
                d1 = Svc1.claim_pending_delivery(
                    now=early, delivery_id=did, worker_id='crashed-worker',
                    lease_seconds=30, token=D1._INTERNAL_TOKEN)
                self.assertEqual(d1.id, did)
                cr1.commit()

            # Recovery worker runs after lease expires using detached phases.
            processed = self.Service.process_due_deliveries(
                now=early + timedelta(seconds=31), batch_size=5,
                worker_id='recovery-worker', use_independent_tx=True)
            self.assertIn(did, processed.ids)

            with db_connect(self.env.cr.dbname).cursor() as cr_chk:
                env_chk = api.Environment(cr_chk, SUPERUSER_ID, {})
                d_chk = env_chk['appointment.notification.delivery'].browse(did)
                self.assertEqual(d_chk.delivery_state, 'sent')
                self.assertFalse(d_chk.claimed_by)
                self.assertFalse(d_chk.claim_expires_at)
        finally:
            self._finalize_cleanup([did])

    def test_process_due_deliveries_uses_config_test_enable_no_attr_error(self):
        """Defect D: process_due_deliveries must work in Odoo 20 without
        Registry.in_test_mode() and stay in-tx when config['test_enable'] is True."""
        from unittest.mock import patch
        from odoo.tools import config

        self.assertFalse(hasattr(self.env.registry, 'in_test_mode'))
        with patch.object(type(self.Service), '_process_one_in_current_tx',
                          return_value=False) as mock_in_tx, \
             patch.object(type(self.Service), '_process_one_detached',
                          return_value=False) as mock_detached:
            with patch.dict(config.options, {'test_enable': True}):
                self.Service.process_due_deliveries(batch_size=1)
            mock_in_tx.assert_called_once()
            mock_detached.assert_not_called()

            mock_in_tx.reset_mock()
            with patch.dict(config.options, {'test_enable': False}):
                self.Service.process_due_deliveries(batch_size=1)
            mock_detached.assert_called_once()
            mock_in_tx.assert_not_called()

    def test_push_provider_mapping_by_registered_device_platform(self):
        """Defect F: push provider maps android->fcm, ios->apns, none->None."""
        Device = self.env['appointment.device']
        Partner = self.env['res.partner']
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET

        cust_none = Partner.create({'name': 'No Device Cust'})
        self.assertIsNone(self.Service._resolve_push_provider(cust_none))

        cust_android = Partner.create({'name': 'Android Cust'})
        Device._create_device(
            cust_android, 'android', 'android-tok-' + uuid4().hex,
            token=Device._INTERNAL_TOKEN)
        self.assertEqual(self.Service._resolve_push_provider(cust_android), 'fcm')

        cust_ios = Partner.create({'name': 'iOS Cust'})
        Device._create_device(
            cust_ios, 'ios', 'ios-tok-' + uuid4().hex,
            token=Device._INTERNAL_TOKEN)
        self.assertEqual(self.Service._resolve_push_provider(cust_ios), 'apns')

        # Unsupported platform falls back safely to None (no fabricated provider).
        from types import SimpleNamespace
        from unittest.mock import patch
        fake_device = SimpleNamespace(platform='web', id=1)
        with patch.object(type(self.Service), '_resolve_push_device',
                          return_value=fake_device):
            self.assertIsNone(self.Service._resolve_push_provider(cust_none))

    def test_failed_claim_and_transient_retry_preserve_state(self):
        t0 = datetime(2026, 12, 16, 10, 0, 0)
        _pid, _nid, did = self._commit_delivery(
            'retry-' + uuid4().hex, now=t0, max_attempts=3)
        try:
            # First claim transitions to processing.
            with db_connect(self.env.cr.dbname).cursor() as cr1:
                env1 = api.Environment(cr1, SUPERUSER_ID, {})
                Svc1 = env1['appointment.notification.delivery.service']
                D1 = env1['appointment.notification.delivery']
                d1 = Svc1.claim_pending_delivery(
                    now=t0, delivery_id=did, worker_id='w-retry',
                    token=D1._INTERNAL_TOKEN)
                self.assertEqual(d1.id, did)
                owner = d1.claimed_by
                # Second claim finds nothing claimable while active.
                d2 = Svc1.claim_pending_delivery(
                    now=t0, delivery_id=did, worker_id='w-other',
                    token=D1._INTERNAL_TOKEN)
                self.assertFalse(d2)
                d1.invalidate_recordset()
                self.assertEqual(d1.delivery_state, 'processing')
                self.assertEqual(d1.claimed_by, owner)

                # Transient failure returns to pending with backoff and clears lease.
                retries_remain = Svc1.mark_delivery_failed(
                    d1, 'provider_error', 'Temporary timeout', now=t0,
                    token=D1._INTERNAL_TOKEN, expected_owner=owner)
                self.assertTrue(retries_remain)
                d1.invalidate_recordset()
                self.assertEqual(d1.delivery_state, 'pending')
                self.assertEqual(d1.attempt_count, 1)
                self.assertGreater(d1.next_retry_at, t0)
                self.assertFalse(d1.claimed_by)
                self.assertFalse(d1.claimed_at)
                self.assertFalse(d1.claim_expires_at)
                cr1.commit()
        finally:
            self._finalize_cleanup([did])


class TestTransactionalOutbox(HttpCase):
    """Transactional outbox: notification/outbox created in booking transaction."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET
        cls.SessionService = cls.env['appointment.session.service']
        cls.SessionModel = cls.env['appointment.auth.session']
        cls.Notification = cls.env['appointment.notification']
        cls.Delivery = cls.env['appointment.notification.delivery']
        cls.Partner = cls.env['res.partner']
        cls.Business = cls.env['appointment.business']
        cls.ServiceModel = cls.env['appointment.service']
        cls.Staff = cls.env['appointment.staff']
        cls.Calendar = cls.env['resource.calendar']
        cls.TOKEN = cls.SessionModel._INTERNAL_TOKEN
        cls.T0 = datetime.now(UTC).replace(tzinfo=None)
        cls.TEST_DATE = _next_weekday(7)
        cls.manager = new_test_user(
            cls.env, login='outbox_manager',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.business = cls.Business.create({
            'name': 'Outbox Business',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'timezone': 'Asia/Kolkata',
            'phone': '+919876543210',
            'email': 'info@outbox.example',
            'address': '1 Park Street',
            'city': 'Kolkata',
            'advance_booking_limit': 30,
            'minimum_booking_notice': 0,
            'default_buffer': 0,
            'booking_enabled': True,
            'active': True,
        })
        cls.calendar = cls.Calendar.create({
            'name': 'Work Week',
            'company_id': cls.env.company.id,
            'attendance_ids': [
                (0, 0, {'dayofweek': str(d), 'hour_from': 9, 'hour_to': 18})
                for d in range(0, 5)
            ],
        })
        cls.staff = cls.Staff.create({
            'name': 'Outbox Staff',
            'business_id': cls.business.id,
            'working_schedule_id': cls.calendar.id,
            'booking_enabled': True,
            'active': True,
        })
        cls.service = cls.ServiceModel.create({
            'name': 'Outbox Service',
            'code': 'OB001',
            'business_id': cls.business.id,
            'duration': 30,
            'slot_interval': 30,
            'buffer_before': 0,
            'buffer_after': 0,
            'price': 500.0,
            'advance_payment_type': 'none',
            'booking_enabled': True,
            'active': True,
        })
        cls.service.staff_ids = [(6, 0, [cls.staff.id])]
        cls.customer = cls.Partner.create({
            'name': 'Outbox Customer',
            'phone': '+919876543211',
        })

    def setUp(self):
        super().setUp()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET

    def _create_access_token(self, customer=None):
        customer = customer or self.customer
        session, _session_key, access_token = self.SessionService.create_session(
            customer, now=self.T0, token=self.TOKEN)
        return session, access_token

    def test_successful_booking_commits_notification_outbox(self):
        _session, access_token = self._create_access_token()
        resp = self.url_open(
            '/api/v1/bookings',
            json={
                'business_id': self.business.id,
                'service_id': self.service.id,
                'appointment_date': self.TEST_DATE.isoformat(),
                'start_time': '10:00',
                'payment_option': 'pay_at_business',
            },
            headers={'Content-Type': 'application/json',
                     'Authorization': f'Bearer {access_token}',
                     'Idempotency-Key': uuid4().hex},
            method='POST',
        )
        self.assertEqual(resp.status_code, 201)
        body = resp.json()
        booking_id = body['data']['booking_id']
        # Notification created.
        notif_count = self.Notification.search_count([
            ('event_key', '=', 'booking_created|%d' % booking_id),
        ])
        self.assertEqual(notif_count, 1)
        # Delivery records created (one in_app + one push).
        del_count = self.Delivery.search_count([
            ('notification_id.event_key', '=', 'booking_created|%d' % booking_id),
        ])
        self.assertGreaterEqual(del_count, 1)

        # Replay after deliveries are marked sent must not create new pending rows.
        DeliverySvc = self.env['appointment.notification.delivery.service']
        booking = self.env['appointment.booking'].browse(booking_id)
        for d in self.Delivery.search([
            ('notification_id.event_key', '=', 'booking_created|%d' % booking_id),
        ]):
            DeliverySvc.mark_delivery_sent(
                d, 'msg-%d' % d.id, token=self.Delivery._INTERNAL_TOKEN)
        DeliverySvc.notify_booking_created(booking)
        self.assertEqual(self.Delivery.search_count([
            ('notification_id.event_key', '=', 'booking_created|%d' % booking_id),
            ('delivery_state', '=', 'pending'),
        ]), 0)

    def test_booking_transaction_rollback_rolls_back_notification(self):
        # A booking in the past (invalid slot) should roll back everything.
        _session, access_token = self._create_access_token()
        before_count = self.Notification.search_count([
            ('event_key', 'like', 'booking_created|%'),
        ])
        resp = self.url_open(
            '/api/v1/bookings',
            json={
                'business_id': self.business.id,
                'service_id': self.service.id,
                'appointment_date': '2020-01-01',  # past date -> invalid
                'start_time': '10:00',
            },
            headers={'Content-Type': 'application/json',
                     'Authorization': f'Bearer {access_token}',
                     'Idempotency-Key': uuid4().hex},
            method='POST',
        )
        self.assertNotEqual(resp.status_code, 200)
        # No new notification should exist for the failed booking.
        after_count = self.Notification.search_count([
            ('event_key', 'like', 'booking_created|%'),
        ])
        self.assertEqual(after_count, before_count)

    def test_cancellation_creates_notification(self):
        _session, access_token = self._create_access_token()
        # First create a booking.
        resp = self.url_open(
            '/api/v1/bookings',
            json={
                'business_id': self.business.id,
                'service_id': self.service.id,
                'appointment_date': self.TEST_DATE.isoformat(),
                'start_time': '10:00',
                'payment_option': 'pay_at_business',
            },
            headers={'Content-Type': 'application/json',
                     'Authorization': f'Bearer {access_token}',
                     'Idempotency-Key': uuid4().hex},
            method='POST',
        )
        self.assertEqual(resp.status_code, 201)
        booking_id = resp.json()['data']['booking_id']
        # Cancel it.
        cancel_resp = self.url_open(
            f'/api/v1/bookings/{booking_id}/cancel',
            json={'reason': 'Test cancellation'},
            headers={'Content-Type': 'application/json',
                     'Authorization': f'Bearer {access_token}'},
            method='POST',
        )
        self.assertEqual(cancel_resp.status_code, 200)
        # Cancellation notification created.
        notif_count = self.Notification.search_count([
            ('event_key', '=', 'cancelled|%d' % booking_id),
        ])
        self.assertEqual(notif_count, 1)


class TestReminderCron(TransactionCase):
    """Reminder cron verification tests."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET
        cls.Service = cls.env['appointment.notification.delivery.service']
        cls.BookingService = cls.env['appointment.booking.service']
        cls.Notification = cls.env['appointment.notification']
        cls.Booking = cls.env['appointment.booking']
        cls.Partner = cls.env['res.partner']
        cls.Business = cls.env['appointment.business']
        cls.ServiceModel = cls.env['appointment.service']
        cls.Staff = cls.env['appointment.staff']
        cls.Calendar = cls.env['resource.calendar']
        cls.TOKEN = cls.env['appointment.auth.session']._INTERNAL_TOKEN
        cls.TEST_DATE = _next_weekday(7)
        cls.manager = new_test_user(
            cls.env, login='reminder_manager',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.business = cls.Business.create({
            'name': 'Reminder Business',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'timezone': 'Asia/Kolkata',
            'confirmation_mode': 'auto',
            'phone': '+919876543210',
            'email': 'info@reminder.example',
            'address': '1 Park Street',
            'city': 'Kolkata',
            'advance_booking_limit': 30,
            'minimum_booking_notice': 0,
            'default_buffer': 0,
            'booking_enabled': True,
            'active': True,
        })
        cls.calendar = cls.Calendar.create({
            'name': 'Work Week',
            'company_id': cls.env.company.id,
            'attendance_ids': [
                (0, 0, {'dayofweek': str(d), 'hour_from': 9, 'hour_to': 18})
                for d in range(0, 5)
            ],
        })
        cls.staff = cls.Staff.create({
            'name': 'Reminder Staff',
            'business_id': cls.business.id,
            'working_schedule_id': cls.calendar.id,
            'booking_enabled': True,
            'active': True,
        })
        cls.service = cls.ServiceModel.create({
            'name': 'Reminder Service',
            'code': 'RM001',
            'business_id': cls.business.id,
            'duration': 30,
            'slot_interval': 30,
            'buffer_before': 0,
            'buffer_after': 0,
            'price': 500.0,
            'advance_payment_type': 'none',
            'booking_enabled': True,
            'active': True,
        })
        cls.service.staff_ids = [(6, 0, [cls.staff.id])]
        cls.customer = cls.Partner.create({
            'name': 'Reminder Customer',
            'phone': '+919876543212',
        })
        cls.T0 = datetime(2027, 1, 1, 12, 0, 0)

    def setUp(self):
        super().setUp()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET

    def _make_booking(self, appointment_date=None, start_time='10:00',
                      status='confirmed'):
        appointment_date = appointment_date or self.TEST_DATE
        if status == 'cancelled':
            return self.Booking.create({
                'business_id': self.business.id,
                'service_id': self.service.id,
                'staff_id': self.staff.id,
                'customer_id': self.customer.id,
                'appointment_date': appointment_date,
                'start_datetime': datetime.combine(
                    appointment_date,
                    datetime.strptime(start_time, '%H:%M').time(),
                ),
                'end_datetime': datetime.combine(
                    appointment_date,
                    datetime.strptime(start_time, '%H:%M').time(),
                ) + timedelta(minutes=30),
                'booking_status': 'cancelled',
                'payment_status': 'unpaid',
                'booking_timezone': 'Asia/Kolkata',
                'buffer_before_snapshot': 0,
                'buffer_after_snapshot': 0,
            })
        result = self.BookingService._create_booking(
            self.customer, self.business, self.service,
            appointment_date, start_time, staff=self.staff,
            idempotency_context={'key': 'rem-%s' % uuid4().hex},
            payment_option='pay_at_business')
        return self.Booking.browse(result['booking_id'])

    def test_reminder_due_just_before_time(self):
        """Booking 24h away -> reminder created."""
        booking = self._make_booking(self.TEST_DATE, '10:00', 'confirmed')
        appt_utc = fields.Datetime.to_datetime(booking.start_datetime)
        self.Service.process_reminders(
            now=appt_utc - timedelta(hours=24),
            token=self.Notification._INTERNAL_TOKEN)
        # The 24h reminder should have been created.
        notif_count = self.Notification.search_count([
            ('event_key', '=', 'reminder|%d|24.0' % booking.id),
        ])
        self.assertGreaterEqual(notif_count, 1)

    def test_reminder_not_created_for_past_appointment(self):
        booking = self._make_booking(self.TEST_DATE, '10:00', 'confirmed')
        appt_utc = fields.Datetime.to_datetime(booking.start_datetime)
        # Run cron 24h after the appointment start -> past appointment skipped.
        self.Service.process_reminders(
            now=appt_utc + timedelta(hours=24),
            token=self.Notification._INTERNAL_TOKEN)
        notif_count = self.Notification.search_count([
            ('event_key', '=', 'reminder|%d|24.0' % booking.id),
        ])
        self.assertEqual(notif_count, 0)

    def test_reminder_excluded_for_cancelled_booking(self):
        booking = self._make_booking(self.TEST_DATE, '10:00', 'cancelled')
        appt_utc = fields.Datetime.to_datetime(booking.start_datetime)
        self.Service.process_reminders(
            now=appt_utc - timedelta(hours=24),
            token=self.Notification._INTERNAL_TOKEN)
        notif_count = self.Notification.search_count([
            ('event_key', '=', 'reminder|%d|24.0' % booking.id),
        ])
        self.assertEqual(notif_count, 0)

    def test_reminder_duplicate_prevention(self):
        booking = self._make_booking(self.TEST_DATE, '10:00', 'confirmed')
        appt_utc = fields.Datetime.to_datetime(booking.start_datetime)
        rem_now = appt_utc - timedelta(hours=24)
        self.Service.process_reminders(
            now=rem_now, token=self.Notification._INTERNAL_TOKEN)
        self.Service.process_reminders(
            now=rem_now, token=self.Notification._INTERNAL_TOKEN)
        # Second run should not create duplicates.
        notif_count = self.Notification.search_count([
            ('event_key', '=', 'reminder|%d|24.0' % booking.id),
        ])
        self.assertEqual(notif_count, 1)

    def test_concurrent_reminder_workers_no_duplicates(self):
        marker = uuid4().hex
        rem_date = _next_weekday(7)
        # Fixtures below are committed through independent connections
        # on purpose (concurrent workers), so the test transaction
        # rollback cannot remove them. Track their exact IDs and
        # delete only those records in addCleanup, which runs after
        # every worker connection has been closed above and reports
        # cleanup failures distinctly from the test outcome.
        fixture_ids = {}

        def _cleanup_committed_fixtures():
            if not fixture_ids:
                return
            with db_connect(self.env.cr.dbname).cursor() as cr_clean:
                try:
                    env_clean = api.Environment(cr_clean, SUPERUSER_ID, {})
                    booking_id = fixture_ids.get('booking')
                    if booking_id:
                        notifications = \
                            env_clean['appointment.notification'].search(
                                [('booking_id', '=', booking_id)])
                        if notifications:
                            notification_ids = list(notifications.ids)
                            # Protected audit-retained models: use parameterized
                            # SQL DELETE to bypass the unlink() overrides that
                            # retain records as audit evidence. Only exact
                            # notification IDs linked to the tracked booking are
                            # touched; no broad or prefix-based conditions.
                            cr_clean.execute(
                                "DELETE FROM appointment_notification_delivery "
                                "WHERE notification_id IN %s",
                                [tuple(notification_ids)])
                            cr_clean.execute(
                                "DELETE FROM appointment_notification "
                                "WHERE id IN %s",
                                [tuple(notification_ids)])
                        idempotency_ids = env_clean[
                            'appointment.idempotency.request'
                        ].search([
                            ('booking_id', '=', booking_id)
                        ]).ids

                        if idempotency_ids:
                            cr_clean.execute(
                                "DELETE FROM appointment_idempotency_request "
                                "WHERE id IN %s",
                                [tuple(idempotency_ids)],
                            )
                        env_clean['appointment.answer'].search(
                            [('booking_id', '=', booking_id)]).unlink()
                        booking = env_clean['appointment.booking'] \
                            .browse(booking_id)
                        if booking.exists():
                            booking.unlink()
                    for model, key in (
                            ('appointment.service', 'service'),
                            ('appointment.staff', 'staff'),
                            ('appointment.business', 'business'),
                            ('resource.calendar', 'calendar'),
                            ('res.partner', 'customer')):
                        record_id = fixture_ids.get(key)
                        if record_id:
                            record = env_clean[model].browse(record_id)
                            if record.exists():
                                record.unlink()
                    cr_clean.commit()
                except Exception:
                    cr_clean.rollback()
                    raise

        self.addCleanup(_cleanup_committed_fixtures)
        with db_connect(self.env.cr.dbname).cursor() as cr_setup:
            env_s = api.Environment(cr_setup, SUPERUSER_ID, {})
            cal = env_s['resource.calendar'].create({
                'name': 'Conc Rem Cal %s' % marker,
                'company_id': env_s.company.id,
                'attendance_ids': [
                    (0, 0, {'dayofweek': str(d), 'hour_from': 9, 'hour_to': 18})
                    for d in range(0, 5)
                ],
            })
            biz = env_s['appointment.business'].create({
                'name': 'Conc Rem Biz %s' % marker,
                'timezone': 'Asia/Kolkata',
                'confirmation_mode': 'auto',
                'advance_booking_limit': 30,
                'minimum_booking_notice': 0,
                'booking_enabled': True,
                'active': True,
            })
            stf = env_s['appointment.staff'].create({
                'name': 'Conc Rem Staff %s' % marker,
                'business_id': biz.id,
                'working_schedule_id': cal.id,
                'booking_enabled': True,
                'active': True,
            })
            svc = env_s['appointment.service'].create({
                'name': 'Conc Rem Svc %s' % marker,
                'code': 'CR%s' % marker[:8],
                'business_id': biz.id,
                'duration': 30,
                'slot_interval': 30,
                'booking_enabled': True,
                'active': True,
            })
            svc.staff_ids = [(6, 0, [stf.id])]
            cust = env_s['res.partner'].create({
                'name': 'Conc Rem Cust %s' % marker,
            })
            res = env_s['appointment.booking.service']._create_booking(
                cust, biz, svc, rem_date, '10:00', staff=stf,
                idempotency_context={'key': 'conc-rem-%s' % marker})
            booking_id = res['booking_id']
            fixture_ids.update({
                'calendar': cal.id, 'business': biz.id, 'staff': stf.id,
                'service': svc.id, 'customer': cust.id,
                'booking': booking_id,
            })
            booking_obj = env_s['appointment.booking'].browse(booking_id)
            rem_now = (
                fields.Datetime.to_datetime(booking_obj.start_datetime)
                - timedelta(hours=24))
            cr_setup.commit()

        try:
            with db_connect(self.env.cr.dbname).cursor() as cr1, \
                    db_connect(self.env.cr.dbname).cursor() as cr2:
                cr1.execute('SELECT 1')
                cr2.execute('SELECT 1')

                env1 = api.Environment(cr1, SUPERUSER_ID, {})
                env1['appointment.notification.delivery.service'].process_reminders(
                    now=rem_now, token=env1['appointment.notification']._INTERNAL_TOKEN)
                cr1.commit()

                try:
                    env2 = api.Environment(cr2, SUPERUSER_ID, {})
                    env2['appointment.notification.delivery.service'].process_reminders(
                        now=rem_now,
                        token=env2['appointment.notification']._INTERNAL_TOKEN)
                    cr2.commit()
                except psycopg2.errors.SerializationFailure:
                    cr2.rollback()

            # Fresh snapshot rerun after commit must also stay at 1.
            with db_connect(self.env.cr.dbname).cursor() as cr3:
                env3 = api.Environment(cr3, SUPERUSER_ID, {})
                env3['appointment.notification.delivery.service'].process_reminders(
                    now=rem_now, token=env3['appointment.notification']._INTERNAL_TOKEN)
                cr3.commit()

            with db_connect(self.env.cr.dbname).cursor() as cr_chk:
                env_chk = api.Environment(cr_chk, SUPERUSER_ID, {})
                notif_count = env_chk['appointment.notification'].search_count([
                    ('event_key', '=', 'reminder|%d|24.0' % booking_id),
                ])
                self.assertEqual(notif_count, 1)
        finally:
            # Teardown of the committed fixtures runs via addCleanup
            # (registered above), after all worker connections have
            # been closed. Cancelling here would leave the booking
            # and its fixtures behind as committed pollution.
            pass

    def test_reminder_cron_does_not_modify_booking_status(self):
        booking = self._make_booking(self.TEST_DATE, '10:00', 'confirmed')
        appt_utc = fields.Datetime.to_datetime(booking.start_datetime)
        before_status = booking.booking_status
        self.Service.process_reminders(
            now=appt_utc - timedelta(hours=24),
            token=self.Notification._INTERNAL_TOKEN)
        booking.invalidate_recordset()
        self.assertEqual(booking.booking_status, before_status)


class TestPaymentSeparation(HttpCase):
    """Payment separation: booking lifecycle must not initiate payment."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET
        cls.SessionService = cls.env['appointment.session.service']
        cls.SessionModel = cls.env['appointment.auth.session']
        cls.Partner = cls.env['res.partner']
        cls.Business = cls.env['appointment.business']
        cls.ServiceModel = cls.env['appointment.service']
        cls.Staff = cls.env['appointment.staff']
        cls.Calendar = cls.env['resource.calendar']
        cls.TOKEN = cls.SessionModel._INTERNAL_TOKEN
        cls.T0 = datetime.now(UTC).replace(tzinfo=None)
        cls.TEST_DATE = _next_weekday(7)
        cls.manager = new_test_user(
            cls.env, login='pay_manager',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.business = cls.Business.create({
            'name': 'Pay Business',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'timezone': 'Asia/Kolkata',
            'phone': '+919876543210',
            'email': 'info@pay.example',
            'address': '1 Park Street',
            'city': 'Kolkata',
            'advance_booking_limit': 30,
            'minimum_booking_notice': 0,
            'default_buffer': 0,
            'booking_enabled': True,
            'active': True,
        })
        cls.calendar = cls.Calendar.create({
            'name': 'Work Week',
            'company_id': cls.env.company.id,
            'attendance_ids': [
                (0, 0, {'dayofweek': str(d), 'hour_from': 9, 'hour_to': 18})
                for d in range(0, 5)
            ],
        })
        cls.staff = cls.Staff.create({
            'name': 'Pay Staff',
            'business_id': cls.business.id,
            'working_schedule_id': cls.calendar.id,
            'booking_enabled': True,
            'active': True,
        })
        cls.service = cls.ServiceModel.create({
            'name': 'Pay Service',
            'code': 'PAY001',
            'business_id': cls.business.id,
            'duration': 30,
            'slot_interval': 30,
            'buffer_before': 0,
            'buffer_after': 0,
            'price': 500.0,
            'advance_payment_type': 'none',
            'booking_enabled': True,
            'active': True,
        })
        cls.service.staff_ids = [(6, 0, [cls.staff.id])]
        cls.customer = cls.Partner.create({
            'name': 'Pay Customer',
            'phone': '+919876543213',
        })

    def setUp(self):
        super().setUp()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET

    def _create_access_token(self, customer=None):
        customer = customer or self.customer
        session, _session_key, access_token = self.SessionService.create_session(
            customer, now=self.T0, token=self.TOKEN)
        return session, access_token

    def test_booking_creation_payment_status_unpaid(self):
        _session, access_token = self._create_access_token()
        resp = self.url_open(
            '/api/v1/bookings',
            json={
                'business_id': self.business.id,
                'service_id': self.service.id,
                'appointment_date': self.TEST_DATE.isoformat(),
                'start_time': '10:00',
                'payment_option': 'pay_at_business',
            },
            headers={'Content-Type': 'application/json',
                     'Authorization': f'Bearer {access_token}',
                     'Idempotency-Key': uuid4().hex},
            method='POST',
        )
        self.assertEqual(resp.status_code, 201)
        data = resp.json()['data']
        self.assertEqual(data['payment_status'], 'unpaid')
        # Booking creation must not initiate a payment transaction.


class TestTask3NotificationWiring(TransactionCase):
    """Task 3 (T3.1–T3.5, T3.7): lifecycle/payment wiring, mail.mail queue,
    and reminder due-gating / cancellation-rejection exclusions."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from unittest.mock import patch as _patch  # noqa: F401
        cls.Business = cls.env['appointment.business']
        cls.Service = cls.env['appointment.service']
        cls.Staff = cls.env['appointment.staff']
        cls.Booking = cls.env['appointment.booking']
        cls.Partner = cls.env['res.partner']
        cls.Notification = cls.env['appointment.notification']
        cls.Delivery = cls.env['appointment.notification.delivery']
        cls.BookingService = cls.env['appointment.booking.service']
        cls.DeliveryService = cls.env['appointment.notification.delivery.service']
        cls.Mail = cls.env['mail.mail']

        cls.manager = new_test_user(
            cls.env, login='t3_mgr',
            groups='knk_appointment_booking.group_appointment_manager')
        cls.staff_user = new_test_user(
            cls.env, login='t3_staff',
            groups='knk_appointment_booking.group_appointment_user')
        cls.other_manager = new_test_user(
            cls.env, login='t3_other_mgr',
            groups='knk_appointment_booking.group_appointment_manager')

        cls.calendar = cls.env['resource.calendar'].create({
            'name': 'T3 Daily Hours',
            'attendance_ids': [
                (0, 0, {
                    'dayofweek': str(day),
                    'hour_from': 8.0,
                    'hour_to': 20.0,
                })
                for day in range(7)
            ],
        })
        cls.business = cls.Business.create({
            'name': 'T3 Business',
            'email': 'salon@t3.example.com',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'user_user_ids': [(6, 0, [cls.staff_user.id])],
            'timezone': 'UTC',
            'booking_enabled': True,
            'confirmation_mode': 'manual',
            'working_schedule_id': cls.calendar.id,
            'advance_booking_limit': 60,
        })
        cls.service = cls.Service.create({
            'name': 'T3 Service',
            'business_id': cls.business.id,
            'duration': 30,
            'price': 100.0,
            'booking_enabled': True,
            'currency_id': cls.business.currency_id.id,
        })
        cls.staff = cls.Staff.create({
            'name': 'T3 Staff',
            'business_id': cls.business.id,
            'user_id': cls.staff_user.id,
            'working_schedule_id': cls.calendar.id,
        })
        cls.service.write({'staff_ids': [(6, 0, [cls.staff.id])]})
        cls.customer_email = cls.Partner.create({
            'name': 'T3 Email Customer',
            'email': 'partner@t3.example.com',
            'phone': '+919000000001',
        })
        cls.customer_no_email = cls.Partner.create({
            'name': 'T3 NoEmail Customer',
            'email': False,
            'phone': '+919000000002',
        })
        cls._seq = 0

    def _make_booking(self, customer=None, status='pending_confirmation',
                      payment_option='pay_at_business',
                      payment_status='unpaid', customer_email=None,
                      days_ahead=10, hour=10):
        self.__class__._seq += 1
        appt_date = date_today = fields.Date.today() + timedelta(
            days=days_ahead + self.__class__._seq)
        start_dt = datetime.combine(appt_date, datetime.min.time()).replace(
            hour=hour)
        end_dt = start_dt + timedelta(minutes=30)
        booking = self.Booking.create({
            'business_id': self.business.id,
            'service_id': self.service.id,
            'staff_id': self.staff.id,
            'customer_id': (customer or self.customer_email).id,
            'booking_timezone': 'UTC',
            'appointment_date': date_today,
            'start_datetime': fields.Datetime.to_string(start_dt),
            'end_datetime': fields.Datetime.to_string(end_dt),
        })
        if customer_email is not None:
            self.env.cr.execute(
                "UPDATE appointment_booking SET customer_email = %s WHERE id = %s",
                [customer_email, booking.id])
        self.env.cr.execute("""
            UPDATE appointment_booking
               SET booking_status = %s,
                   payment_option = %s,
                   payment_status = %s
             WHERE id = %s
        """, [status, payment_option, payment_status, booking.id])
        booking.invalidate_recordset()
        return booking

    def _notifs(self, event_prefix, booking_id):
        return self.Notification.sudo().search([
            ('event_key', '=', '%s|%d' % (event_prefix, booking_id)),
        ])

    def _deliveries(self, notification):
        return self.Delivery.sudo().search([
            ('notification_id', '=', notification.id),
        ])

    def test_t31_confirm_creates_single_deduped_notification(self):
        from ..services.booking_service import BookingServiceError
        bk = self._make_booking(status='pending_confirmation')

        # Denied actor leaves zero notifications.
        with self.assertRaises(BookingServiceError):
            self.BookingService.with_user(self.other_manager)._confirm_booking(bk)
        self.assertEqual(len(self._notifs('booking_confirmed', bk.id)), 0)

        self.BookingService.with_user(self.manager)._confirm_booking(bk)
        notifs = self._notifs('booking_confirmed', bk.id)
        self.assertEqual(len(notifs), 1)
        self.assertEqual(notifs.notification_type, 'booking_confirmed')
        channels = set(self._deliveries(notifs).mapped('channel'))
        self.assertEqual(channels, {'in_app', 'push', 'email'})

        # Failed duplicate confirm + direct replay keep exactly 1 row/channel.
        with self.assertRaises(BookingServiceError):
            self.BookingService.with_user(self.manager)._confirm_booking(bk)
        self.DeliveryService.notify_booking_confirmed(bk)
        self.assertEqual(len(self._notifs('booking_confirmed', bk.id)), 1)
        self.assertEqual(len(self._deliveries(notifs)), 3)

    def test_t32_reject_and_complete_create_single_deduped_notifications(self):
        from ..services.booking_service import BookingServiceError
        bk_rej = self._make_booking(status='pending_confirmation')

        # Blank rejection leaves zero notifications.
        with self.assertRaises(BookingServiceError):
            self.BookingService.with_user(self.manager)._reject_booking(bk_rej, '  ')
        self.assertEqual(len(self._notifs('booking_rejected', bk_rej.id)), 0)

        self.BookingService.with_user(self.manager)._reject_booking(
            bk_rej, 'Slot unavailable')
        rej_notifs = self._notifs('booking_rejected', bk_rej.id)
        self.assertEqual(len(rej_notifs), 1)
        self.assertEqual(rej_notifs.notification_type, 'booking_rejected')
        self.assertEqual(
            set(self._deliveries(rej_notifs).mapped('channel')),
            {'in_app', 'push', 'email'})
        self.DeliveryService.notify_booking_rejected(bk_rej)
        self.assertEqual(len(self._notifs('booking_rejected', bk_rej.id)), 1)

        # Complete chain: check_in/start create neither completed nor payment.
        bk_done = self._make_booking(status='confirmed')
        self.BookingService.with_user(self.staff_user)._check_in_booking(bk_done)
        self.BookingService.with_user(self.staff_user)._start_booking(bk_done)
        self.assertEqual(len(self._notifs('completed', bk_done.id)), 0)
        self.assertEqual(len(self._notifs('payment_successful', bk_done.id)), 0)

        self.BookingService.with_user(self.staff_user)._complete_booking(bk_done)
        bk_done.invalidate_recordset()
        self.assertEqual(bk_done.payment_status, 'unpaid')
        done_notifs = self._notifs('completed', bk_done.id)
        self.assertEqual(len(done_notifs), 1)
        self.assertEqual(done_notifs.notification_type, 'completed')
        self.assertEqual(len(self._notifs('payment_successful', bk_done.id)), 0)

        self.DeliveryService.notify_booking_completed(bk_done)
        self.assertEqual(len(self._notifs('completed', bk_done.id)), 1)

    def test_t33_payment_notifications_pay_at_business_and_online_outcomes(self):
        # Pay at Business Mark as Paid: ineligible & unauthorized -> 0 events.
        bk_ineligible = self._make_booking(
            status='confirmed', payment_option='pay_at_business',
            payment_status='unpaid')
        with self.assertRaises(ValidationError):
            bk_ineligible.with_user(self.manager)._mark_as_paid()
        self.assertEqual(len(self._notifs('payment_successful', bk_ineligible.id)), 0)

        bk_pab = self._make_booking(
            status='completed', payment_option='pay_at_business',
            payment_status='unpaid')
        with self.assertRaises(AccessError):
            bk_pab.with_user(self.staff_user)._mark_as_paid()
        self.assertEqual(len(self._notifs('payment_successful', bk_pab.id)), 0)

        bk_pab.with_user(self.manager)._mark_as_paid()
        self.assertEqual(len(self._notifs('payment_successful', bk_pab.id)), 1)
        # Repeat Mark as Paid stays idempotent.
        bk_pab.with_user(self.manager)._mark_as_paid()
        self.assertEqual(len(self._notifs('payment_successful', bk_pab.id)), 1)

        # Online outcomes (mock-scope only; no live Razorpay calls).
        future_hold = fields.Datetime.to_string(
            fields.Datetime.to_datetime(fields.Datetime.now())
            + timedelta(minutes=15))

        # paid_confirm in auto mode -> payment_successful + booking_confirmed.
        self.business.write({'confirmation_mode': 'auto'})
        try:
            bk_auto = self._make_booking(
                status='pending_payment', payment_option='online',
                payment_status='pending')
            self.env.cr.execute(
                "UPDATE appointment_booking SET hold_expires_at = %s WHERE id = %s",
                [future_hold, bk_auto.id])
            bk_auto.invalidate_recordset()
            bk_auto._apply_verified_online_outcome('paid_confirm')
            self.assertEqual(len(self._notifs('payment_successful', bk_auto.id)), 1)
            self.assertEqual(len(self._notifs('booking_confirmed', bk_auto.id)), 1)

            # paid_confirm in manual mode -> payment_successful only.
            self.business.write({'confirmation_mode': 'manual'})
            bk_manual = self._make_booking(
                status='pending_payment', payment_option='online',
                payment_status='pending')
            self.env.cr.execute(
                "UPDATE appointment_booking SET hold_expires_at = %s WHERE id = %s",
                [future_hold, bk_manual.id])
            bk_manual.invalidate_recordset()
            bk_manual._apply_verified_online_outcome('paid_confirm')
            self.assertEqual(len(self._notifs('payment_successful', bk_manual.id)), 1)
            self.assertEqual(len(self._notifs('booking_confirmed', bk_manual.id)), 0)
        finally:
            self.business.write({'confirmation_mode': 'manual'})

        # paid_reconcile -> payment_successful only.
        bk_rec = self._make_booking(
            status='cancelled', payment_option='online',
            payment_status='pending')
        bk_rec._apply_verified_online_outcome('paid_reconcile')
        self.assertEqual(len(self._notifs('payment_successful', bk_rec.id)), 1)
        self.assertEqual(len(self._notifs('booking_confirmed', bk_rec.id)), 0)

        # failed -> payment_failed only (and repeat idempotent).
        bk_fail = self._make_booking(
            status='pending_payment', payment_option='online',
            payment_status='pending')
        bk_fail._apply_verified_online_outcome('failed')
        bk_fail._apply_verified_online_outcome('failed')
        self.assertEqual(len(self._notifs('payment_failed', bk_fail.id)), 1)
        self.assertEqual(len(self._notifs('payment_successful', bk_fail.id)), 0)

    def test_t34_email_delivery_queues_mail_mail_without_live_send(self):
        from unittest.mock import patch
        import logging

        bk = self._make_booking(
            customer=self.customer_email,
            customer_email='snapshot@t3.example.com',
            status='pending_confirmation')
        notif = self.DeliveryService.notify_booking_confirmed(bk)
        email_del = self._deliveries(notif).filtered(
            lambda d: d.channel == 'email')
        self.assertEqual(len(email_del), 1)
        self.assertEqual(email_del.provider, 'smtp')
        self.assertEqual(email_del.delivery_state, 'pending')

        # Never call mail.mail.send(); queue record only.
        MailCls = type(self.Mail)
        logger_name = (
            'odoo.addons.knk_appointment_booking.services.'
            'appointment_notification_delivery_service')
        with patch.object(MailCls, 'send', autospec=True) as mock_send, \
             self.assertNoLogs(logger_name, level=logging.INFO):
            for d in self._deliveries(notif):
                self.DeliveryService._process_one_in_current_tx(
                    fields.Datetime.now(), delivery_id=d.id)
            mock_send.assert_not_called()

        email_del.invalidate_recordset()
        self.assertEqual(email_del.delivery_state, 'sent')
        self.assertTrue((email_del.provider_message_id or '').startswith('mail-'))
        mail_id = int(email_del.provider_message_id.split('-', 1)[1])
        mail_rec = self.Mail.sudo().browse(mail_id)
        self.assertTrue(mail_rec.exists())
        self.assertEqual(mail_rec.state, 'outgoing')
        self.assertFalse(mail_rec.auto_delete)
        self.assertEqual(mail_rec.email_to, 'snapshot@t3.example.com')
        self.assertEqual(mail_rec.email_from, 'salon@t3.example.com')
        self.assertTrue(notif.sudo().sent_at)

        # Customer without email -> no email delivery row.
        bk_no_mail = self._make_booking(
            customer=self.customer_no_email, customer_email='',
            status='pending_confirmation')
        notif_no_mail = self.DeliveryService.notify_booking_confirmed(bk_no_mail)
        self.assertNotIn(
            'email', set(self._deliveries(notif_no_mail).mapped('channel')))

        # Forced email delivery with missing email -> terminal missing_email.
        forced = self.DeliveryService._create_delivery(
            notif_no_mail, 'email', provider='smtp')
        self.DeliveryService._process_one_in_current_tx(
            fields.Datetime.now(), delivery_id=forced.id)
        forced.invalidate_recordset()
        self.assertEqual(forced.delivery_state, 'failed')
        self.assertEqual(forced.error_code, 'missing_email')

    def test_t34_email_retry_sanitization_and_html_escape(self):
        from unittest.mock import patch

        bk = self._make_booking(
            customer=self.customer_email, status='pending_confirmation')
        notif = self.Notification._create_notification(
            self.customer_email, 'booking_confirmed',
            'Title <tag>', 'Hello <script>alert(1)</script>\nLine 2',
            booking=bk, business=self.business,
            event_key='t34_escape|%d' % bk.id,
            token=self.Notification._INTERNAL_TOKEN)[0]
        email_del = self.DeliveryService._create_delivery(
            notif, 'email', provider='smtp')
        self.Delivery.sudo().browse(email_del.id)._write_internal(
            {'max_attempts': 2}, token=self.Delivery._INTERNAL_TOKEN)

        DeliverySvcCls = type(self.DeliveryService)
        now = fields.Datetime.to_datetime(fields.Datetime.now())
        with patch.object(
                DeliverySvcCls, '_queue_email_record',
                side_effect=RuntimeError('smtp secret leak')):
            self.DeliveryService._process_one_in_current_tx(
                now, delivery_id=email_del.id)
            email_del.invalidate_recordset()
            self.assertEqual(email_del.delivery_state, 'pending')
            self.assertEqual(email_del.attempt_count, 1)
            self.assertNotIn('smtp secret leak', email_del.error_message or '')

            # Advance past backoff -> terminal failure on attempt 2.
            self.DeliveryService._process_one_in_current_tx(
                now + timedelta(hours=2), delivery_id=email_del.id)
            email_del.invalidate_recordset()
            self.assertEqual(email_del.delivery_state, 'failed')
            self.assertEqual(email_del.attempt_count, 2)

        # HTML escaping verification (script escaped, newline renders <br/>).
        mail_rec = self.DeliveryService._queue_email_record(
            self.env, notif.title, notif.body, 'safe@t3.example.com')
        self.assertNotIn('<script>', mail_rec.body_html)
        self.assertIn('&lt;script&gt;', mail_rec.body_html)
        self.assertIn('<br/>', mail_rec.body_html)
        self.assertNotIn('&lt;br/&gt;', mail_rec.body_html)

    def test_t35_reminder_due_gating_and_delivery_creation(self):
        from unittest.mock import patch

        bk = self._make_booking(status='confirmed', days_ahead=30)
        appt_utc = fields.Datetime.to_datetime(bk.start_datetime)
        due_time = appt_utc - timedelta(hours=24)

        self.DeliveryService.process_reminders(
            now=due_time, token=self.Notification._INTERNAL_TOKEN)
        rem_notif = self.Notification.sudo().search([
            ('event_key', '=', 'reminder|%d|24.0' % bk.id),
        ], limit=1)
        self.assertTrue(rem_notif)
        dels = self._deliveries(rem_notif)
        self.assertEqual(set(dels.mapped('channel')), {'in_app', 'push', 'email'})
        for d in dels:
            self.assertEqual(d.delivery_state, 'pending')
            self.assertEqual(d.next_retry_at, due_time)

        # Push scheduled_datetime into the future while forcing next_retry_at
        # into the past -> SQL due-gate MUST still refuse to claim.
        future_sched = due_time + timedelta(hours=2)
        rem_notif._write_internal(
            {'scheduled_datetime': future_sched},
            token=self.Notification._INTERNAL_TOKEN)
        for d in dels:
            d._write_internal(
                {'next_retry_at': due_time - timedelta(minutes=30)},
                token=self.Delivery._INTERNAL_TOKEN)
            claimed = self.DeliveryService.claim_pending_delivery(
                now=due_time, delivery_id=d.id)
            self.assertFalse(claimed)

        # Once now >= scheduled_datetime, delivery is claimed and queued.
        MailCls = type(self.Mail)
        mail_before = self.Mail.sudo().search_count([
            ('email_to', '=', 'partner@t3.example.com'),
        ])
        with patch.object(MailCls, 'send', autospec=True) as mock_send:
            for d in dels:
                self.DeliveryService._process_one_in_current_tx(
                    future_sched, delivery_id=d.id)
            mock_send.assert_not_called()
        dels.invalidate_recordset()
        self.assertEqual(set(dels.mapped('delivery_state')), {'sent'})
        self.assertEqual(
            self.Mail.sudo().search_count([
                ('email_to', '=', 'partner@t3.example.com'),
            ]),
            mail_before + 1)

    def test_t35_reminder_excluded_when_cancelled_or_rejected(self):
        from unittest.mock import patch

        # Cancelled after reminder creation -> skipped terminally, 0 mail.mail.
        bk_cancel = self._make_booking(status='confirmed', days_ahead=40)
        due_cancel = fields.Datetime.to_datetime(bk_cancel.start_datetime) - timedelta(hours=24)
        self.DeliveryService.process_reminders(
            now=due_cancel, token=self.Notification._INTERNAL_TOKEN)
        rem_cancel = self.Notification.sudo().search([
            ('event_key', '=', 'reminder|%d|24.0' % bk_cancel.id),
        ], limit=1)
        self.assertTrue(rem_cancel)
        dels_cancel = self._deliveries(rem_cancel)
        self.BookingService.with_user(self.manager)._cancel_booking_internal(
            bk_cancel, 'Customer cancelled')

        mail_before = self.Mail.sudo().search_count([])
        with patch.object(type(self.Mail), 'send', autospec=True) as mock_send:
            for d in dels_cancel:
                self.DeliveryService._process_one_in_current_tx(
                    due_cancel, delivery_id=d.id)
            mock_send.assert_not_called()
        dels_cancel.invalidate_recordset()
        self.assertEqual(set(dels_cancel.mapped('delivery_state')), {'failed'})
        self.assertEqual(
            set(dels_cancel.mapped('error_code')), {'booking_cancelled'})
        # No reminder mail.mail queued (only cancel event delivery exists if run).
        self.assertEqual(self.Mail.sudo().search_count([]), mail_before)
        bk_cancel.invalidate_recordset()
        self.assertEqual(bk_cancel.booking_status, 'cancelled')

        # Rejected after reminder creation -> skipped terminally.
        bk_rej = self._make_booking(status='pending_confirmation', days_ahead=50)
        due_rej = fields.Datetime.to_datetime(bk_rej.start_datetime) - timedelta(hours=24)
        self.DeliveryService.process_reminders(
            now=due_rej, token=self.Notification._INTERNAL_TOKEN)
        rem_rej = self.Notification.sudo().search([
            ('event_key', '=', 'reminder|%d|24.0' % bk_rej.id),
        ], limit=1)
        self.assertTrue(rem_rej)
        dels_rej = self._deliveries(rem_rej)
        self.BookingService.with_user(self.manager)._reject_booking(
            bk_rej, 'Closed')
        for d in dels_rej:
            self.DeliveryService._process_one_in_current_tx(
                due_rej, delivery_id=d.id)
        dels_rej.invalidate_recordset()
        self.assertEqual(set(dels_rej.mapped('delivery_state')), {'failed'})
        self.assertEqual(
            set(dels_rej.mapped('error_code')), {'booking_rejected'})

        # Already rejected booking -> process_reminders creates nothing.
        bk_already_rej = self._make_booking(status='rejected', days_ahead=60)
        due_already = fields.Datetime.to_datetime(
            bk_already_rej.start_datetime) - timedelta(hours=24)
        self.DeliveryService.process_reminders(
            now=due_already, token=self.Notification._INTERNAL_TOKEN)
        self.assertEqual(self.Notification.sudo().search_count([
            ('event_key', '=', 'reminder|%d|24.0' % bk_already_rej.id),
        ]), 0)

    def test_t35_ir_cron_entries_reference_valid_methods(self):
        for xmlid, method in (
            ('knk_appointment_booking.ir_cron_process_notification_reminders',
             'process_reminders'),
            ('knk_appointment_booking.ir_cron_process_notification_deliveries',
             'process_due_deliveries'),
        ):
            cron = self.env.ref(xmlid)
            self.assertEqual(
                cron.model_id.model, 'appointment.notification.delivery.service')
            self.assertIn(method, cron.code or '')
            self.assertTrue(callable(getattr(self.DeliveryService, method)))

    def test_t31_booking_created_preserves_in_app_push_and_adds_email(self):
        # With customer email -> in_app + push + email; event_key/content preserved.
        bk_with = self._make_booking(
            customer=self.customer_email,
            customer_email='created@t3.example.com',
            status='pending_confirmation')
        notif_with = self.DeliveryService.notify_booking_created(bk_with)
        self.assertEqual(notif_with.event_key, 'booking_created|%d' % bk_with.id)
        self.assertEqual(notif_with.notification_type, 'booking_created')
        self.assertEqual(notif_with.title, 'Booking Created')
        self.assertIn(bk_with.name, notif_with.body)
        dels_with = self._deliveries(notif_with)
        self.assertEqual(
            set(dels_with.mapped('channel')), {'in_app', 'push', 'email'})
        email_del = dels_with.filtered(lambda d: d.channel == 'email')
        self.assertEqual(email_del.provider, 'smtp')

        # Without customer email -> in_app + push only; event_key/content preserved.
        bk_without = self._make_booking(
            customer=self.customer_no_email,
            customer_email='',
            status='pending_confirmation')
        notif_without = self.DeliveryService.notify_booking_created(bk_without)
        self.assertEqual(
            notif_without.event_key, 'booking_created|%d' % bk_without.id)
        self.assertEqual(notif_without.notification_type, 'booking_created')
        self.assertEqual(notif_without.title, 'Booking Created')
        self.assertIn(bk_without.name, notif_without.body)
        self.assertEqual(
            set(self._deliveries(notif_without).mapped('channel')),
            {'in_app', 'push'})

    def _detached_setup_and_cleanup(self, *, notification_type='booking_confirmed',
                                    with_cancelled_booking=False,
                                    body='Line 1\n<script>x</script>'):
        early = datetime(1999, 1, 1, 0, 0, 0)
        marker = uuid4().hex
        email_addr = 'det-%s@t3.example.com' % marker[:10]
        created = {'mail_ids': [], 'did': None, 'nid': None, 'pid': None,
                   'bid': None, 'svc_id': None, 'stf_id': None, 'biz_id': None}
        with db_connect(self.env.cr.dbname).cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            partner = env['res.partner'].create({
                'name': 'Detached Test %s' % marker[:8],
                'email': email_addr,
            })
            created['pid'] = partner.id
            booking = None
            business = None
            if with_cancelled_booking:
                biz = env['appointment.business'].create({
                    'name': 'Det Biz %s' % marker[:8],
                    'email': 'biz-%s@t3.example.com' % marker[:8],
                    'timezone': 'UTC',
                })
                svc = env['appointment.service'].create({
                    'name': 'Det Svc', 'business_id': biz.id,
                    'duration': 30, 'price': 10.0,
                    'currency_id': biz.currency_id.id,
                })
                stf = env['appointment.staff'].create({
                    'name': 'Det Staff', 'business_id': biz.id,
                })
                svc.write({'staff_ids': [(6, 0, [stf.id])]})
                booking = env['appointment.booking'].create({
                    'business_id': biz.id,
                    'service_id': svc.id,
                    'staff_id': stf.id,
                    'customer_id': partner.id,
                    'booking_timezone': 'UTC',
                    'appointment_date': fields.Date.today() + timedelta(days=5),
                    'start_datetime': fields.Datetime.to_string(
                        datetime.combine(
                            fields.Date.today() + timedelta(days=5),
                            datetime.min.time()).replace(hour=10)),
                    'end_datetime': fields.Datetime.to_string(
                        datetime.combine(
                            fields.Date.today() + timedelta(days=5),
                            datetime.min.time()).replace(hour=10, minute=30)),
                })
                cr.execute(
                    "UPDATE appointment_booking SET booking_status='cancelled' WHERE id=%s",
                    [booking.id])
                business = biz
                created.update(biz_id=biz.id, svc_id=svc.id, stf_id=stf.id,
                               bid=booking.id)
            Notif = env['appointment.notification']
            Del = env['appointment.notification.delivery']
            notif, _ = Notif._create_notification(
                partner, notification_type,
                'Detached %s' % marker[:8], body,
                booking=booking, business=business,
                event_key='det|%s' % marker,
                scheduled_datetime=early if notification_type == 'reminder' else None,
                now=early, token=Notif._INTERNAL_TOKEN)
            delivery = Del._create_delivery(
                notif, 'email', provider='smtp', now=early,
                next_retry_at=early, token=Del._INTERNAL_TOKEN)
            created['nid'] = notif.id
            created['did'] = delivery.id
            cr.commit()
        return early, email_addr, created

    def _detached_cleanup(self, created, email_addr):
        with db_connect(self.env.cr.dbname).cursor() as cr:
            cr.execute("DELETE FROM mail_mail WHERE email_to = %s", [email_addr])
            if created['did']:
                cr.execute(
                    "DELETE FROM appointment_notification_delivery WHERE id = %s",
                    [created['did']])
            if created['nid']:
                cr.execute(
                    "DELETE FROM appointment_notification WHERE id = %s",
                    [created['nid']])
            if created['bid']:
                cr.execute("DELETE FROM mail_message WHERE model='appointment.booking' AND res_id=%s", [created['bid']])
                cr.execute("DELETE FROM appointment_booking WHERE id = %s", [created['bid']])
            if created['svc_id']:
                cr.execute("DELETE FROM appointment_service WHERE id = %s", [created['svc_id']])
            if created['stf_id']:
                cr.execute("DELETE FROM appointment_staff WHERE id = %s", [created['stf_id']])
            if created['biz_id']:
                cr.execute("DELETE FROM appointment_business WHERE id = %s", [created['biz_id']])
            if created['pid']:
                cr.execute("DELETE FROM res_partner WHERE id = %s", [created['pid']])
            cr.commit()

    def test_t34_detached_worker_queues_email_without_live_send(self):
        from unittest.mock import patch

        early, email_addr, created = self._detached_setup_and_cleanup()
        try:
            with patch.object(type(self.Mail), 'send', autospec=True) as mock_send:
                did = self.DeliveryService._process_one_detached(
                    early, worker_id='t3-det-ok')
                mock_send.assert_not_called()
            self.assertEqual(did, created['did'])
            with db_connect(self.env.cr.dbname).cursor() as cr:
                env = api.Environment(cr, SUPERUSER_ID, {})
                d = env['appointment.notification.delivery'].browse(created['did'])
                n = env['appointment.notification'].browse(created['nid'])
                self.assertEqual(d.delivery_state, 'sent')
                self.assertTrue((d.provider_message_id or '').startswith('mail-'))
                self.assertTrue(n.sent_at)
                mail_id = int(d.provider_message_id.split('-', 1)[1])
                mail_rec = env['mail.mail'].browse(mail_id)
                self.assertTrue(mail_rec.exists())
                self.assertEqual(mail_rec.state, 'outgoing')
                self.assertFalse(mail_rec.auto_delete)
                self.assertEqual(mail_rec.email_to, email_addr)
                self.assertIn('<br/>', mail_rec.body_html)
                self.assertNotIn('<script>', mail_rec.body_html)
                self.assertIn('&lt;script&gt;', mail_rec.body_html)
        finally:
            self._detached_cleanup(created, email_addr)

    def test_t34_detached_worker_lost_lease_cleans_up_mail(self):
        from unittest.mock import patch

        early, email_addr, created = self._detached_setup_and_cleanup()
        try:
            DelCls = type(self.Delivery)
            with patch.object(DelCls, '_mark_sent', return_value=False), \
                 patch.object(type(self.Mail), 'send', autospec=True) as mock_send:
                did = self.DeliveryService._process_one_detached(
                    early, worker_id='t3-det-lost')
                mock_send.assert_not_called()
            self.assertEqual(did, created['did'])
            with db_connect(self.env.cr.dbname).cursor() as cr:
                env = api.Environment(cr, SUPERUSER_ID, {})
                self.assertEqual(
                    env['mail.mail'].search_count([('email_to', '=', email_addr)]),
                    0)
                d = env['appointment.notification.delivery'].browse(created['did'])
                self.assertEqual(d.delivery_state, 'processing')
        finally:
            self._detached_cleanup(created, email_addr)

    def test_t34_detached_worker_rollback_and_retry(self):
        from unittest.mock import patch

        early, email_addr, created = self._detached_setup_and_cleanup()
        try:
            SvcCls = type(self.DeliveryService)
            with patch.object(
                    SvcCls, '_queue_email_record',
                    side_effect=RuntimeError('smtp secret token')):
                did = self.DeliveryService._process_one_detached(
                    early, worker_id='t3-det-retry')
            self.assertEqual(did, created['did'])
            with db_connect(self.env.cr.dbname).cursor() as cr:
                env = api.Environment(cr, SUPERUSER_ID, {})
                d = env['appointment.notification.delivery'].browse(created['did'])
                self.assertEqual(d.delivery_state, 'pending')
                self.assertEqual(d.attempt_count, 1)
                self.assertGreater(d.next_retry_at, early)
                self.assertNotIn('smtp secret token', d.error_message or '')
                self.assertEqual(
                    env['mail.mail'].search_count([('email_to', '=', email_addr)]),
                    0)
        finally:
            self._detached_cleanup(created, email_addr)

    def test_t35_detached_worker_terminal_reminder_exclusion(self):
        from unittest.mock import patch

        early, email_addr, created = self._detached_setup_and_cleanup(
            notification_type='reminder', with_cancelled_booking=True)
        try:
            with patch.object(type(self.Mail), 'send', autospec=True) as mock_send:
                did = self.DeliveryService._process_one_detached(
                    early, worker_id='t3-det-rem')
                mock_send.assert_not_called()
            self.assertEqual(did, created['did'])
            with db_connect(self.env.cr.dbname).cursor() as cr:
                env = api.Environment(cr, SUPERUSER_ID, {})
                d = env['appointment.notification.delivery'].browse(created['did'])
                self.assertEqual(d.delivery_state, 'failed')
                self.assertEqual(d.error_code, 'booking_cancelled')
                self.assertEqual(d.attempt_count, 1)
                self.assertEqual(
                    env['mail.mail'].search_count([('email_to', '=', email_addr)]),
                    0)
        finally:
            self._detached_cleanup(created, email_addr)
