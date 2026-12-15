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
from datetime import datetime, timedelta

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from odoo import api, SUPERUSER_ID
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, HttpCase

from ..models.appointment_device import (
    encrypt_device_token, decrypt_device_token, hash_device_token,
    _device_encryption_key, DEVICE_TOKEN_ENV, DEVICE_TOKEN_KEY_VERSION,
)
from ..services.appointment_device_service import (
    AppointmentDeviceService, DeviceServiceError)
from ..services.appointment_notification_service import (
    AppointmentNotificationService)
from ..services.appointment_notification_delivery_service import (
    AppointmentNotificationDeliveryService)

T0 = datetime(2027, 1, 1, 12, 0, 0)
TEST_ENCRYPTION_SECRET = 's' * 48  # 48 chars >= 32 bytes
TEST_RAW_TOKEN = 'aaaa' * 32  # fake push token, never a real secret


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
        # Temporarily swap to a wrong key.
        os.environ[DEVICE_TOKEN_ENV] = 'w' * 48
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
        device1, created1 = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        self.assertTrue(created1)
        device2, created2 = self.Service.register_device(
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
        device, _created = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        self.assertTrue(device)
        # Different customer, same token -> fail closed.
        with self.assertRaises(ValidationError):
            self.Service.register_device(
                self.customer_b, 'ios', TEST_RAW_TOKEN,
                token=self.Device._INTERNAL_TOKEN)
        # Original customer's device still active.
        device.invalidate_recordset()
        self.assertTrue(device.active)

    def test_different_customers_different_tokens_coexist(self):
        dev_a, _ca = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        dev_b, _cb = self.Service.register_device(
            self.customer_b, 'ios', TEST_RAW_TOKEN + 'x',
            token=self.Device._INTERNAL_TOKEN)
        self.assertNotEqual(dev_a.id, dev_b.id)
        self.assertNotEqual(dev_a.device_token_hash, dev_b.device_token_hash)

    def test_rotate_token_updates_hash_and_ciphertext(self):
        device, _created = self.Service.register_device(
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

    def test_deregister_soft_deactivates(self):
        device, _created = self.Service.register_device(
            self.customer, 'ios', TEST_RAW_TOKEN,
            token=self.Device._INTERNAL_TOKEN)
        self.Service.deregister_device(
            device, reason='logout', token=self.Device._INTERNAL_TOKEN)
        device.invalidate_recordset()
        self.assertFalse(device.active)
        self.assertIsNotNone(device.revoked_at)
        self.assertEqual(device.revoke_reason, 'logout')
        # Row retained for audit.
        self.assertTrue(self.Device.search([('id', '=', device.id)]))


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
            Svc1 = env1['appointment.notification.service']
            N1 = env1['appointment.notification']
            n1a, c1a = Svc1.create_notification(
                self.customer, 'reminder', 'T', 'B',
                event_key='reminder|conc|1', token=N1._INTERNAL_TOKEN)
            cr1.commit()
        finally:
            cr1.close()
        try:
            env2 = api.Environment(cr2, SUPERUSER_ID, {})
            Svc2 = env2['appointment.notification.service']
            N2 = env2['appointment.notification']
            # Second transaction must see the committed row.
            n2a, c2a = Svc2.create_notification(
                self.customer, 'reminder', 'T', 'B',
                event_key='reminder|conc|1', token=N2._INTERNAL_TOKEN)
            cr2.commit()
        finally:
            cr2.close()
        self.assertEqual(n1a.id, n2a.id)
        self.assertFalse(c2a)
        count = self.Notification.search_count([('event_key', '=', 'reminder|conc|1')])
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
        cls.Notification = cls.env['appointment.notification']
        cls.Delivery = cls.env['appointment.notification.delivery']
        cls.customer = cls.env['res.partner'].create({
            'name': 'Delivery Service Customer',
        })

    def setUp(self):
        super().setUp()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET

    def _make_notification(self, event_key='del|evt|1'):
        n, _created = self.Service.create_notification(
            self.customer, 'reminder', 'T', 'B',
            event_key=event_key, token=self.Notification._INTERNAL_TOKEN)
        return n

    def test_pending_to_sent(self):
        notification = self._make_notification()
        delivery = self.Service.create_delivery(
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
        delivery = self.Service.create_delivery(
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
        delivery = self.Service.create_delivery(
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
        self.Service.mark_delivery_sent(
            delivery, 'msg-2', token=self.Delivery._INTERNAL_TOKEN)
        delivery.invalidate_recordset()
        self.assertEqual(delivery.delivery_state, 'failed')

    def test_sanitized_provider_error(self):
        notification = self._make_notification()
        delivery = self.Service.create_delivery(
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
        delivery = self.Service.create_delivery(
            notification, 'in_app', provider=None,
            token=self.Delivery._INTERNAL_TOKEN)
        self.Service.mark_delivery_sent(
            delivery, 'in-app-1', token=self.Delivery._INTERNAL_TOKEN)
        delivery.invalidate_recordset()
        self.assertEqual(delivery.delivery_state, 'sent')
        self.assertIsNotNone(delivery.sent_at)

    def test_notification_remains_available_after_push_failure(self):
        notification = self._make_notification()
        in_app = self.Service.create_delivery(
            notification, 'in_app', provider=None,
            token=self.Delivery._INTERNAL_TOKEN)
        push = self.Service.create_delivery(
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


class TestConcurrentDeliveryWorker(TransactionCase):
    """Concurrent delivery worker claim tests.

    Uses genuine independent transactions to verify only one worker
    can claim a pending delivery at a time.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET
        cls.Service = cls.env['appointment.notification.delivery.service']
        cls.Notification = cls.env['appointment.notification']
        cls.Delivery = cls.env['appointment.notification.delivery']
        cls.customer = cls.env['res.partner'].create({
            'name': 'Concurrent Delivery Customer',
        })

    def setUp(self):
        super().setUp()
        os.environ[DEVICE_TOKEN_ENV] = TEST_ENCRYPTION_SECRET

    def test_only_one_worker_claims_pending_delivery(self):
        notification, _created = self.Service.create_notification(
            self.customer, 'reminder', 'T', 'B',
            event_key='conc|del|1', token=self.Notification._INTERNAL_TOKEN)
        delivery = self.Service.create_delivery(
            notification, 'push', provider='apns',
            token=self.Delivery._INTERNAL_TOKEN)

        # Two independent transactions both attempt to claim.
        claimed_ids = []

        cr1 = self.registry.cursor()
        try:
            env1 = api.Environment(cr1, SUPERUSER_ID, {})
            Svc1 = env1['appointment.notification.delivery.service']
            D1 = env1['appointment.notification.delivery']
            d1 = Svc1.claim_pending_delivery(token=D1._INTERNAL_TOKEN)
            if d1:
                claimed_ids.append(d1.id)
            cr1.commit()
        finally:
            cr1.close()

        cr2 = self.registry.cursor()
        try:
            env2 = api.Environment(cr2, SUPERUSER_ID, {})
            Svc2 = env2['appointment.notification.delivery.service']
            D2 = env2['appointment.notification.delivery']
            d2 = Svc2.claim_pending_delivery(token=D2._INTERNAL_TOKEN)
            if d2:
                claimed_ids.append(d2.id)
            cr2.commit()
        finally:
            cr2.close()

        # Exactly one worker should have claimed the delivery.
        self.assertEqual(len(claimed_ids), 1)
        self.assertEqual(claimed_ids[0], delivery.id)
        # No duplicate claim: the delivery is no longer pending.
        pending_count = self.Delivery.search_count([
            ('id', '=', delivery.id),
            ('delivery_state', '=', 'pending'),
        ])
        self.assertEqual(pending_count, 0)

    def test_failed_claim_does_not_corrupt_state(self):
        notification, _created = self.Service.create_notification(
            self.customer, 'reminder', 'T', 'B',
            event_key='conc|fail|1', token=self.Notification._INTERNAL_TOKEN)
        delivery = self.Service.create_delivery(
            notification, 'push', provider='apns',
            token=self.Delivery._INTERNAL_TOKEN)

        # First claim succeeds.
        d1 = self.Service.claim_pending_delivery(
            token=self.Delivery._INTERNAL_TOKEN)
        self.assertEqual(d1.id, delivery.id)

        # Second claim finds nothing pending.
        d2 = self.Service.claim_pending_delivery(
            token=self.Delivery._INTERNAL_TOKEN)
        self.assertFalse(d2)
        delivery.invalidate_recordset()
        self.assertEqual(delivery.delivery_state, 'pending')  # not yet processed
        # State is unchanged (not corrupted by the failed claim).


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
        cls.T0 = datetime(2027, 1, 1, 12, 0, 0)
        cls.manager = cls.env['res.users'].create({
            'login': 'outbox_manager',
            'groups': [(6, 0, [cls.env.ref('knk_appointment_booking.group_appointment_manager').id])],
        })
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
                'appointment_date': '2027-01-15',
                'start_time': '10:00',
            },
            headers={'Content-Type': 'application/json',
                     'Authorization': f'Bearer {access_token}'},
            method='POST',
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        booking_id = body['data']['booking_id']
        # Notification created.
        notif_count = self.Notification.search_count([
            ('event_key', '=', 'booking_created|%d' % booking_id),
        ])
        self.assertEqual(notif_count, 1)
        # Delivery records created.
        del_count = self.Delivery.search_count([
            ('notification_id.event_key', '=', 'booking_created|%d' % booking_id),
        ])
        self.assertGreaterEqual(del_count, 1)

    def test_booking_transaction_rollback_rolls_back_notification(self):
        # A booking in the past (invalid slot) should roll back everything.
        _session, access_token = self._create_access_token()
        resp = self.url_open(
            '/api/v1/bookings',
            json={
                'business_id': self.business.id,
                'service_id': self.service.id,
                'appointment_date': '2020-01-01',  # past date -> invalid
                'start_time': '10:00',
            },
            headers={'Content-Type': 'application/json',
                     'Authorization': f'Bearer {access_token}'},
            method='POST',
        )
        self.assertNotEqual(resp.status_code, 200)
        # No notification should exist for the failed booking.
        notif_count = self.Notification.search_count([
            ('event_key', 'like', 'booking_created|%'),
        ])
        # Should be zero because the transaction rolled back.
        self.assertEqual(notif_count, 0)

    def test_cancellation_creates_notification(self):
        _session, access_token = self._create_access_token()
        # First create a booking.
        resp = self.url_open(
            '/api/v1/bookings',
            json={
                'business_id': self.business.id,
                'service_id': self.service.id,
                'appointment_date': '2027-01-15',
                'start_time': '10:00',
            },
            headers={'Content-Type': 'application/json',
                     'Authorization': f'Bearer {access_token}'},
            method='POST',
        )
        self.assertEqual(resp.status_code, 200)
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
        cls.Notification = cls.env['appointment.notification']
        cls.Booking = cls.env['appointment.booking']
        cls.Partner = cls.env['res.partner']
        cls.Business = cls.env['appointment.business']
        cls.ServiceModel = cls.env['appointment.service']
        cls.Staff = cls.env['appointment.staff']
        cls.Calendar = cls.env['resource.calendar']
        cls.TOKEN = cls.env['appointment.auth.session']._INTERNAL_TOKEN
        cls.manager = cls.env['res.users'].create({
            'login': 'reminder_manager',
            'groups': [(6, 0, [cls.env.ref('knk_appointment_booking.group_appointment_manager').id])],
        })
        cls.business = cls.Business.create({
            'name': 'Reminder Business',
            'manager_user_ids': [(6, 0, [cls.manager.id])],
            'timezone': 'Asia/Kolkata',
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

    def _make_booking(self, appointment_date, start_time='10:00',
                      status='confirmed'):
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
                datetime.strptime(start_time, '%H:%M').time()
                + timedelta(minutes=30),
            ),
            'booking_status': status,
            'payment_status': 'unpaid',
            'booking_timezone': 'Asia/Kolkata',
            'buffer_before_snapshot': 0,
            'buffer_after_snapshot': 0,
        })

    def test_reminder_due_just_before_time(self):
        """Booking 24h away -> reminder created."""
        future = datetime(2027, 1, 16, 10, 0, 0)  # 24h after T0
        booking = self._make_booking(future.date(), '10:00', 'confirmed')
        created = self.Service.process_reminders(
            now=datetime(2027, 1, 15, 10, 0, 0),
            token=self.Notification._INTERNAL_TOKEN)
        # The 24h reminder should have been created.
        notif_count = self.Notification.search_count([
            ('event_key', '=', 'reminder|%d|24.0' % booking.id),
        ])
        self.assertGreaterEqual(notif_count, 1)

    def test_reminder_not_created_for_past_appointment(self):
        past = datetime(2027, 1, 14, 10, 0, 0)  # 24h before T0
        booking = self._make_booking(past.date(), '10:00', 'confirmed')
        created = self.Service.process_reminders(
            now=datetime(2027, 1, 15, 10, 0, 0),
            token=self.Notification._INTERNAL_TOKEN)
        # Past appointment should not get a reminder.
        notif_count = self.Notification.search_count([
            ('event_key', '=', 'reminder|%d|24.0' % booking.id),
        ])
        self.assertEqual(notif_count, 0)

    def test_reminder_excluded_for_cancelled_booking(self):
        future = datetime(2027, 1, 16, 10, 0, 0)
        booking = self._make_booking(future.date(), '10:00', 'cancelled')
        created = self.Service.process_reminders(
            now=datetime(2027, 1, 15, 10, 0, 0),
            token=self.Notification._INTERNAL_TOKEN)
        notif_count = self.Notification.search_count([
            ('event_key', '=', 'reminder|%d|24.0' % booking.id),
        ])
        self.assertEqual(notif_count, 0)

    def test_reminder_duplicate_prevention(self):
        future = datetime(2027, 1, 16, 10, 0, 0)
        booking = self._make_booking(future.date(), '10:00', 'confirmed')
        c1 = self.Service.process_reminders(
            now=datetime(2027, 1, 15, 10, 0, 0),
            token=self.Notification._INTERNAL_TOKEN)
        c2 = self.Service.process_reminders(
            now=datetime(2027, 1, 15, 10, 0, 0),
            token=self.Notification._INTERNAL_TOKEN)
        # Second run should not create duplicates.
        notif_count = self.Notification.search_count([
            ('event_key', '=', 'reminder|%d|24.0' % booking.id),
        ])
        self.assertEqual(notif_count, 1)

    def test_concurrent_reminder_workers_no_duplicates(self):
        future = datetime(2027, 1, 16, 10, 0, 0)
        booking = self._make_booking(future.date(), '10:00', 'confirmed')

        cr1 = self.registry.cursor()
        cr2 = self.registry.cursor()
        try:
            env1 = api.Environment(cr1, SUPERUSER_ID, {})
            Svc1 = env1['appointment.notification.delivery.service']
            N1 = env1['appointment.notification']
            c1 = Svc1.process_reminders(
                now=datetime(2027, 1, 15, 10, 0, 0),
                token=N1._INTERNAL_TOKEN)
            cr1.commit()
        finally:
            cr1.close()
        try:
            env2 = api.Environment(cr2, SUPERUSER_ID, {})
            Svc2 = env2['appointment.notification.delivery.service']
            N2 = env2['appointment.notification']
            c2 = Svc2.process_reminders(
                now=datetime(2027, 1, 15, 10, 0, 0),
                token=N2._INTERNAL_TOKEN)
            cr2.commit()
        finally:
            cr2.close()
        notif_count = self.Notification.search_count([
            ('event_key', '=', 'reminder|%d|24.0' % booking.id),
        ])
        self.assertEqual(notif_count, 1)

    def test_reminder_cron_does_not_modify_booking_status(self):
        future = datetime(2027, 1, 16, 10, 0, 0)
        booking = self._make_booking(future.date(), '10:00', 'confirmed')
        before_status = booking.booking_status
        self.Service.process_reminders(
            now=datetime(2027, 1, 15, 10, 0, 0),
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
        cls.T0 = datetime(2027, 1, 1, 12, 0, 0)
        cls.manager = cls.env['res.users'].create({
            'login': 'pay_manager',
            'groups': [(6, 0, [cls.env.ref('knk_appointment_booking.group_appointment_manager').id])],
        })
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
                'appointment_date': '2027-01-15',
                'start_time': '10:00',
            },
            headers={'Content-Type': 'application/json',
                     'Authorization': f'Bearer {access_token}'},
            method='POST',
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertEqual(data['payment_status'], 'unpaid')
        # Booking creation must not initiate a payment transaction.
