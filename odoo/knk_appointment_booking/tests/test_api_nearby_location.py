# Part of Odoo. See LICENSE file for full copyright and licensing details.

"""Odoo tests for Stage Category-UI-B (coordinates, nearby, locations).

These are DB-backed tests (HttpCase / TransactionCase). They must only be
run against an isolated disposable test database with explicit approval;
do NOT point them at the master database.
"""

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import HttpCase, new_test_user, tagged

from ..services.appointment_geo import haversine_km


@tagged('post_install', '-at_install')
class TestBusinessCoordinates(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Business = cls.env['appointment.business']
        cls.manager = new_test_user(
            cls.env, login='geo_manager',
            groups='knk_appointment_booking.group_appointment_manager')

    def _biz(self, **vals):
        base = {'manager_user_ids': [(6, 0, [self.manager.id])]}
        base.update(vals)
        return self.Business.create(base)

    def test_valid_coordinates_accept(self):
        b = self._biz(name='Geo A', latitude=18.5204, longitude=73.8567,
                      coordinates_verified=True, city='Pune')
        self.assertTrue(b._has_verified_coordinates())

    def test_out_of_bounds_rejected(self):
        with self.assertRaises(ValidationError):
            self._biz(name='Bad Lat', latitude=91.0, longitude=10.0)
        with self.assertRaises(ValidationError):
            self._biz(name='Bad Lng', latitude=10.0, longitude=181.0)

    def test_unverified_coordinates_not_usable_for_nearby(self):
        b = self._biz(name='Unverified', latitude=18.5, longitude=73.8)
        self.assertFalse(b._has_verified_coordinates())

    def test_no_coordinates_allowed(self):
        b = self._biz(name='No Coords')
        self.assertFalse(b._has_verified_coordinates())

    def test_manager_can_write_coordinates(self):
        b = self._biz(name='Write Coords')
        (b.with_user(self.manager)).write(
            {'latitude': 18.52, 'longitude': 73.85, 'coordinates_verified': True})
        self.assertTrue(b._has_verified_coordinates())


@tagged('post_install', '-at_install')
class TestNearbyBusinessApi(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Business = cls.env['appointment.business']
        cls.manager = new_test_user(
            cls.env, login='geo_api_manager',
            groups='knk_appointment_booking.group_appointment_manager')
        m = cls.manager
        # Verified, eligible, in Pune (~0 km from centre)
        cls.near = Business.create({
            'name': 'Near Biz', 'city': 'Pune',
            'latitude': 18.5204, 'longitude': 73.8567,
            'coordinates_verified': True, 'booking_enabled': True, 'active': True,
            'manager_user_ids': [(6, 0, [m.id])]})
        # Verified, eligible, ~10 km away
        cls.mid = Business.create({
            'name': 'Mid Biz', 'city': 'Pune',
            'latitude': 18.60, 'longitude': 73.90,
            'coordinates_verified': True, 'booking_enabled': True, 'active': True,
            'manager_user_ids': [(6, 0, [m.id])]})
        # Verified, eligible, ~120 km (Mumbai) -> outside 25 km
        cls.far = Business.create({
            'name': 'Far Biz', 'city': 'Mumbai',
            'latitude': 19.0760, 'longitude': 72.8777,
            'coordinates_verified': True, 'booking_enabled': True, 'active': True,
            'manager_user_ids': [(6, 0, [m.id])]})
        # Eligible but NO coordinates -> never in GPS results
        cls.nocoords = Business.create({
            'name': 'NoCoords Biz', 'city': 'Pune',
            'booking_enabled': True, 'active': True,
            'manager_user_ids': [(6, 0, [m.id])]})
        # Inactive but has verified coordinates -> excluded
        cls.inactive = Business.create({
            'name': 'Inactive Geo', 'city': 'Pune',
            'latitude': 18.5204, 'longitude': 73.8567,
            'coordinates_verified': True, 'booking_enabled': True, 'active': False,
            'manager_user_ids': [(6, 0, [m.id])]})
        # Booking disabled -> excluded
        cls.nobook = Business.create({
            'name': 'NoBook Geo', 'city': 'Pune',
            'latitude': 18.5204, 'longitude': 73.8567,
            'coordinates_verified': True, 'booking_enabled': False, 'active': True,
            'manager_user_ids': [(6, 0, [m.id])]})

    def _get(self, path):
        return self.url_open(path, headers={'Content-Type': 'application/json'},
                             method='GET')

    def test_nearby_nearest_first_and_radius(self):
        resp = self._get(
            '/api/v1/businesses?latitude=18.5204&longitude=73.8567&radius_km=25')
        self.assertEqual(resp.status_code, 200)
        names = [b['name'] for b in resp.json()['data']]
        self.assertEqual(names[:2], ['Near Biz', 'Mid Biz'])
        self.assertNotIn('Far Biz', names)        # outside 25 km
        self.assertNotIn('NoCoords Biz', names)   # no coordinates
        self.assertNotIn('Inactive Geo', names)   # inactive
        self.assertNotIn('NoBook Geo', names)     # not bookable
        first = resp.json()['data'][0]
        self.assertIn('distance_km', first)
        self.assertLess(first['distance_km'], 0.01)

    def test_distance_sorted_and_paginated_total_after_filter(self):
        resp = self._get(
            '/api/v1/businesses?latitude=18.5204&longitude=73.8567&radius_km=25&limit=1')
        body = resp.json()
        self.assertEqual(len(body['data']), 1)
        # total counts only businesses inside radius + eligible + verified
        self.assertEqual(body['meta']['total'], 2)
        d = [b.get('distance_km') for b in
             self._get('/api/v1/businesses?latitude=18.5204&longitude=73.8567&radius_km=25'
                       ).json()['data']]
        self.assertEqual(d, sorted(d))

    def test_invalid_coordinates_rejected(self):
        for q in ('latitude=91&longitude=10', 'latitude=10',
                  'latitude=abc&longitude=10', 'longitude=10&latitude=10&radius_km=abc',
                  'radius_km=25'):
            resp = self._get('/api/v1/businesses?' + q)
            self.assertEqual(resp.status_code, 422, q)

    def test_invalid_coordinate_parse_message_is_fixed_and_safe(self):
        # T6.3/T6.4: parse failures return the fixed client-safe message;
        # internal ValueError text ("Latitude must be between...") must
        # never reach the client.
        resp = self._get('/api/v1/businesses?latitude=91&longitude=10')
        self.assertEqual(resp.status_code, 422)
        body = resp.json()
        self.assertEqual(body['error']['code'], 'VALIDATION_ERROR')
        self.assertEqual(body['error']['message'],
                         'Invalid location parameter.')
        self.assertNotIn('Latitude must', str(body))

    def test_city_filter_exact_case_insensitive(self):
        resp = self._get('/api/v1/businesses?city=pune')
        self.assertEqual(resp.status_code, 200)
        names = [b['name'] for b in resp.json()['data']]
        self.assertIn('Near Biz', names)
        self.assertNotIn('Far Biz', names)  # Mumbai

    def test_locations_endpoint(self):
        resp = self._get('/api/v1/locations')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        keys = {d['key'] for d in data}
        self.assertIn('pune', keys)
        self.assertIn('mumbai', keys)
        for d in data:
            self.assertGreaterEqual(d['business_count'], 1)

    def test_locations_search(self):
        resp = self._get('/api/v1/locations?search=pun')
        self.assertEqual(resp.status_code, 200)
        keys = [d['key'] for d in resp.json()['data']]
        self.assertIn('pune', keys)
        self.assertNotIn('mumbai', keys)


@tagged('post_install', '-at_install')
class TestNearbyFilterGaps(HttpCase):
    """Stage Category-UI-D Batch B: gap coverage per API spec §4.1-§4.1.3.

    Each test creates its own fixtures inside the transactional test
    cursor (rolled back after the test), so tests are isolated and
    deterministic regardless of ordering.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Business = cls.env['appointment.business']
        cls.Service = cls.env['appointment.service']
        cls.Category = cls.env['appointment.service.category']
        cls.manager = new_test_user(
            cls.env, login='geo_gap_manager',
            groups='knk_appointment_booking.group_appointment_manager')

    # ---- helpers -------------
    def _get(self, path):
        return self.url_open(path, headers={'Content-Type': 'application/json'},
        method='GET')

    def _biz(self, name, city, lat=None, lng=None, verified=False, **extra):
        vals = {'name': name, 'city': city, 'booking_enabled': True,
                'active': True, 'coordinates_verified': verified,
                'manager_user_ids': [(6, 0, [self.manager.id])]}
        if lat is not None:
            vals['latitude'] = lat
        if lng is not None:
            vals['longitude'] = lng
        vals.update(extra)
        return self.Business.create(vals)

    def _service_in_category(self, biz, cat_name):
        cat = self.Category.create({'name': cat_name, 'business_id': biz.id})
        self.Service.create({'name': 'Svc %s' % biz.name,
        'business_id': biz.id,
               'category_id': cat.id,
        'booking_enabled': True, 'active': True})
        return cat

    def _names(self, resp):
        return [b['name'] for b in resp.json()['data']]

    # ---- 1. combined AND filters -----------
    def test_combined_search_category_city_gps_is_and(self):
        match = self._biz('Bridal Glam', 'Pune', 18.5204, 73.8567, verified=True)
        self._service_in_category(match, 'Makeup')
        # Fails only the category: no makeup service.
        no_cat = self._biz('Bridal Plain', 'Pune', 18.5204, 73.8567, verified=True)
        self._service_in_category(no_cat, 'Hair')
        # Fails only the city.
        other_city = self._biz('Bridal Mumbai', 'Mumbai', 19.0760, 72.8777, verified=True)
        self._service_in_category(other_city, 'Makeup')
        # Fails only the search term.
        no_search = self._biz('Salon Glam', 'Pune', 18.5204, 73.8567, verified=True)
        self._service_in_category(no_search, 'Makeup')
        # Fails only the radius.
        far = self._biz('Bridal Far', 'Pune', 18.9, 73.8567, verified=True)
        self._service_in_category(far, 'Makeup')

        resp = self._get(
            '/api/v1/businesses?search=bridal&category=makeup&city=pune'
            '&latitude=18.5204&longitude=73.8567&radius_km=25')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self._names(resp), ['Bridal Glam'])
        self.assertEqual(resp.json()['meta']['total'], 1)

    # ---- 2. sort=distance without coordinates -> 422 ------------
    def test_sort_distance_without_coordinates_is_422(self):
        resp = self._get('/api/v1/businesses?sort=distance')
        self.assertEqual(resp.status_code, 422)
        self.assertEqual(resp.json()['error']['code'], 'VALIDATION_ERROR')

    # ---- 3. other sort modes with coordinates -------------------
    def test_sort_name_and_id_with_coordinates(self):
        a = self._biz('Zeta Near', 'Pune', 18.5204, 73.8567, verified=True)
        b = self._biz('Alpha Mid', 'Pune', 18.60, 73.90, verified=True)
        base = '/api/v1/businesses?latitude=18.5204&longitude=73.8567&radius_km=25'
        by_name = self._names(self._get(base + '&sort=name&order=asc'))
        self.assertEqual(by_name, ['Alpha Mid', 'Zeta Near'])
        by_id = [d['id'] for d in self._get(base + '&sort=id&order=asc').json()['data']]
        self.assertEqual(by_id, sorted([a.id, b.id]))
        # distance_km stays present for non-distance sorts on a GPS query.
        for item in self._get(base + '&sort=name').json()['data']:
            self.assertIn('distance_km', item)

    # ---- 3b. default sort per API_SPECIFICATION §4.1.1 / §4.1 ------
    def test_default_sort_distance_with_coordinates_name_without(self):
        # 'Aardvark Far' is alphabetically first but farther; 'Zebra Near' is
        # nearest but alphabetically last. Name order and distance order differ,
        # so the test distinguishes the two defaults.
        self._biz('Zebra Near', 'Pune', 18.5204, 73.8567, verified=True)
        self._biz('Aardvark Far', 'Pune', 18.60, 73.90, verified=True)
        with_coords = self._names(self._get(
            '/api/v1/businesses?latitude=18.5204&longitude=73.8567&radius_km=25'))
        self.assertEqual(with_coords, ['Zebra Near', 'Aardvark Far'])
        # Without coordinates the default is name asc: 'Aardvark Far' before
        # 'Zebra Near' even though Zebra is nearer. Scoped with a unique search
        # term so other rows in the shared DB cannot change the expectation.
        plain = self._names(self._get('/api/v1/businesses?search=Dflt'))
        self.assertEqual(plain, [])
        self._biz('Dflt Zebra', 'Pune', 18.5204, 73.8567, verified=True)
        self._biz('Dflt Aardvark', 'Pune', 18.60, 73.90, verified=True)
        plain = self._names(self._get('/api/v1/businesses?search=Dflt'))
        self.assertEqual(plain, ['Dflt Aardvark', 'Dflt Zebra'])

    # ---- 4. descending distance -------------
    def test_distance_desc_reverses_nearest_first(self):
        self._biz('Desc Near', 'Pune', 18.5204, 73.8567, verified=True)
        self._biz('Desc Mid', 'Pune', 18.60, 73.90, verified=True)
        base = '/api/v1/businesses?latitude=18.5204&longitude=73.8567&radius_km=25'
        asc = [d['distance_km'] for d in self._get(base + '&sort=distance&order=asc').json()['data']]
        desc = [d['distance_km'] for d in self._get(base + '&sort=distance&order=desc').json()['data']]
        self.assertEqual(asc, sorted(asc))
        self.assertEqual(desc, sorted(desc, reverse=True))

    # ---- 5. unverified coordinates excluded ---------------
    def test_unverified_coordinates_excluded_from_gps(self):
        self._biz('Unverified Pune', 'Pune', 18.5204, 73.8567, verified=False)
        self._biz('Verified Pune', 'Pune', 18.5204, 73.8567, verified=True)
        resp = self._get('/api/v1/businesses?latitude=18.5204&longitude=73.8567&radius_km=25')
        names = self._names(resp)
        self.assertIn('Verified Pune', names)
        self.assertNotIn('Unverified Pune', names)
        # But the same business is still listed by a non-GPS query.
        plain = self._names(self._get('/api/v1/businesses?search=Unverified'))
        self.assertIn('Unverified Pune', plain)

    # ---- 6. radius boundary ----------
    def test_radius_boundary_inclusive_and_exclusive(self):
        # Same latitude, longitude offset so distance is ~1.0 km at equator-ish.
        # Compute the true distance with the same helper the server uses.

        d = haversine_km(0.0, 0.0, 0.0, 0.01)
        self._biz('Edge Inside', 'Nowhere', 0.0, 0.01, verified=True)
        base = '/api/v1/businesses?latitude=0&longitude=0'
        # repr() round-trips the float exactly, so radius == distance is a true
        # boundary test (inclusive: distance <= radius_km).
        inside = self._names(self._get(base + '&radius_km=' + repr(d)))
        self.assertIn('Edge Inside', inside)
        # Any radius strictly below the distance excludes it.
        outside = self._names(self._get(base + '&radius_km=' + repr(d - 0.001)))
        self.assertNotIn('Edge Inside', outside)

    # ---- 7. 0/0 representable when verified ---------------
    def test_verified_zero_zero_is_representable(self):
        zero = self._biz('Gulf Point', 'Nowhere', 0.0, 0.0, verified=True)
        self.assertTrue(zero._has_verified_coordinates())
        resp = self._get('/api/v1/businesses?latitude=0&longitude=0&radius_km=1')
        self.assertIn('Gulf Point', self._names(resp))

    def test_unverified_zero_zero_is_unset(self):
        unset = self._biz('Unset Zero', 'Nowhere')
        self.assertFalse(unset._has_verified_coordinates())
        resp = self._get('/api/v1/businesses?latitude=0&longitude=0&radius_km=1')
        self.assertNotIn('Unset Zero', self._names(resp))

    # ---- 8. partial coordinates -------------------
    def test_partial_coordinates_rejected_at_query(self):
        self.assertEqual(self._get('/api/v1/businesses?latitude=18.5').status_code, 422)
        self.assertEqual(self._get('/api/v1/businesses?longitude=73.8').status_code, 422)

    def test_partial_coordinates_on_record_not_verified(self):
        # Lat set, lng unset (0.0), not verified: allowed storage, never GPS.
        b = self._biz('Half Lat', 'Pune', 18.5204, None, verified=False)
        self.assertFalse(b._has_verified_coordinates())

    # NOTE (documented conflict, not encoded as a test): a verified record with
    # latitude set and longitude left at 0.0 is ACCEPTED by _check_coordinates,
    # because 0.0 is a valid longitude. API_SPECIFICATION §4.1.1 says the pair
    # must be supplied together. See Stage D report, section A.

    # ---- 9. /locations pagination -----------
    def test_locations_pagination_and_total(self):
        for city in ('Alpha City', 'Bravo City', 'Charlie City'):
            self._biz('Biz %s' % city, city, 18.0, 73.0, verified=True)
        full = self._get('/api/v1/locations?limit=100').json()
        total = full['meta']['total']
        self.assertGreaterEqual(total, 3)
        page = self._get('/api/v1/locations?limit=1&offset=0').json()
        self.assertEqual(len(page['data']), 1)
        self.assertEqual(page['meta']['total'], total)
        all_keys = [d['key'] for d in full['data']]
        self.assertEqual(all_keys, sorted(all_keys))
        self.assertEqual(page['data'][0]['key'], all_keys[0])
        second = self._get('/api/v1/locations?limit=1&offset=1').json()
        self.assertEqual(second['data'][0]['key'], all_keys[1])

    # ---- 10. ordinary-user access to coordinates ------------
    def test_public_access_does_not_require_login_and_no_coord_leak_in_list(self):
        self._biz('Public Geo', 'Pune', 18.5204, 73.8567, verified=True)
        resp = self._get('/api/v1/businesses?latitude=18.5204&longitude=73.8567')
        self.assertEqual(resp.status_code, 200)
        item = next(d for d in resp.json()['data'] if d['name'] == 'Public Geo')
        self.assertNotIn('latitude', item)
        self.assertNotIn('longitude', item)
        self.assertNotIn('coordinates_verified', item)

    def test_internal_user_cannot_write_coordinates_without_manager_assignment(self):
        outsider = new_test_user(
            self.env, login='geo_gap_outsider',
            groups='knk_appointment_booking.group_appointment_user')
        b = self._biz('Assigned Only', 'Pune')
        with self.assertRaises(AccessError):
            b.with_user(outsider).write({'latitude': 18.5, 'longitude': 73.8})

    # ---- 11. detail DTO does not expose raw coordinates -----------
    def test_detail_dto_excludes_raw_coordinates(self):
        b = self._biz('Detail Geo', 'Pune', 18.5204, 73.8567, verified=True)
        resp = self._get('/api/v1/businesses/%d' % b.id)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()['data']
        for key in ('latitude', 'longitude', 'coordinates_verified', 'distance_km'):
            self.assertNotIn(key, data)

    # ---- 12. empty result shape -------------
    def test_empty_gps_result_shape(self):
        self._biz('Far Only', 'Mumbai', 19.0760, 72.8777, verified=True)
        resp = self._get('/api/v1/businesses?latitude=-45&longitude=170&radius_km=1')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['data'], [])
        self.assertEqual(body['meta']['total'], 0)
        self.assertEqual(body['meta']['limit'], 20)
        self.assertEqual(body['meta']['offset'], 0)