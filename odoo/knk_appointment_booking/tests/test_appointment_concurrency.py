# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import UTC, date, datetime
import subprocess
import time
from uuid import uuid4

from odoo import SUPERUSER_ID, api, fields
from odoo.exceptions import ValidationError
from odoo.sql_db import db_connect
from odoo.tools import config
from odoo.tests.common import TransactionCase


PYTHON = '/Users/kanak/.pyenv/versions/3.14.0/bin/python3'
ODOO_ROOT = '/Users/kanak/workspace/odoo/community/20.0'
ADDONS_PATH = (
    '/Users/kanak/workspace/odoo/community/20.0/addons',
    '/Users/kanak/workspace/appointment-booking/odoo',
)
DATA_DIR = '/private/tmp/knk-abook20-test-isolated-data'


class TestAppointmentConcurrency(TransactionCase):
    """Exercise reservation locks with real independent PostgreSQL transactions."""

    local_date = date(2027, 1, 4)  # Monday
    now = datetime(2026, 12, 20, tzinfo=UTC)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dbname = cls.env.cr.dbname
        try:
            cls._db_host = config['db_host']
        except (KeyError, TypeError):
            cls._db_host = '/tmp'
        try:
            db_port = config['db_port']
        except (KeyError, TypeError):
            db_port = None
        cls._db_port = db_port or '5432'
        try:
            cls._db_user = config['db_user']
        except (KeyError, TypeError):
            cls._db_user = 'kanak'
        cls.marker = f"Concurrency {uuid4().hex}"
        with db_connect(cls.dbname).cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            company = env.company
            cls.calendar = env['resource.calendar'].create({
                'name': f"{cls.marker} calendar",
                'company_id': company.id,
                'attendance_ids': [(0, 0, {
                    'dayofweek': str(day), 'hour_from': 9, 'hour_to': 18,
                }) for day in range(7)],
            })
            cls.business_a = env['appointment.business'].create({
                'name': f"{cls.marker} business A", 'timezone': 'UTC',
                'confirmation_mode': 'manual',
            })
            cls.business_b = env['appointment.business'].create({
                'name': f"{cls.marker} business B", 'timezone': 'UTC',
                'confirmation_mode': 'manual',
            })
            cls.service_30_a = env['appointment.service'].create({
                'name': f"{cls.marker} service 30 A",
                'business_id': cls.business_a.id,
                'duration': 30, 'slot_interval': 30,
            })
            cls.service_60_a = env['appointment.service'].create({
                'name': f"{cls.marker} service 60 A",
                'business_id': cls.business_a.id,
                'duration': 60, 'slot_interval': 30,
            })
            cls.service_30_b = env['appointment.service'].create({
                'name': f"{cls.marker} service 30 B",
                'business_id': cls.business_b.id,
                'duration': 30, 'slot_interval': 30,
            })
            cls.staff_a1 = env['appointment.staff'].create({
                'name': f"{cls.marker} A1", 'business_id': cls.business_a.id,
                'working_schedule_id': cls.calendar.id,
            })
            cls.staff_a2 = env['appointment.staff'].create({
                'name': f"{cls.marker} A2", 'business_id': cls.business_a.id,
                'working_schedule_id': cls.calendar.id,
            })
            cls.staff_b1 = env['appointment.staff'].create({
                'name': f"{cls.marker} B1", 'business_id': cls.business_b.id,
                'working_schedule_id': cls.calendar.id,
            })
            cls.service_30_a.write({
                'staff_ids': [(6, 0, [cls.staff_a1.id, cls.staff_a2.id])],
            })
            cls.service_60_a.write({
                'staff_ids': [(6, 0, [cls.staff_a1.id, cls.staff_a2.id])],
            })
            cls.service_30_b.write({'staff_ids': [(6, 0, [cls.staff_b1.id])]})
            cls.customer = env['res.partner'].create({
                'name': f"{cls.marker} customer",
            })
            cls.ids_by_name = {
                name: record.id for name, record in {
                    'calendar': cls.calendar,
                    'business_a': cls.business_a,
                    'business_b': cls.business_b,
                    'service_30_a': cls.service_30_a,
                    'service_60_a': cls.service_60_a,
                    'service_30_b': cls.service_30_b,
                    'staff_a1': cls.staff_a1,
                    'staff_a2': cls.staff_a2,
                    'staff_b1': cls.staff_b1,
                    'customer': cls.customer,
                }.items()
            }
            cr.commit()

    @classmethod
    def tearDownClass(cls):
        cls._cleanup_persisted_fixtures()
        super().tearDownClass()

    @classmethod
    def _cleanup_persisted_fixtures(cls):
        with db_connect(cls.dbname).cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            businesses = env['appointment.business'].browse([
                cls.ids_by_name['business_a'], cls.ids_by_name['business_b'],
            ])
            env['appointment.booking'].search([
                ('business_id', 'in', businesses.ids),
            ]).unlink()
            env['appointment.service'].browse([
                cls.ids_by_name['service_30_a'], cls.ids_by_name['service_60_a'],
                cls.ids_by_name['service_30_b'],
            ]).unlink()
            env['appointment.staff'].browse([
                cls.ids_by_name['staff_a1'], cls.ids_by_name['staff_a2'],
                cls.ids_by_name['staff_b1'],
            ]).unlink()
            businesses.unlink()
            env['resource.calendar'].browse(cls.ids_by_name['calendar']).unlink()
            env['res.partner'].browse(cls.ids_by_name['customer']).unlink()
            cr.commit()

    def tearDown(self):
        # These tests use committed independent transactions, so remove only
        # the test fixture bookings before TransactionCase rolls back its own
        # cursor and savepoint.
        with db_connect(self.dbname).cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            cr.execute("SET LOCAL lock_timeout = '5s'")
            idempotency_key = getattr(self, '_idempotency_key', None)
            if idempotency_key:
                # This is a committed row from the explicit concurrent test
                # fixture; remove only that test-owned request before its
                # booking so the model's ondelete=restrict is respected.
                cr.execute(
                    "DELETE FROM appointment_idempotency_request WHERE key = %s",
                    [idempotency_key])
            env['appointment.booking'].search([
                ('business_id', 'in', [self.ids_by_name['business_a'],
                                      self.ids_by_name['business_b']]),
            ]).unlink()
            cr.commit()
        super().tearDown()

    def test_simultaneous_same_key_replays_one_committed_booking(self):
        """Unique claim loser retries fresh and replays the winner's booking."""
        ids = self.ids_by_name
        self._idempotency_key = f"{self.marker}-same-key"
        local_date = self.local_date
        local_time = '10:00'
        customer_id = ids['customer']
        business_id = ids['business_a']
        service_id = ids['service_30_a']
        staff_id = ids['staff_a1']

        parent_cr = db_connect(self.dbname).cursor()
        parent_cr.execute("SET LOCAL lock_timeout = '10s'")
        parent_env = api.Environment(parent_cr, SUPERUSER_ID, {})
        service_layer = parent_env['appointment.booking.service']
        customer = parent_env['res.partner'].browse(customer_id)
        business = parent_env['appointment.business'].browse(business_id)
        service = parent_env['appointment.service'].browse(service_id)
        staff = parent_env['appointment.staff'].browse(staff_id)
        now = fields.Datetime.to_datetime(fields.Datetime.now())
        _canonical, fingerprint = service_layer._canonical_booking_request(
            customer, business, service, local_date, local_time, staff,
            'website', False, None)
        request, claimed, replay = service_layer._claim_idempotency(
            customer, self._idempotency_key, fingerprint, now)
        self.assertTrue(claimed)
        self.assertFalse(replay)

        child_script = f'''\
from datetime import date
from odoo.tools import config
config.parse_config([
    '--config=/dev/null',
    '--addons-path={ADDONS_PATH[0]},{ADDONS_PATH[1]}',
    '--data-dir={DATA_DIR}',
    '--db-filter=^{self.dbname}$', '-d', {self.dbname!r},
    '--db_host={self._db_host}', '--db_port={self._db_port!s}', '--db_user={self._db_user}',
    '--http-port=8091', '--workers=0',
])
from odoo import SUPERUSER_ID, api
from odoo.http.retrying import retrying
from odoo.modules.registry import Registry
with Registry({self.dbname!r}).cursor() as cr:
    cr.execute("SET LOCAL application_name = 'knk_idempotency_child'")
    cr.execute("SET LOCAL lock_timeout = '10s'")
    env = api.Environment(cr, SUPERUSER_ID, {{}})
    result = retrying(lambda: env['appointment.booking.service']._create_booking(
        env['res.partner'].browse({customer_id}),
        env['appointment.business'].browse({business_id}),
        env['appointment.service'].browse({service_id}),
        date(2027, 1, 4), {local_time!r},
        staff=env['appointment.staff'].browse({staff_id}),
        idempotency_context={self._idempotency_key!r}),
        env, close_on_commit=False)
    print('RESULT:BOOKING:%s' % result['booking_id'], flush=True)
'''
        child = subprocess.Popen(
            [PYTHON, '-c', child_script], cwd=ODOO_ROOT,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            deadline = time.monotonic() + 8
            blocked_on_unique = False
            while time.monotonic() < deadline and child.poll() is None:
                with db_connect(self.dbname).cursor() as monitor_cr:
                    monitor_cr.execute("""
                        SELECT 1 FROM pg_stat_activity
                        WHERE application_name = 'knk_idempotency_child'
                          AND state = 'active' AND wait_event_type = 'Lock'
                    """)
                    if monitor_cr.fetchone():
                        blocked_on_unique = True
                        break
                time.sleep(0.05)
            self.assertTrue(blocked_on_unique, 'duplicate request did not wait on unique claim')

            booking = parent_env['appointment.booking']._reserve_atomic(
                business, service, customer, local_date, local_time,
                staff=staff, now=self.now)
            booking_id = booking.id
            expected_start_datetime = booking.start_datetime
            request._complete_claim(
                booking, fields.Datetime.to_datetime(fields.Datetime.now()),
                token=request._INTERNAL_TOKEN)
            parent_cr.commit()
            child_result = self._child_result(child)
        except Exception:
            parent_cr.rollback()
            if child.poll() is None:
                child.kill()
            child.communicate()
            raise
        finally:
            parent_cr.close()

        self.assertEqual(child_result, f'RESULT:BOOKING:{booking_id}')
        with db_connect(self.dbname).cursor() as verify_cr:
            verify_env = api.Environment(verify_cr, SUPERUSER_ID, {})
            self.assertEqual(verify_env['appointment.idempotency.request'].search_count([
                ('key', '=', self._idempotency_key),
                ('customer_id', '=', customer_id),
            ]), 1)
            self.assertEqual(verify_env['appointment.booking'].search_count([
                ('business_id', '=', business_id),
                ('service_id', '=', service_id),
                ('customer_id', '=', customer_id),
                ('start_datetime', '=', expected_start_datetime),
            ]), 1)

    def _reserve(self, env, service_id, local_time, staff_id=None,
                 business_id=None):
        return env['appointment.booking']._reserve_atomic(
            business_id or self.ids_by_name['business_a'], service_id,
            self.ids_by_name['customer'], self.local_date, local_time,
            staff=staff_id, now=self.now,
        )

    def _start_child(self, service_id, local_time, staff_id=None,
                     business_id=None, reschedule_id=None,
                     lock_staff_ids=None):
        """Start a separate Odoo process for a genuinely independent transaction."""
        call = (f"env['appointment.availability']._lock_staff_rows({lock_staff_ids!r})"
                if lock_staff_ids is not None else
                f"env['appointment.booking'].browse({reschedule_id})."
                f"_reschedule_atomic(date(2027, 1, 4), {local_time!r}, "
                f"staff={staff_id!r}, now=now)"
                if reschedule_id else
                "env['appointment.booking']._reserve_atomic("
                f"{(business_id or self.ids_by_name['business_a'])}, "
                f"{service_id}, {self.ids_by_name['customer']}, "
                f"date(2027, 1, 4), {local_time!r}, staff={staff_id!r}, now=now)"
        )
        print_result = (
            "print('RESULT:LOCK', flush=True)"
            if lock_staff_ids is not None else
            "print('RESULT:BOOKING:%s:%s' % (record.id, record.staff_id.id), flush=True)"
        )
        script = f'''\
from datetime import UTC, date, datetime
from odoo.tools import config
config.parse_config([
    '--config=/dev/null', '--addons-path={ADDONS_PATH[0]},{ADDONS_PATH[1]}',
    '--data-dir={DATA_DIR}', '--db_host={self._db_host}', '--db_port={self._db_port!s}',
    '--db_user={self._db_user}', '--http-port=8091', '--workers=0',
])
from odoo import SUPERUSER_ID, api
from odoo.exceptions import ValidationError
from odoo.http.retrying import retrying
from odoo.modules.registry import Registry
from datetime import UTC, date, datetime
now = datetime(2026, 12, 20, tzinfo=UTC)
with Registry({self.dbname!r}).cursor() as cr:
    cr.execute("SET LOCAL application_name = 'knk_concurrency_child'")
    cr.execute("SET LOCAL lock_timeout = '10s'")
    env = api.Environment(cr, SUPERUSER_ID, {{}})
    try:
        record = retrying(lambda: {call}, env, close_on_commit=False)
        {print_result}
    except ValidationError:
        cr.rollback()
        print('RESULT:CONFLICT', flush=True)
'''
        return subprocess.Popen(
            [PYTHON, '-c', script], cwd=ODOO_ROOT,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )

    def _await_child_lock(self, process, timeout=8):
        """Wait until the child is demonstrably blocked on PostgreSQL row lock."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if process.poll() is not None:
                return False
            with db_connect(self.dbname).cursor() as cr:
                cr.execute("""
                    SELECT 1 FROM pg_stat_activity
                    WHERE application_name = 'knk_concurrency_child'
                      AND state = 'active' AND wait_event_type = 'Lock'
                """)
                if cr.fetchone():
                    return True
            time.sleep(0.05)
        return False

    def _child_result(self, process, timeout=20):
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            stdout, stderr = process.communicate()
            self.fail(f"Concurrency child exceeded {timeout}s: {stderr[-2000:]}")
        self.assertEqual(process.returncode, 0, stderr[-3000:])
        result_lines = [line for line in stdout.splitlines()
                        if line.startswith('RESULT:')]
        self.assertTrue(result_lines, stderr[-3000:] or stdout[-1000:])
        return result_lines[-1]

    def _parent_reservation(self, service_id, local_time, staff_id=None,
                            business_id=None):
        """Create inside a separate uncommitted transaction for lock handoff tests."""
        cr = db_connect(self.dbname).cursor()
        try:
            cr.execute("SET LOCAL lock_timeout = '10s'")
            env = api.Environment(cr, SUPERUSER_ID, {})
            record = self._reserve(env, service_id, local_time, staff_id,
                                   business_id=business_id)
            return cr, record
        except Exception:
            cr.rollback()
            cr.close()
            raise

    def test_concurrent_mark_as_paid_preserves_original_audit(self):
        """A concurrent Mark as Paid waits on the row lock and becomes an
        idempotent repeat: it must not overwrite payment status or audit."""
        ids = self.ids_by_name
        with db_connect(self.dbname).cursor() as setup_cr:
            setup_env = api.Environment(setup_cr, SUPERUSER_ID, {})
            booking = setup_env['appointment.booking'].create({
                'business_id': ids['business_a'],
                'service_id': ids['service_30_a'],
                'staff_id': ids['staff_a1'],
                'customer_id': ids['customer'],
                'start_datetime': '2027-01-04 10:00:00',
                'end_datetime': '2027-01-04 10:30:00',
            })
            setup_cr.execute("""
                UPDATE appointment_booking
                   SET booking_status = 'completed',
                       payment_option = 'pay_at_business',
                       payment_status = 'unpaid'
                 WHERE id = %s
            """, [booking.id])
            booking_id = booking.id
            setup_cr.commit()

        parent_cr = db_connect(self.dbname).cursor()
        parent_cr.execute("SET LOCAL lock_timeout = '10s'")
        parent_env = api.Environment(parent_cr, SUPERUSER_ID, {})
        parent_booking = parent_env['appointment.booking'].browse(booking_id)
        parent_booking._mark_as_paid()
        expected_at = parent_booking.paid_confirmed_at
        expected_by_id = parent_booking.paid_confirmed_by_id.id

        script = f'''\
from odoo.tools import config
config.parse_config([
    '--config=/dev/null', '--addons-path={ADDONS_PATH[0]},{ADDONS_PATH[1]}',
    '--data-dir={DATA_DIR}', '--db_host={self._db_host}',
    '--db_port={self._db_port!s}', '--db_user={self._db_user}',
    '--http-port=8091', '--workers=0',
])
from odoo import SUPERUSER_ID, api
from odoo.http.retrying import retrying
from odoo.modules.registry import Registry
with Registry({self.dbname!r}).cursor() as cr:
    cr.execute("SET LOCAL application_name = 'knk_mark_paid_child'")
    cr.execute("SET LOCAL lock_timeout = '10s'")
    env = api.Environment(cr, SUPERUSER_ID, {{}})
    retrying(
        lambda: env['appointment.booking'].browse({booking_id})._mark_as_paid(),
        env, close_on_commit=False)
    print('RESULT:PAID', flush=True)
'''
        child = subprocess.Popen(
            [PYTHON, '-c', script], cwd=ODOO_ROOT,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            deadline = time.monotonic() + 10
            blocked_on_lock = False
            while time.monotonic() < deadline and child.poll() is None:
                with db_connect(self.dbname).cursor() as monitor_cr:
                    monitor_cr.execute("""
                        SELECT 1 FROM pg_stat_activity
                        WHERE application_name = 'knk_mark_paid_child'
                          AND state = 'active' AND wait_event_type = 'Lock'
                    """)
                    if monitor_cr.fetchone():
                        blocked_on_lock = True
                        break
                time.sleep(0.05)
            self.assertTrue(
                blocked_on_lock,
                'Mark as Paid child did not wait on the booking row lock')
            parent_cr.commit()
            child_result = self._child_result(child)
        except Exception:
            parent_cr.rollback()
            if child.poll() is None:
                child.kill()
            child.communicate()
            raise
        finally:
            parent_cr.close()

        self.assertEqual(child_result, 'RESULT:PAID')
        with db_connect(self.dbname).cursor() as verify_cr:
            verify_env = api.Environment(verify_cr, SUPERUSER_ID, {})
            verified = verify_env['appointment.booking'].browse(booking_id)
            self.assertEqual(verified.payment_status, 'paid')
            self.assertEqual(verified.booking_status, 'completed')
            self.assertEqual(verified.paid_confirmed_at, expected_at)
            self.assertEqual(verified.paid_confirmed_by_id.id, expected_by_id)
            notes = verify_env['mail.message'].search_count([
                ('model', '=', 'appointment.booking'),
                ('res_id', '=', booking_id),
                ('body', 'ilike', 'Mark as Paid'),
            ])
            self.assertEqual(notes, 1)

    def test_same_staff_same_slot_only_one_reservation_succeeds(self):
        staff_id = self.ids_by_name['staff_a1']
        service_id = self.ids_by_name['service_30_a']
        cr, _record = self._parent_reservation(service_id, '10:00', staff_id)
        child = self._start_child(service_id, '10:00', staff_id)
        try:
            self.assertTrue(self._await_child_lock(child))
            cr.commit()
            self.assertTrue(self._child_result(child).startswith('RESULT:CONFLICT'))
            with db_connect(self.dbname).cursor() as verify_cr:
                verify_env = api.Environment(verify_cr, SUPERUSER_ID, {})
                bookings = verify_env['appointment.booking'].search([
                    ('staff_id', '=', staff_id),
                    ('start_datetime', '=', '2027-01-04 10:00:00'),
                ])
                self.assertEqual(len(bookings), 1)
        finally:
            if not cr.closed:
                cr.rollback()
                cr.close()

    def test_partially_overlapping_slots_only_one_succeeds(self):
        staff_id = self.ids_by_name['staff_a1']
        service_id = self.ids_by_name['service_60_a']
        cr, _record = self._parent_reservation(service_id, '10:00', staff_id)
        child = self._start_child(service_id, '10:30', staff_id)
        try:
            self.assertTrue(self._await_child_lock(child))
            cr.commit()
            self.assertTrue(self._child_result(child).startswith('RESULT:CONFLICT'))
            with db_connect(self.dbname).cursor() as verify_cr:
                verify_env = api.Environment(verify_cr, SUPERUSER_ID, {})
                bookings = verify_env['appointment.booking'].search([
                    ('staff_id', '=', staff_id),
                    ('start_datetime', 'in', [
                        '2027-01-04 10:00:00', '2027-01-04 10:30:00',
                    ]),
                ])
                self.assertEqual(len(bookings), 1)
        finally:
            if not cr.closed:
                cr.rollback()
                cr.close()

    def test_different_staff_same_time_both_succeed(self):
        service_id = self.ids_by_name['service_30_a']
        first_id = self.ids_by_name['staff_a1']
        second_id = self.ids_by_name['staff_a2']
        cr, first = self._parent_reservation(service_id, '10:00', first_id)
        child = self._start_child(service_id, '10:00', second_id)
        try:
            child_result = self._child_result(child)
            self.assertTrue(child_result.startswith('RESULT:BOOKING:'))
            cr.commit()
        finally:
            if not cr.closed:
                cr.rollback()
                cr.close()
        child_id = int(child_result.split(':')[2])
        with db_connect(self.dbname).cursor() as verify_cr:
            verify_env = api.Environment(verify_cr, SUPERUSER_ID, {})
            bookings = verify_env['appointment.booking'].browse(
                [first.id, child_id]).exists()
            self.assertEqual(len(bookings), 2)
            self.assertEqual(set(bookings.mapped('staff_id').ids),
                             {first_id, second_id})

    def test_any_staff_rechecks_and_uses_least_loaded_staff(self):
        service_id = self.ids_by_name['service_30_a']
        cr, first = self._parent_reservation(service_id, '10:00')
        first_id = first.id
        first_staff_id = first.staff_id.id
        child = self._start_child(service_id, '10:00')
        try:
            self.assertTrue(self._await_child_lock(child))
            cr.commit()
            child_result = self._child_result(child)
            self.assertTrue(child_result.startswith('RESULT:BOOKING:'), child_result)
        finally:
            if not cr.closed:
                cr.rollback()
                cr.close()
        second_id = int(child_result.split(':')[2])
        second_staff_id = int(child_result.split(':')[3])
        with db_connect(self.dbname).cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            bookings = env['appointment.booking'].browse([first_id, second_id])
            self.assertEqual(len(bookings.exists()), 2)
            lowest_id = min(self.ids_by_name['staff_a1'],
                            self.ids_by_name['staff_a2'])
            self.assertEqual(first_staff_id, lowest_id)
            self.assertNotEqual(second_staff_id, first_staff_id)
            self.assertEqual(set(bookings.mapped('staff_id').ids),
                             {first_staff_id, second_staff_id})
            self.assertEqual(set(bookings.mapped('booking_status')),
                             {'pending_confirmation'})

    def test_rollback_releases_staff_lock_and_removes_booking(self):
        cr = db_connect(self.dbname).cursor()
        try:
            env = api.Environment(cr, SUPERUSER_ID, {})
            created = self._reserve(
                env, self.ids_by_name['service_30_a'], '10:00',
                self.ids_by_name['staff_a1'])
            rolled_back_id = created.id
            child = self._start_child(
                self.ids_by_name['service_30_a'], '10:00',
                self.ids_by_name['staff_a1'])
            self.assertTrue(self._await_child_lock(child))
            cr.rollback()
            child_result = self._child_result(child)
            self.assertTrue(child_result.startswith('RESULT:BOOKING:'))
        finally:
            cr.close()
        with db_connect(self.dbname).cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            self.assertFalse(env['appointment.booking'].browse(rolled_back_id).exists())
            child_id = int(child_result.split(':')[2])
            self.assertTrue(env['appointment.booking'].browse(child_id).exists())

    def test_reschedule_races_with_reservation_without_losing_original(self):
        existing_id = self._child_result(self._start_child(
            self.ids_by_name['service_30_a'], '09:00',
            self.ids_by_name['staff_a1']))
        existing_id = int(existing_id.split(':')[2])
        staff_id = self.ids_by_name['staff_a1']
        cr = db_connect(self.dbname).cursor()
        env = api.Environment(cr, SUPERUSER_ID, {})
        rescheduled = env['appointment.booking'].browse(existing_id)._reschedule_atomic(
            self.local_date, '10:00', staff=staff_id, now=self.now)
        child = self._start_child(
            self.ids_by_name['service_30_a'], '10:00', staff_id)
        try:
            self.assertTrue(self._await_child_lock(child))
            cr.commit()
            self.assertTrue(self._child_result(child).startswith('RESULT:CONFLICT'))
        finally:
            if not cr.closed:
                cr.rollback()
                cr.close()
        with db_connect(self.dbname).cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            original = env['appointment.booking'].browse(existing_id)
            self.assertTrue(original.exists())
            target_bookings = env['appointment.booking'].search([
                ('staff_id', '=', staff_id),
                ('start_datetime', '=', '2027-01-04 10:00:00'),
            ])
            self.assertEqual(len(target_bookings), 1)
            self.assertEqual(original.start_datetime,
                             datetime(2027, 1, 4, 10, 0))

    def test_separate_businesses_do_not_conflict_or_cross_select(self):
        cr, first = self._parent_reservation(
            self.ids_by_name['service_30_a'], '10:00',
            self.ids_by_name['staff_a1'])
        child = self._start_child(
            self.ids_by_name['service_30_b'], '10:00',
            self.ids_by_name['staff_b1'],
            business_id=self.ids_by_name['business_b'])
        try:
            child_result = self._child_result(child)
            self.assertTrue(child_result.startswith('RESULT:BOOKING:'))
            cr.commit()
        finally:
            if not cr.closed:
                cr.rollback()
                cr.close()
        child_id = int(child_result.split(':')[2])
        with db_connect(self.dbname).cursor() as verify_cr:
            verify_env = api.Environment(verify_cr, SUPERUSER_ID, {})
            parent_booking = verify_env['appointment.booking'].browse(first.id)
            self.assertTrue(parent_booking.exists())
            self.assertEqual(parent_booking.business_id.id,
                             self.ids_by_name['business_a'])
            booking = verify_env['appointment.booking'].browse(child_id)
            self.assertTrue(booking.exists())
            self.assertEqual(booking.business_id.id,
                             self.ids_by_name['business_b'])
            self.assertEqual(booking.staff_id.id,
                             self.ids_by_name['staff_b1'])

    def test_opposite_multi_staff_inputs_use_deterministic_lock_order(self):
        staff_ids = [self.ids_by_name['staff_a1'],
                     self.ids_by_name['staff_a2']]
        cr = db_connect(self.dbname).cursor()
        try:
            env = api.Environment(cr, SUPERUSER_ID, {})
            env['appointment.availability']._lock_staff_rows(
                list(reversed(staff_ids)))
            child = self._start_child(
                None, None, lock_staff_ids=staff_ids)
            self.assertTrue(self._await_child_lock(child))
            cr.commit()
            self.assertEqual(self._child_result(child), 'RESULT:LOCK')
        finally:
            if not cr.closed:
                cr.rollback()
                cr.close()

    def test_failed_reschedule_preserves_original_booking(self):
        service_id = self.ids_by_name['service_30_a']
        staff_id = self.ids_by_name['staff_a1']
        existing_id = int(self._child_result(self._start_child(
            service_id, '09:00', staff_id)).split(':')[2])
        self._child_result(self._start_child(service_id, '10:00', staff_id))
        cr = db_connect(self.dbname).cursor()
        try:
            env = api.Environment(cr, SUPERUSER_ID, {})
            existing = env['appointment.booking'].browse(existing_id)
            with self.assertRaises(ValidationError):
                existing._reschedule_atomic(
                    self.local_date, '10:00', staff=staff_id, now=self.now)
            cr.rollback()
        finally:
            cr.close()
        with db_connect(self.dbname).cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            existing = env['appointment.booking'].browse(existing_id)
            self.assertEqual(existing.start_datetime, datetime(2027, 1, 4, 9, 0))
