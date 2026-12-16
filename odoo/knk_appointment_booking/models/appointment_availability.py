# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Availability engine and slot generation (PRD §4.9).

Slot-query methods are deliberately **read-only** with respect to bookings:
they compute which appointment slots a business/service/staff combination
can offer for a given business-local date. The model also provides the
private staff-row lock used by the booking model's atomic reservation and
rescheduling methods; those methods revalidate availability after locking.

Working hours are taken from the existing Odoo ``resource.calendar``
model (attendance lines, leaves) — no duplicate schedule model is
introduced. The business timezone is authoritative for every customer
facing date/label; all interval arithmetic is performed on timezone-aware
UTC datetimes and stored/queried ORM datetimes are naive UTC.
"""

from collections import defaultdict
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.tools.intervals import Intervals

# Booking statuses that never occupy a staff member's time. Everything
# else blocks availability (fail closed for unknown/future statuses).
NON_BLOCKING_BOOKING_STATUSES = frozenset({
    'draft',
    'cancelled',
    'rejected',
    'no_show',
})


class AppointmentAvailability(models.AbstractModel):
    """Stateless availability calculation service."""

    _name = 'appointment.availability'
    _description = 'Appointment Availability Engine'

    #: Booking statuses that must be considered free.
    NON_BLOCKING_STATUSES = NON_BLOCKING_BOOKING_STATUSES
    #: Guard against unbounded date-range requests.
    MAX_RANGE_DAYS = 366

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    @api.model
    def get_available_slots(self, business, service, local_date, staff=None,
                            exclude_booking=None, now=None):
        """Return the available slots for one business-local date.

        :param business: ``appointment.business`` record or id.
        :param service: ``appointment.service`` record or id.
        :param local_date: ``datetime.date``/string in the business timezone.
        :param staff: optional ``appointment.staff`` record or id. When
            omitted, Any Staff availability is returned (one slot per UTC
            start, assigned to the deterministic least-loaded staff member).
        :param exclude_booking: optional booking record/id to ignore while
            validating a reschedule for that same record.
        :param now: optional naive/aware UTC datetime used as "now"
            (injectable for tests; defaults to ``fields.Datetime.now()``).
        :return: list of dicts with aware UTC ``start``/``end`` datetimes,
            business-local ``local_start``/``local_end`` labels and the
            selected ``staff`` record. Only available slots are returned.
        """
        business = self._coerce_business(business)
        service = self._coerce_service(service)
        staff = self._coerce_staff(staff)
        local_date = fields.Date.to_date(local_date)
        if not business or not service or not local_date:
            return []

        business.check_access('read')
        service.check_access('read')

        tz, _tz_name = self._get_timezone(business)
        now_utc = self._as_utc(now)
        reason = self._check_configuration(business, service)
        if reason:
            return []
        reason = self._check_date(business, local_date, tz, now_utc)
        if reason:
            return []

        candidates = self._resolve_candidates(business, service, staff)
        if not candidates:
            return []

        prefetch = self._prepare_prefetch(
            business, service, candidates, local_date, local_date, now_utc,
            self._booking_id(exclude_booking))
        return self._assemble_day_slots(
            prefetch, business, service, candidates, local_date, tz, now_utc,
            bool(staff))

    @api.model
    def get_available_dates(self, business, service, from_date=None,
                            to_date=None, staff=None, now=None):
        """Return availability flags for every date in the clamped window.

        The window defaults to ``today .. today + advance_booking_limit``
        (inclusive) in the business timezone and is always clamped to that
        horizon. Attendance lines, leaves and blocking bookings are fetched
        once for the whole window, avoiding one query set per day.
        """
        business = self._coerce_business(business)
        service = self._coerce_service(service)
        staff = self._coerce_staff(staff)
        if not business or not service:
            return []

        business.check_access('read')
        service.check_access('read')

        tz, _tz_name = self._get_timezone(business)
        now_utc = self._as_utc(now)
        if self._check_configuration(business, service):
            return []

        today = now_utc.astimezone(tz).date()
        limit = max(0, business.advance_booking_limit or 0)
        horizon_end = today + timedelta(days=limit)

        first = fields.Date.to_date(from_date) if from_date else today
        last = fields.Date.to_date(to_date) if to_date else horizon_end
        first = max(first, today)
        last = min(last, horizon_end)
        if first > last:
            return []
        if (last - first).days >= self.MAX_RANGE_DAYS:
            last = first + timedelta(days=self.MAX_RANGE_DAYS - 1)

        candidates = self._resolve_candidates(business, service, staff)
        empty = [
            {'date': first + timedelta(days=offset), 'available': False}
            for offset in range((last - first).days + 1)
        ]
        if not candidates:
            return empty

        prefetch = self._prepare_prefetch(
            business, service, candidates, first, last, now_utc)
        result = []
        for offset in range((last - first).days + 1):
            local_date = first + timedelta(days=offset)
            slots = self._assemble_day_slots(
                prefetch, business, service, candidates, local_date, tz,
                now_utc, bool(staff))
            result.append({
                'date': local_date,
                'available': bool(slots),
            })
        return result

    @api.model
    def validate_slot(self, business, service, local_date, start_time,
                      staff=None, exclude_booking=None, now=None):
        """Validate a selected local time without raising on eligibility.

        Returns a dict ``{available, reason, timezone, staff, slot}``.
        Malformed/nonexistent local times and unavailable slots are normal
        outcomes (``available: False``), not exceptions. This mirrors API
        §5.3 where availability validation is a query, not a booking.
        """
        business = self._coerce_business(business)
        service = self._coerce_service(service)
        staff = self._coerce_staff(staff)
        local_date = fields.Date.to_date(local_date)
        tz, tz_name = self._get_timezone(business) if business else (
            ZoneInfo('UTC'), 'UTC')
        result = {
            'available': False,
            'reason': None,
            'timezone': tz_name,
            'staff': self.env['appointment.staff'],
            'slot': None,
        }
        if not business or not service or not local_date:
            result['reason'] = 'VALIDATION_ERROR'
            return result

        business.check_access('read')
        service.check_access('read')

        now_utc = self._as_utc(now)
        reason = self._check_configuration(business, service)
        if reason:
            result['reason'] = reason
            return result
        reason = self._check_date(business, local_date, tz, now_utc)
        if reason:
            result['reason'] = reason
            return result

        try:
            local_time = self._parse_time(start_time)
        except (TypeError, ValueError):
            result['reason'] = 'INVALID_LOCAL_TIME'
            return result

        naive_local = datetime.combine(local_date, local_time)
        localized = naive_local.replace(tzinfo=tz, fold=0)
        roundtrip = localized.astimezone(UTC).astimezone(tz)
        if roundtrip.replace(tzinfo=None) != naive_local:
            # Nonexistent local time (spring-forward gap).
            result['reason'] = 'INVALID_LOCAL_TIME'
            return result
        requested_start = localized.astimezone(UTC)

        slots = self.get_available_slots(
            business, service, local_date, staff=staff,
            exclude_booking=exclude_booking, now=now_utc)
        for slot in slots:
            if slot['start'] == requested_start:
                result.update({
                    'available': True,
                    'reason': None,
                    'staff': slot['staff'],
                    'slot': slot,
                })
                return result
        result['reason'] = 'SLOT_UNAVAILABLE'
        return result

    @api.model
    def select_staff_for_slot(self, business, service, local_date, start_time,
                              exclude_booking=None, now=None):
        """Return the deterministic staff member for an Any Staff slot.

        The slot must already be available; an empty ``appointment.staff``
        recordset is returned otherwise.
        """
        result = self.validate_slot(
            business, service, local_date, start_time, staff=None,
            exclude_booking=exclude_booking, now=now)
        if result.get('available'):
            return result['staff']
        return self.env['appointment.staff']

    @api.model
    def _lock_staff_rows(self, staff_ids):
        """Serialize booking attempts for staff in a stable global order.

        Odoo 20 runs PostgreSQL transactions at REPEATABLE READ. A plain
        ``SELECT FOR UPDATE`` does not make a transaction that waited on an
        unchanged row see bookings committed after its snapshot. Therefore
        each acquired staff row is also updated to its existing write_date.
        This is a semantic no-op, but creates a PostgreSQL row version: a
        waiter with a stale snapshot receives the normal serialization
        failure, which Odoo's request retry layer safely retries from a new
        transaction snapshot.

        All statements are parameterized. Lock acquisition itself is ordered
        by ascending staff ID, including for Any Staff and reschedule calls.
        """
        ordered_ids = sorted({
            int(staff_id) for staff_id in staff_ids if staff_id
        })
        if not ordered_ids:
            return
        Staff = self.env['appointment.staff']
        Staff.flush_model(['write_date'])
        self.env.cr.execute(
            "SELECT id FROM appointment_staff "
            "WHERE id = ANY(%s) ORDER BY id FOR UPDATE",
            [ordered_ids],
        )
        locked_ids = [row[0] for row in self.env.cr.fetchall()]
        if locked_ids != ordered_ids:
            raise ValidationError(_(
                "An eligible staff member is no longer available."))
        # See the REPEATABLE READ explanation above. No user-visible staff
        # field changes; the update only advances PostgreSQL's row version.
        self.env.cr.execute(
            "UPDATE appointment_staff SET write_date = write_date "
            "WHERE id = ANY(%s)",
            [ordered_ids],
        )
        Staff.invalidate_model(['write_date'])

    # ------------------------------------------------------------------
    # Status matrix
    # ------------------------------------------------------------------
    @staticmethod
    def _status_blocks(status, hold_expires_at, now_naive):
        """Whether a booking status occupies its staff slot (fail closed).

        ``pending_confirmation`` and ``pending_payment`` with an expired hold
        are released; a pending booking without a hold blocks until a manager
        acts. Payment status is never consulted here (booking status + hold
        expiry are authoritative). ``pending_payment`` blocks availability
        while its hold is valid and stops blocking at expiry (PRD §9.6).
        """
        if status in NON_BLOCKING_BOOKING_STATUSES:
            return False
        if status in ('pending_confirmation', 'pending_payment') \
                and hold_expires_at and hold_expires_at <= now_naive:
            return False
        return True

    # ------------------------------------------------------------------
    # Access / coercion helpers
    # ------------------------------------------------------------------
    @api.model
    def _coerce_business(self, business):
        if isinstance(business, int):
            return self.env['appointment.business'].browse(business)
        return business or self.env['appointment.business']

    @api.model
    def _coerce_service(self, service):
        if isinstance(service, int):
            return self.env['appointment.service'].browse(service)
        return service or self.env['appointment.service']

    @api.model
    def _coerce_staff(self, staff):
        if isinstance(staff, int):
            return self.env['appointment.staff'].browse(staff)
        return staff or self.env['appointment.staff']

    @staticmethod
    def _booking_id(exclude_booking):
        if not exclude_booking:
            return None
        if hasattr(exclude_booking, 'id'):
            return exclude_booking.id or None
        if isinstance(exclude_booking, int):
            return exclude_booking or None
        return None

    @staticmethod
    def _as_utc(value):
        """Normalize an optional datetime to an aware UTC datetime."""
        if value is None:
            value = fields.Datetime.now()
        elif isinstance(value, str):
            value = fields.Datetime.to_datetime(value)
        if not isinstance(value, datetime):
            value = fields.Datetime.to_datetime(value)
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    @staticmethod
    def _naive_utc(value):
        return value.replace(tzinfo=None)

    @staticmethod
    def _as_aware_utc(value):
        """Convert an ORM naive-UTC datetime to aware UTC."""
        if not value:
            return value
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    @api.model
    def _get_timezone(self, business):
        name = (business.timezone if business else False) or 'UTC'
        try:
            return ZoneInfo(name), name
        except (KeyError, ValueError):
            return ZoneInfo('UTC'), 'UTC'

    @staticmethod
    def _parse_time(value):
        """Parse ``"09:00"``/``"09:00:00"``/``time`` into ``datetime.time``."""
        if isinstance(value, time):
            return value
        if isinstance(value, datetime):
            return value.time()
        text = str(value).strip()
        parts = text.split(':')
        if len(parts) < 2:
            raise ValueError("Invalid time value: %r" % (value,))
        hour = int(parts[0])
        minute = int(parts[1])
        second = int(parts[2]) if len(parts) > 2 and parts[2] else 0
        return time(hour, minute, second)

    # ------------------------------------------------------------------
    # Configuration / date gating
    # ------------------------------------------------------------------
    @api.model
    def _check_configuration(self, business, service):
        """Return a machine reason when the configuration cannot offer slots."""
        if not business or not business.exists() or not business.active:
            return 'BUSINESS_UNAVAILABLE'
        if not business.booking_enabled:
            return 'BOOKING_DISABLED'
        if not service or not service.exists() or not service.active:
            return 'SERVICE_UNAVAILABLE'
        if not service.booking_enabled:
            return 'SERVICE_BOOKING_DISABLED'
        if service.business_id != business:
            return 'SERVICE_NOT_IN_BUSINESS'
        if (service.duration or 0) <= 0:
            return 'INVALID_DURATION'
        if (service.slot_interval or 0) < 0:
            return 'INVALID_SLOT_INTERVAL'
        if business.currency_id and service.currency_id \
                and service.currency_id != business.currency_id:
            return 'CURRENCY_MISMATCH'
        return None

    @api.model
    def _check_date(self, business, local_date, tz, now_utc):
        today = now_utc.astimezone(tz).date()
        if local_date < today:
            return 'PAST_DATE'
        limit = max(0, business.advance_booking_limit or 0)
        if local_date > today + timedelta(days=limit):
            return 'OUT_OF_HORIZON'
        return None

    # ------------------------------------------------------------------
    # Staff / calendar resolution
    # ------------------------------------------------------------------
    @api.model
    def _resolve_candidates(self, business, service, staff=None):
        """Eligible staff generating slots (assigned, active, bookable)."""
        eligible = service.staff_ids.filtered(
            lambda member: member.active
            and member.booking_enabled
            and member.business_id == business)
        if staff:
            return staff if staff in eligible else self.env['appointment.staff']
        return eligible

    @api.model
    def _resolve_calendar(self, business, staff):
        """Return the staff calendar or an empty recordset (fail closed).

        Staff schedule is authoritative; the business schedule is the
        fallback. Flexible/undefined calendars and cross-company calendars
        are rejected because they cannot produce reliable published hours.
        """
        calendar = staff.working_schedule_id or business.working_schedule_id
        if not calendar or not calendar.active:
            return self.env['resource.calendar']
        if calendar.calendar_type == 'undefined':
            return self.env['resource.calendar']
        if calendar.company_id and business.company_id \
                and calendar.company_id != business.company_id:
            return self.env['resource.calendar']
        if staff.company_id and business.company_id \
                and staff.company_id != business.company_id:
            return self.env['resource.calendar']
        return calendar

    # ------------------------------------------------------------------
    # Prefetch (attendance, leaves, blocking bookings)
    # ------------------------------------------------------------------
    @api.model
    def _prepare_prefetch(self, business, service, candidates, first_date,
                          last_date, now_utc, exclude_booking_id=None):
        """Fetch all interval sources for a date range in bounded queries."""
        tz, _tz_name = self._get_timezone(business)
        range_start_local, range_end_local = self._range_bounds(
            first_date, last_date, tz)
        range_start_utc = range_start_local.astimezone(UTC)
        range_end_utc = range_end_local.astimezone(UTC)

        calendars = {}
        for candidate in candidates:
            calendar = self._resolve_calendar(business, candidate)
            if calendar:
                calendars[candidate.id] = calendar

        # Attendance: one batch call per distinct calendar.
        attendance = {}
        for calendar in set(calendars.values()):
            intervals = calendar._attendance_intervals_batch(
                range_start_local, range_end_local)[False]
            attendance[calendar.id] = [
                (start.astimezone(UTC), stop.astimezone(UTC), attendance_rec)
                for start, stop, attendance_rec in intervals
            ]

        leaves = self._search_leaves(
            business, candidates, set(calendars.values()),
            range_start_utc, range_end_utc)
        blocks = self._search_blocks(
            business, candidates, range_start_utc, range_end_utc,
            now_utc, exclude_booking_id)

        return {
            'calendars': calendars,
            'attendance': attendance,
            'leaves': leaves,
            'blocks': blocks,
            'now': now_utc,
        }

    @api.model
    def _search_leaves(self, business, candidates, calendars,
                       range_start_utc, range_end_utc):
        """Fetch applicable absences for the candidates.

        The search is elevated (``sudo``) *narrowly* because the core leave
        ACL is user-based, not business-based: a business manager may not be
        allowed to read a leave of a staff resource linked to another user.
        The domain is fully constrained to the resolved staff resources,
        their calendars, the business company and the requested window; only
        derived slot times are returned, never leave records. The caller has
        already been checked for read access to the business/service.
        """
        resource_ids = sorted({
            candidate.resource_id.id for candidate in candidates
            if candidate.resource_id
        })
        calendar_ids = sorted({calendar.id for calendar in calendars})
        company_ids = [business.company_id.id, False]

        domain = [
            ('count_as', '=', 'absence'),
            ('date_from', '<=', self._naive_utc(range_end_utc)),
            ('date_to', '>=', self._naive_utc(range_start_utc)),
            ('company_id', 'in', company_ids),
            '|', '|',
            '&', ('resource_id', '!=', False),
                 ('resource_id', 'in', resource_ids),
            '&', ('resource_id', '=', False),
                 ('calendar_id', 'in', calendar_ids),
            '&', ('resource_id', '=', False),
                 ('calendar_id', '=', False),
        ]
        return self.env['resource.calendar.leaves'].sudo().search(domain)

    @api.model
    def _search_blocks(self, business, candidates, range_start_utc,
                       range_end_utc, now_utc, exclude_booking_id=None):
        """Return ``{staff_id: [(padded_start, padded_end, booking)]}``.

        The search is elevated (``sudo``) narrowly and constrained to the
        business and its candidate staff, so no cross-business booking can
        leak. Only derived blocking intervals are used; no booking field is
        exposed by the availability API.
        """
        now_naive = self._naive_utc(now_utc)
        booking_domain = [
            ('business_id', '=', business.id),
            ('staff_id', 'in', candidates.ids),
            ('booking_status', 'not in', list(NON_BLOCKING_BOOKING_STATUSES)),
        ]
        if exclude_booking_id:
            booking_domain.append(('id', '!=', exclude_booking_id))

        Booking = self.env['appointment.booking'].sudo()
        # Search bounds must include bookings whose *buffered* interval
        # reaches the requested range even when their raw appointment does
        # not. Aggregate over the relevant business/staff population (not
        # the requested time window) to get conservative bounds; snapshots
        # can differ for every booking. Expired pending holds may enlarge the
        # bounds, which is harmless, and are still filtered below by status.
        buffer_bounds = Booking._read_group(
            booking_domain,
            aggregates=[
                'buffer_before_snapshot:max',
                'buffer_after_snapshot:max',
            ],
        )
        max_before, max_after = buffer_bounds[0] if buffer_bounds else (0, 0)
        max_before = max(0, max_before or 0)
        max_after = max(0, max_after or 0)

        # For [start - before, end + after), overlap with the requested
        # [range_start, range_end) is possible only when raw start is before
        # range_end + max_before and raw end is after range_start - max_after.
        # The per-booking buffered interval check below remains authoritative.
        search_domain = booking_domain + [
            ('start_datetime', '<', self._naive_utc(
                range_end_utc + timedelta(minutes=max_before))),
            ('end_datetime', '>', self._naive_utc(
                range_start_utc - timedelta(minutes=max_after))),
        ]
        bookings = Booking.search(search_domain)

        blocks = defaultdict(list)
        for booking in bookings:
            if not self._status_blocks(
                    booking.booking_status, booking.hold_expires_at, now_naive):
                continue
            start = self._as_aware_utc(booking.start_datetime)
            end = self._as_aware_utc(booking.end_datetime)
            if not start or not end:
                continue
            before = timedelta(
                minutes=max(0, booking.buffer_before_snapshot or 0))
            after = timedelta(
                minutes=max(0, booking.buffer_after_snapshot or 0))
            blocks[booking.staff_id.id].append(
                (start - before, end + after, booking))
        return blocks

    # ------------------------------------------------------------------
    # Slot assembly
    # ------------------------------------------------------------------
    @api.model
    def _assemble_day_slots(self, prefetch, business, service, candidates,
                            local_date, tz, now_utc, specific_staff):
        """Generate and combine one day's slots for all candidates."""
        day_start_utc, day_end_utc = self._day_bounds(local_date, tz)
        duration = timedelta(minutes=service.duration)
        interval = timedelta(minutes=service.slot_interval or service.duration)
        buffer_before, buffer_after = service._effective_buffers(business)
        before = timedelta(minutes=max(0, buffer_before))
        after = timedelta(minutes=max(0, buffer_after))
        notice = now_utc + timedelta(
            minutes=max(0, business.minimum_booking_notice or 0))

        per_staff = []
        loads = {}
        for candidate in candidates:
            calendar = prefetch['calendars'].get(candidate.id)
            if not calendar:
                continue
            work = self._work_intervals(
                prefetch, candidate, calendar, day_start_utc, day_end_utc)
            if not work:
                loads[candidate.id] = 0
                per_staff.append((candidate, []))
                continue

            blocking = self._blocking_intervals(
                prefetch, candidate, day_start_utc, day_end_utc)
            starts = []
            for work_start, work_stop, _attendance in work:
                slot_start = work_start
                while slot_start + duration <= work_stop:
                    padded_start = slot_start - before
                    padded_stop = slot_start + duration + after
                    if (padded_start >= work_start
                            and padded_stop <= work_stop
                            and slot_start >= notice
                            and not self._overlaps(
                                blocking, padded_start, padded_stop)):
                        starts.append(slot_start)
                    slot_start += interval
            per_staff.append((candidate, starts))
            loads[candidate.id] = self._day_blocking_count(
                prefetch, candidate, day_start_utc, day_end_utc)

        if specific_staff:
            staff, starts = per_staff[0] if per_staff else (
                self.env['appointment.staff'], [])
            return self._deduplicate_local_slots(
                self._build_slots(starts, service, staff, tz), tz)

        # Any Staff: union by UTC start, then deterministic least-loaded staff.
        by_start = {}
        for candidate, starts in per_staff:
            key = (loads.get(candidate.id, 0), candidate.id)
            for slot_start in starts:
                current = by_start.get(slot_start)
                if current is None or key < current[0]:
                    by_start[slot_start] = (key, candidate)

        ordered = sorted(by_start)
        slots = []
        for slot_start in ordered:
            _key, staff = by_start[slot_start]
            slots.append(self._make_slot(slot_start, service, staff, tz))
        return self._deduplicate_local_slots(slots, tz)

    @staticmethod
    def _deduplicate_local_slots(slots, tz):
        """Keep selectable wall-clock labels and their first UTC occurrence.

        The response carries local labels without a UTC offset. During the
        fall-back fold, a second-fold instant cannot be selected distinctly
        by the caller, so omit it even if its first-fold slot was unavailable.
        """
        result = []
        seen_labels = set()
        for slot in slots:
            local_start = slot['start'].astimezone(tz)
            if local_start.fold:
                continue
            if slot['local_start'] in seen_labels:
                continue
            seen_labels.add(slot['local_start'])
            result.append(slot)
        return result

    @api.model
    def _work_intervals(self, prefetch, candidate, calendar,
                        day_start_utc, day_end_utc):
        """Continuous working intervals for one staff and one day."""
        raw = prefetch['attendance'].get(calendar.id, [])
        work = Intervals([
            (max(start, day_start_utc), min(stop, day_end_utc), attendance_rec)
            for start, stop, attendance_rec in raw
            if start < day_end_utc and stop > day_start_utc
        ], keep_distinct=False)
        if not work:
            return work
        leaves = self._staff_leaves(
            prefetch['leaves'], candidate, calendar,
            day_start_utc, day_end_utc)
        return work - leaves

    @api.model
    def _staff_leaves(self, leaves, candidate, calendar,
                      day_start_utc, day_end_utc):
        """Leave intervals applicable to one staff member on one day."""
        intervals = []
        resource = candidate.resource_id
        for leave in leaves:
            # Odoo 20's _leave_intervals_batch restricts leaves to the
            # calendar being evaluated (or calendar-less leaves), including
            # resource-specific leaves whose calendar is derived from their
            # resource. Keep that rule when staff and resource calendars
            # differ.
            if leave.calendar_id and leave.calendar_id != calendar:
                continue
            if leave.resource_id:
                if not resource or leave.resource_id != resource:
                    continue
            elif resource and resource.company_id != leave.company_id:
                # Odoo 20 applies a global leave to a real resource only when
                # the leave company matches the resource company. A linked
                # resource must not inherit a company-less global leave.
                continue
            leave_start = max(
                self._as_aware_utc(leave.date_from), day_start_utc)
            leave_stop = min(
                self._as_aware_utc(leave.date_to), day_end_utc)
            if leave_start < leave_stop:
                intervals.append((leave_start, leave_stop, leave))
        return Intervals(intervals, keep_distinct=False)

    @api.model
    def _blocking_intervals(self, prefetch, candidate,
                            day_start_utc, day_end_utc):
        """Padded blocking intervals for one staff member on one day."""
        intervals = []
        for start, stop, _booking in prefetch['blocks'].get(candidate.id, []):
            clipped_start = max(start, day_start_utc)
            clipped_stop = min(stop, day_end_utc)
            if clipped_start < clipped_stop:
                intervals.append((clipped_start, clipped_stop, False))
        return Intervals(intervals, keep_distinct=False)

    @api.model
    def _day_blocking_count(self, prefetch, candidate,
                            day_start_utc, day_end_utc):
        """Count blocking bookings (not padded) overlapping the local day."""
        day_start_naive = self._naive_utc(day_start_utc)
        day_end_naive = self._naive_utc(day_end_utc)
        return sum(
            1 for _start, _stop, booking in prefetch['blocks'].get(
                candidate.id, [])
            if booking.start_datetime < day_end_naive
            and booking.end_datetime > day_start_naive)

    @api.model
    def _build_slots(self, starts, service, staff, tz):
        slots = []
        seen_labels = set()
        for slot_start in sorted(starts):
            slot = self._make_slot(slot_start, service, staff, tz)
            if slot['local_start'] in seen_labels:
                continue
            seen_labels.add(slot['local_start'])
            slots.append(slot)
        return slots

    @api.model
    def _make_slot(self, start_utc, service, staff, tz):
        end_utc = start_utc + timedelta(minutes=service.duration)
        return {
            'start': start_utc,
            'end': end_utc,
            'local_start': start_utc.astimezone(tz).strftime('%H:%M'),
            'local_end': end_utc.astimezone(tz).strftime('%H:%M'),
            'staff': staff,
        }

    @staticmethod
    def _overlaps(intervals, start, stop):
        return any(
            interval_start < stop and interval_stop > start
            for interval_start, interval_stop, _rec in intervals)

    # ------------------------------------------------------------------
    # Date helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _day_bounds(local_date, tz):
        """Return the aware UTC bounds of a business-local calendar day."""
        start_local = datetime.combine(local_date, time.min, tzinfo=tz)
        end_local = datetime.combine(
            local_date + timedelta(days=1), time.min, tzinfo=tz)
        return start_local.astimezone(UTC), end_local.astimezone(UTC)

    @staticmethod
    def _range_bounds(first_date, last_date, tz):
        start_local = datetime.combine(first_date, time.min, tzinfo=tz)
        end_local = datetime.combine(
            last_date + timedelta(days=1), time.min, tzinfo=tz)
        return start_local, end_local
