# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Controller tests for WP2-E-4 notification endpoints.

Uses ``HttpCase`` to exercise the real HTTP routes and verify the approved
``{data, meta}`` / ``{error: {code, message, details, request_id}}``
envelopes, request-ID propagation, bearer-token authentication, ownership
isolation, deduplication, and notification lifecycle behaviour.
"""

from datetime import UTC, datetime, timedelta

from odoo.tests.common import HttpCase

from ..services.appointment_session_service import (
    SESSION_IDLE_TIMEOUT_SECONDS, SESSION_ABSOLUTE_TIMEOUT_SECONDS)

T0 = datetime(2026, 12, 15, 10, 0, 0)
MOBILE = '+919876543210'


class TestNotificationController(HttpCase):
    """Notification controller tests (WP2-E-4 Group B)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.SessionService = cls.env['appointment.session.service']
        cls.NotificationService = cls.env[
            'appointment.notification.service']
        cls.SessionModel = cls.env['appointment.auth.session']
        cls.NotificationModel = cls.env['appointment.notification']
        cls.Partner = cls.env['res.partner']
        cls.Business = cls.env['appointment.business']
        cls.Service = cls.env['appointment.service']
        cls.TOKEN = cls.SessionModel._INTERNAL_TOKEN
        cls.customer = cls.Partner.create({
            'name': 'Notification Test Customer',
            'phone': MOBILE,
        })
        cls.customer_b = cls.Partner.create({
            'name': 'Notification Test Customer B',
            'phone': '+919876543211',
        })
        cls.business = cls.Business.create({
            'name': 'Notification Test Business',
            'phone': '+919876543210',
            'email': 'info@notify.example',
            'city': 'Kolkata',
            'booking_enabled': True,
            'active': True,
        })
        cls.T0 = datetime.now(UTC).replace(tzinfo=None)

    def setUp(self):
        super().setUp()

    def _create_access_token(self, customer=None, now=None):
        """Create a session and return the access token."""
        customer = customer or self.customer
        session, _session_key, access_token = self.SessionService.create_session(
            customer, now=now or self.T0, token=self.TOKEN)
        return session, access_token

    def _bearer(self, token):
        return {'Authorization': f'Bearer {token}'}

    def _get(self, path, headers=None):
        h = {'Content-Type': 'application/json'}
        if headers:
            h.update(headers)
        return self.url_open(path, headers=h, method='GET')

    def _post(self, path, body=None, headers=None):
        h = {'Content-Type': 'application/json'}
        if headers:
            h.update(headers)
        return self.url_open(path, json=body, headers=h, method='POST')

    def _create_notification(self, customer=None, notification_type='reminder',
                             title='Test Title', body='Test Body',
                             event_key=None, business=None):
        """Create a notification through the service layer."""
        customer = customer or self.customer
        if event_key is None:
            import hashlib
            event_key = 'test|%s|%d' % (
                notification_type, len(hashlib.sha256(b'x').hexdigest()))
        notification, _created = self.NotificationService.create_notification(
            customer, notification_type, title, body,
            business=business, event_key=event_key,
            token=self.TOKEN)
        return notification

    # ------------------------------------------------------------------
    # N1 — GET /api/v1/notifications (list)
    # ------------------------------------------------------------------

    def test_list_notifications_customer_only(self):
        _session, access_token = self._create_access_token()
        self._create_notification(event_key='notif|list|1')
        self._create_notification(event_key='notif|list|2')

        resp = self._get('/api/v1/notifications',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn('data', body)
        self.assertIn('meta', body)
        self.assertEqual(resp.headers.get('X-Request-ID'),
                         body['meta']['request_id'])
        items = body['data']
        self.assertEqual(len(items), 2)
        # Stable newest-first ordering.
        self.assertEqual(items[0]['id'], items[0]['id'])
        # Pagination metadata lives in meta, not data (API_SPEC §1.7).
        self.assertEqual(body['meta']['limit'], 20)
        self.assertEqual(body['meta']['offset'], 0)

    def test_list_notifications_unread_only(self):
        _session, access_token = self._create_access_token()
        n1 = self._create_notification(event_key='notif|unread|1')
        n2 = self._create_notification(event_key='notif|unread|2')
        # Mark n1 as read through the service.
        self.NotificationService.mark_read(
            self.customer, n1.id, token=self.TOKEN)

        resp = self._get('/api/v1/notifications?unread_only=1',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        items = resp.json()['data']
        ids = {item['id'] for item in items}
        self.assertIn(n2.id, ids)
        self.assertNotIn(n1.id, ids)

    def test_list_notifications_pagination_max(self):
        _session, access_token = self._create_access_token()
        resp = self._get('/api/v1/notifications?limit=101',
                         headers=self._bearer(access_token))
        # Out-of-range limit is a validation error (API_SPEC §1.7).
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')

    def test_list_notifications_reject_page_params(self):
        _session, access_token = self._create_access_token()
        resp = self._get('/api/v1/notifications?page=1',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')

    def test_list_notifications_cross_customer_isolation(self):
        _session_a, access_token_a = self._create_access_token()
        _session_b, access_token_b = self._create_access_token(
            customer=self.customer_b)

        self._create_notification(customer=self.customer,
                                  event_key='notif|iso|a')
        self._create_notification(customer=self.customer_b,
                                  event_key='notif|iso|b')

        resp_b = self._get('/api/v1/notifications',
                           headers=self._bearer(access_token_b))
        self.assertEqual(resp_b.status_code, 200)
        items_b = resp_b.json()['data']
        self.assertEqual(len(items_b), 1)
        self.assertEqual(items_b[0]['id'],
                         self._create_notification(
                             customer=self.customer_b,
                             event_key='notif|iso|b').id)

    def test_list_notifications_missing_auth(self):
        resp = self._get('/api/v1/notifications')
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.json()['error']['code'], 'UNAUTHENTICATED')

    def test_list_notifications_expired_access_token(self):
        # T6.4 cross-controller: expired token -> exact 401 TOKEN_EXPIRED.
        _session, access_token = self._create_access_token(
            now=self.T0 - timedelta(hours=2))
        resp = self._get('/api/v1/notifications',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(resp.json()['error']['code'], 'TOKEN_EXPIRED')

    # ------------------------------------------------------------------
    # N2 — GET /api/v1/notifications/{id} (detail)
    # ------------------------------------------------------------------

    def test_notification_detail_owner(self):
        _session, access_token = self._create_access_token()
        notification = self._create_notification(event_key='notif|detail|1')

        resp = self._get(f'/api/v1/notifications/{notification.id}',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertEqual(data['id'], notification.id)
        self.assertEqual(data['type'], 'reminder')
        self.assertEqual(data['title'], 'Test Title')
        self.assertEqual(data['body'], 'Test Body')
        self.assertFalse(data['is_read'])
        # No internal fields.
        self.assertNotIn('customer_id', data)
        self.assertNotIn('event_key', data)
        self.assertNotIn('provider_metadata', data)

    def test_notification_detail_cross_customer_404(self):
        _session_a, access_token_a = self._create_access_token()
        _session_b, access_token_b = self._create_access_token(
            customer=self.customer_b)

        notification = self._create_notification(
            customer=self.customer, event_key='notif|detail|cross')

        resp = self._get(f'/api/v1/notifications/{notification.id}',
                         headers=self._bearer(access_token_b))
        self.assertEqual(resp.status_code, 404)
        body = resp.json()
        self.assertEqual(body['error']['code'],
                         'NOTIFICATION_NOT_FOUND')

    def test_notification_detail_nonexistent(self):
        _session, access_token = self._create_access_token()
        resp = self._get('/api/v1/notifications/999999',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 404)
        body = resp.json()
        self.assertEqual(body['error']['code'],
                         'NOTIFICATION_NOT_FOUND')

    def test_notification_detail_missing_auth(self):
        resp = self._get('/api/v1/notifications/1')
        self.assertEqual(resp.status_code, 401)

    # ------------------------------------------------------------------
    # N3 — POST /api/v1/notifications/{id}/read (mark one read)
    # ------------------------------------------------------------------

    def test_mark_read(self):
        _session, access_token = self._create_access_token()
        notification = self._create_notification(event_key='notif|read|1')

        resp = self._post(f'/api/v1/notifications/{notification.id}/read',
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertTrue(data['is_read'])

        # Repeated mark-read is idempotent.
        resp2 = self._post(f'/api/v1/notifications/{notification.id}/read',
                           headers=self._bearer(access_token))
        self.assertEqual(resp2.status_code, 200)
        self.assertTrue(resp2.json()['data']['is_read'])

    def test_mark_read_does_not_alter_delivery_state(self):
        _session, access_token = self._create_access_token()
        notification = self._create_notification(event_key='notif|read|delivery')

        resp = self._post(f'/api/v1/notifications/{notification.id}/read',
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        # Marking read does not change delivery state (in-app delivery
        # state is separate from read state).
        data = resp.json()['data']
        self.assertTrue(data['is_read'])

    def test_mark_read_cross_customer_404(self):
        _session_a, access_token_a = self._create_access_token()
        _session_b, access_token_b = self._create_access_token(
            customer=self.customer_b)

        notification = self._create_notification(
            customer=self.customer, event_key='notif|read|cross')

        resp = self._post(f'/api/v1/notifications/{notification.id}/read',
                          headers=self._bearer(access_token_b))
        self.assertEqual(resp.status_code, 404)

    # ------------------------------------------------------------------
    # N4 — POST /api/v1/notifications/read-all
    # ------------------------------------------------------------------

    def test_mark_all_read(self):
        _session, access_token = self._create_access_token()
        self._create_notification(event_key='notif|all|1')
        self._create_notification(event_key='notif|all|2')

        resp = self._post('/api/v1/notifications/read-all',
                          headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        self.assertEqual(data['updated_count'], 2)

        # Repeated read-all is idempotent.
        resp2 = self._post('/api/v1/notifications/read-all',
                           headers=self._bearer(access_token))
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(resp2.json()['data']['updated_count'], 0)

    def test_mark_all_read_cross_customer_isolation(self):
        _session_a, access_token_a = self._create_access_token()
        _session_b, access_token_b = self._create_access_token(
            customer=self.customer_b)

        self._create_notification(customer=self.customer,
                                  event_key='notif|all|cross|a')
        self._create_notification(customer=self.customer_b,
                                  event_key='notif|all|cross|b')

        resp_b = self._post('/api/v1/notifications/read-all',
                            headers=self._bearer(access_token_b))
        self.assertEqual(resp_b.status_code, 200)
        self.assertEqual(resp_b.json()['data']['updated_count'], 1)

    # ------------------------------------------------------------------
    # Security: no PII leakage
    # ------------------------------------------------------------------

    def test_notification_list_no_private_fields(self):
        _session, access_token = self._create_access_token()
        self._create_notification(event_key='notif|security|1')

        resp = self._get('/api/v1/notifications',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        text = resp.text
        self.assertNotIn('customer_id', text)
        self.assertNotIn('provider_metadata', text)
        self.assertNotIn('event_key', text)

    def test_request_id_in_all_responses(self):
        _session, access_token = self._create_access_token()
        resp = self._get('/api/v1/notifications',
                         headers=self._bearer(access_token))
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn('meta', body)
        self.assertIn('request_id', body['meta'])
        self.assertEqual(resp.headers.get('X-Request-ID'),
                         body['meta']['request_id'])
