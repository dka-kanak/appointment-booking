# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Pure geographic helpers for nearby-business discovery (Stage Category-UI-B).

No Odoo imports here on purpose: every function is stdlib-only so the
distance and validation rules can be unit-tested without a database.

Decisions (documented in docs/API_SPECIFICATION.md §4.1 and docs/PRD.md):

* Distance uses the haversine great-circle formula (mean Earth radius
  6371.0088 km). It is computed in Python over the already-eligible,
  coordinate-bearing businesses (the public directory is small enough for
  this; a PostgreSQL/PostGIS index is not required and would add an
  extension dependency). Eligibility and pagination stay server-side.
* Default radius is 25 km (product decision for R1); callers may pass a
  different radius within the allowed bounds.
* Coordinates are valid only when finite, numeric and inside the
  geographic bounds; missing/invalid coordinates are never used.
"""

import math

EARTH_RADIUS_KM = 6371.0088

DEFAULT_RADIUS_KM = 25.0
MIN_RADIUS_KM = 0.1
MAX_RADIUS_KM = 500.0


def is_finite_number(value):
    """True when ``value`` is a finite int/float (bools are rejected)."""
    if isinstance(value, bool):
        return False
    if not isinstance(value, (int, float)):
        return False
    return math.isfinite(value)


def is_valid_latitude(value):
    return is_finite_number(value) and -90.0 <= float(value) <= 90.0


def is_valid_longitude(value):
    return is_finite_number(value) and -180.0 <= float(value) <= 180.0


def is_valid_lat_lng(latitude, longitude):
    """True when both coordinates are present, finite and in bounds."""
    return is_valid_latitude(latitude) and is_valid_longitude(longitude)


def parse_coordinate(raw, kind):
    """Parse a query-string coordinate.

    ``kind`` is ``'latitude'`` or ``'longitude'``. Returns a float for a
    valid value and ``None`` when the raw value is absent/blank. Raises
    ``ValueError`` for a non-numeric, non-finite or out-of-bounds value.
    """
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        value = float(text)
    except (TypeError, ValueError):
        raise ValueError('Invalid %s.' % kind)
    if not math.isfinite(value):
        raise ValueError('Invalid %s.' % kind)
    if kind == 'latitude' and not is_valid_latitude(value):
        raise ValueError('Latitude must be between -90 and 90.')
    if kind == 'longitude' and not is_valid_longitude(value):
        raise ValueError('Longitude must be between -180 and 180.')
    return value


def parse_radius(raw, default=DEFAULT_RADIUS_KM):
    """Parse a radius (km). Absent/blank -> ``default``; invalid -> ValueError."""
    if raw is None:
        return float(default)
    text = str(raw).strip()
    if not text:
        return float(default)
    try:
        value = float(text)
    except (TypeError, ValueError):
        raise ValueError('Invalid radius.')
    if not math.isfinite(value) or not (MIN_RADIUS_KM <= value <= MAX_RADIUS_KM):
        raise ValueError(
            'Radius must be between %s and %s km.' % (MIN_RADIUS_KM, MAX_RADIUS_KM))
    return value


def haversine_km(lat1, lng1, lat2, lng2):
    """Great-circle distance in kilometres between two lat/lng points."""
    phi1 = math.radians(float(lat1))
    phi2 = math.radians(float(lat2))
    d_phi = math.radians(float(lat2) - float(lat1))
    d_lambda = math.radians(float(lng2) - float(lng1))
    a = (math.sin(d_phi / 2.0) ** 2
         + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2)
    return 2.0 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def nearby_in_radius(point, candidates, radius_km):
    """Filter and sort candidates by distance from ``point``.

    ``point`` is ``(lat, lng)``. ``candidates`` is an iterable of dicts with
    at least ``latitude`` and ``longitude`` (float) plus a stable ``id``.
    Candidates with missing/invalid coordinates are skipped. Returns a list
    of ``(distance_km, candidate)`` sorted nearest-first, ties broken by the
    smallest ``id`` for determinism, limited to ``radius_km`` (inclusive).
    """
    lat, lng = point
    out = []
    for item in candidates:
        c_lat = item.get('latitude')
        c_lng = item.get('longitude')
        if not is_valid_lat_lng(c_lat, c_lng):
            continue
        distance = haversine_km(lat, lng, c_lat, c_lng)
        if distance <= radius_km:
            out.append((distance, item))
    out.sort(key=lambda pair: (round(pair[0], 9), pair[1].get('id', 0)))
    return out