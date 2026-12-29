"""Pure tests for nearby-business geo helpers (no Odoo, no database)."""
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services"))
from appointment_geo import (  # noqa: E402
    DEFAULT_RADIUS_KM,
    MAX_RADIUS_KM,
    MIN_RADIUS_KM,
    haversine_km,
    is_valid_lat_lng,
    is_valid_latitude,
    is_valid_longitude,
    nearby_in_radius,
    parse_coordinate,
    parse_radius,
)


class TestCoordinateValidation(unittest.TestCase):
    def test_bounds(self):
        self.assertTrue(is_valid_latitude(0))
        self.assertTrue(is_valid_latitude(-90))
        self.assertTrue(is_valid_latitude(90))
        self.assertFalse(is_valid_latitude(90.0001))
        self.assertFalse(is_valid_latitude(-91))
        self.assertTrue(is_valid_longitude(-180))
        self.assertTrue(is_valid_longitude(180))
        self.assertFalse(is_valid_longitude(180.5))

    def test_non_finite_and_bool_rejected(self):
        for bad in (float('nan'), float('inf'), float('-inf'), True, False, '10', None):
            self.assertFalse(is_valid_latitude(bad), bad)
            self.assertFalse(is_valid_longitude(bad), bad)

    def test_pair(self):
        self.assertTrue(is_valid_lat_lng(18.5204, 73.8567))
        self.assertFalse(is_valid_lat_lng(18.5204, None))
        self.assertFalse(is_valid_lat_lng(None, None))

    def test_parse_coordinate(self):
        self.assertIsNone(parse_coordinate(None, 'latitude'))
        self.assertIsNone(parse_coordinate('  ', 'latitude'))
        self.assertAlmostEqual(parse_coordinate('18.52', 'latitude'), 18.52)
        for bad in ('abc', 'nan', 'inf', '91'):
            with self.assertRaises(ValueError):
                parse_coordinate(bad, 'latitude')
        for bad in ('abc', '-181'):
            with self.assertRaises(ValueError):
                parse_coordinate(bad, 'longitude')

    def test_parse_radius(self):
        self.assertEqual(parse_radius(None), DEFAULT_RADIUS_KM)
        self.assertEqual(parse_radius(''), DEFAULT_RADIUS_KM)
        self.assertEqual(parse_radius('10'), 10.0)
        for bad in ('0', '-1', str(MAX_RADIUS_KM + 1), 'abc', 'nan', str(MIN_RADIUS_KM / 2)):
            with self.assertRaises(ValueError):
                parse_radius(bad)


class TestHaversine(unittest.TestCase):
    def test_zero_distance(self):
        self.assertEqual(haversine_km(18.5, 73.8, 18.5, 73.8), 0.0)

    def test_known_distance_pune_to_mumbai(self):
        # Pune (18.5204, 73.8567) to Mumbai (19.0760, 72.8777) ~ 120 km.
        d = haversine_km(18.5204, 73.8567, 19.0760, 72.8777)
        self.assertTrue(118 <= d <= 122, d)

    def test_one_degree_equator(self):
        # 1 degree of longitude at the equator ~ 111.195 km.
        d = haversine_km(0.0, 0.0, 0.0, 1.0)
        self.assertTrue(111.0 <= d <= 111.4, d)


class TestNearbyInRadius(unittest.TestCase):
    def setUp(self):
        # Centre: Pune.
        self.centre = (18.5204, 73.8567)
        self.candidates = [
            {'id': 1, 'latitude': 18.5204, 'longitude': 73.8567},  # 0 km
            {'id': 2, 'latitude': 18.53, 'longitude': 73.8567},    # ~1.07 km
            {'id': 3, 'latitude': 19.0760, 'longitude': 72.8777},  # ~120 km
            {'id': 4, 'latitude': None, 'longitude': None},       # no coords
            {'id': 5, 'latitude': 18.60, 'longitude': 73.90},      # ~9.9 km
            {'id': 6, 'latitude': float('nan'), 'longitude': 73.0},  # invalid
        ]

    def test_filters_and_sorts_nearest_first(self):
        result = nearby_in_radius(self.centre, self.candidates, 25.0)
        ids = [cand['id'] for _, cand in result]
        self.assertEqual(ids, [1, 2, 5])
        distances = [d for d, _ in result]
        self.assertEqual(distances, sorted(distances))

    def test_radius_boundary_excludes_far(self):
        # 25 km excludes ~120 km Mumbai (id 3), includes everything nearer.
        ids = [c['id'] for _, c in nearby_in_radius(self.centre, self.candidates, 25.0)]
        self.assertNotIn(3, ids)
        # Larger radius includes Mumbai.
        ids1000 = [c['id'] for _, c in nearby_in_radius(self.centre, self.candidates, 500.0)]
        self.assertIn(3, ids1000)

    def test_missing_or_invalid_coords_never_returned(self):
        ids = [c['id'] for _, c in nearby_in_radius(self.centre, self.candidates, 500.0)]
        self.assertNotIn(4, ids)
        self.assertNotIn(6, ids)

    def test_tie_break_by_id(self):
        same = [
            {'id': 9, 'latitude': 18.5204, 'longitude': 73.8567},
            {'id': 3, 'latitude': 18.5204, 'longitude': 73.8567},
        ]
        ids = [c['id'] for _, c in nearby_in_radius(self.centre, same, 25.0)]
        self.assertEqual(ids, [3, 9])

    def test_empty_when_nothing_in_radius(self):
        far_only = [{'id': 1, 'latitude': 40.7128, 'longitude': -74.0060}]
        self.assertEqual(nearby_in_radius(self.centre, far_only, 25.0), [])


if __name__ == '__main__':
    unittest.main()