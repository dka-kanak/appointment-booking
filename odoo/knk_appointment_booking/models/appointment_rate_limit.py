# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Private atomic rate-limit counters for the public API.

The model stores one counter per ``(bucket, key, window_start)`` and exposes a
single concurrency-safe ``_consume`` primitive.  It deliberately does not
contain any policy threshold: the authentication and booking services decide
the bucket names, the subject key and the allowed request count, and the
approved numeric limits are therefore not duplicated or invented here.

Bucket/key design (approved contract):

* ``bucket`` names the protected operation, for example
  ``auth.otp.mobile``, ``auth.otp.ip`` or ``booking.create.customer``;
* ``key`` identifies the subject inside that bucket and must embed the
  business scope when the operation is business-scoped, for example
  ``f'{business.id}:{mobile_number}'``.  Two businesses therefore never share
  a counter, which is the multi-business isolation guarantee;
* ``window_seconds`` is fixed by the caller for a bucket.  Windows are fixed
  (``window_start`` is the epoch-aligned start), which makes the counter
  update a single atomic UPSERT.

Concurrency contract: ``_consume`` must run on a cursor at PostgreSQL's
default READ COMMITTED isolation (Odoo's normal cursor), not inside a
REPEATABLE READ snapshot, so the UPSERT sees rows committed by competing
requests.  The INSERT ... ON CONFLICT DO UPDATE statement takes a row lock and
serializes the increment; no ORM read-modify-write is used.

The service layer is expected to call this primitive on a dedicated READ
COMMITTED cursor and commit that cursor independently of the request
transaction.  A rate-limit increment must survive a rollback of the business
operation it guards, otherwise a failing request could erase its own count.
The row lock is held only until that dedicated cursor commits.

The model has no ACL entry and blocks generic create/write/unlink.  Counters
carry no audit value, so the cleanup cron deletes rows once their window has
ended.
"""

from datetime import datetime, timedelta

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError


class AppointmentRateLimit(models.Model):
    _name = 'appointment.rate.limit'
    _description = 'Appointment API Rate Limit Counter'
    _order = 'window_start desc, id desc'
    _rec_name = None

    _INTERNAL_TOKEN = object()
    CLEANUP_BATCH_SIZE = 500

    _bucket_key_window_uniq = models.UniqueIndex(
        '(bucket, key, window_start)',
        "A rate-limit window has exactly one counter per bucket and key.",
    )
    _counter_not_negative = models.Constraint(
        'CHECK(counter >= 0)',
        "The rate-limit counter cannot be negative.",
    )
    _window_positive = models.Constraint(
        'CHECK(window_seconds > 0)',
        "The rate-limit window must be positive.",
    )
    _window_ordering = models.Constraint(
        'CHECK(expires_at > window_start)',
        "The rate-limit window must end after it starts.",
    )

    bucket = fields.Char(
        required=True, index=True, copy=False,
        help="Protected operation name, for example auth.otp.mobile.")
    key = fields.Char(
        required=True, index=True, copy=False,
        help="Subject inside the bucket. Business-scoped operations embed the "
             "business id so counters are isolated per business.")
    window_start = fields.Datetime(
        required=True, index=True, copy=False,
        help="Epoch-aligned start of the fixed counting window (UTC).")
    window_seconds = fields.Integer(
        required=True, copy=False,
        help="Fixed window length in seconds, chosen by the caller.")
    counter = fields.Integer(
        required=True, default=0, copy=False)
    expires_at = fields.Datetime(
        required=True, index=True, copy=False,
        help="End of the window; the cron deletes the row afterwards.")

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(
            _('Rate-limit counters are managed by the API service layer.'))

    def write(self, vals):
        raise AccessError(
            _('Rate-limit counters are managed by the API service layer.'))

    def unlink(self):
        raise AccessError(
            _('Rate-limit counters are managed by the API service layer.'))

    def _check_internal(self, token):
        if token is not self._INTERNAL_TOKEN:
            raise AccessError(
                _('Rate-limit counters are managed by the API service layer.'))

    @api.model
    def _window_start(self, now, window_seconds):
        """Return the epoch-aligned UTC start of the fixed window."""
        epoch = datetime(1970, 1, 1)
        elapsed = int((now - epoch).total_seconds())
        return epoch + timedelta(
            seconds=elapsed - (elapsed % window_seconds))

    @api.model
    def _consume(self, bucket, key, limit, window_seconds, now=None,
                 token=None):
        """Atomically count one request and report whether it is allowed.

        Returns a dictionary with the resulting ``counter``, whether the
        request is ``allowed``, the remaining allowance, the window bounds and
        ``retry_after`` seconds.  The counter is incremented even when the
        limit is exceeded so abusive traffic stays visible in the window.
        """
        self._check_internal(token)
        if not isinstance(bucket, str) or not bucket:
            raise ValidationError(_('A rate-limit bucket is required.'))
        if not isinstance(key, str) or not key:
            raise ValidationError(_('A rate-limit key is required.'))
        if not isinstance(limit, int) or limit < 0:
            raise ValidationError(
                _('The rate limit must be a non-negative integer.'))
        if not isinstance(window_seconds, int) or window_seconds <= 0:
            raise ValidationError(
                _('The rate-limit window must be a positive integer.'))
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        window_start = self._window_start(now, window_seconds)
        expires_at = window_start + timedelta(seconds=window_seconds)

        # Single-statement UPSERT: the unique index on
        # (bucket, key, window_start) makes this atomic under concurrency.
        self.env.cr.execute(
            """
            INSERT INTO appointment_rate_limit
                (bucket, "key", window_start, window_seconds, counter,
                 expires_at, create_uid, create_date, write_uid, write_date)
            VALUES (%s, %s, %s, %s, 1, %s, %s, %s, %s, %s)
            ON CONFLICT (bucket, "key", window_start)
            DO UPDATE SET
                counter = appointment_rate_limit.counter + 1,
                write_uid = EXCLUDED.write_uid,
                write_date = EXCLUDED.write_date
            RETURNING counter
            """,
            [bucket, key, window_start, window_seconds, expires_at,
             self.env.uid, now, self.env.uid, now])
        counter = self.env.cr.fetchone()[0]
        self.invalidate_model()

        remaining = max(0, limit - counter)
        retry_after = max(0, int((expires_at - now).total_seconds()))
        return {
            'allowed': counter <= limit,
            'counter': counter,
            'limit': limit,
            'remaining': remaining,
            'window_start': window_start,
            'expires_at': expires_at,
            'retry_after': retry_after,
        }

    @api.model
    def _cleanup_batch(self, batch_size=None, now=None):
        """Delete one bounded batch of counters whose window has ended.

        Counters are ephemeral: once the window is over the row can no longer
        affect any decision.  The call is idempotent and never touches a live
        window.
        """
        batch_size = batch_size or self.CLEANUP_BATCH_SIZE
        now = fields.Datetime.to_datetime(now or fields.Datetime.now())
        records = self.search(
            [('expires_at', '<=', now)], limit=batch_size, order='id')
        if records:
            super(AppointmentRateLimit, records).unlink()
        return len(records)
