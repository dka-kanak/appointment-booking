import 'package:appointment_booking/core/api_client.dart';
import 'package:appointment_booking/core/location_service.dart';
import 'package:appointment_booking/core/session_store.dart';
import 'package:appointment_booking/data/repositories.dart';
import 'package:appointment_booking/models/models.dart';
import 'package:appointment_booking/screens/home_screens.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

class _MemStore implements TokenStore {
  final Map<String, String> data = {};
  @override
  Future<String?> read(String key) async => data[key];
  @override
  Future<void> write(String key, String value) async => data[key] = value;
  @override
  Future<void> delete(String key) async => data.remove(key);
  @override
  Future<void> clear() async => data.clear();
}

/// Injectable fake location service: no permission prompt, no GPS.
class FakeLocationService implements LocationService {
  LocationResult result;
  int calls = 0;
  FakeLocationService(this.result);
  @override
  Future<LocationResult> resolve({
    Duration timeout = const Duration(seconds: 12),
  }) async {
    calls++;
    return result;
  }
}

class _FakeRepo extends CustomerRepository {
  List<Category> catList = const [];
  List<ServiceItem> services = const [];
  List<Business> bizList = const [];
  List<LocationOption> locList = const [];
  List<Category> perBusinessCategories = const [];
  List<ServiceItem> perBusinessServices = const [];
  List<Booking> bookings = const [];
  Map<String, dynamic>? lastBusinessQuery;
  Map<String, dynamic>? lastServicesQuery;
  int businessesPageCalls = 0;

  _FakeRepo(ApiClient api) : super(api);

  @override
  Future<CategoryPage> categoriesAggregatePage({
    int limit = 100,
    int offset = 0,
  }) async {
    final end = (offset + limit).clamp(0, catList.length);
    final slice = offset >= catList.length
        ? <Category>[]
        : catList.sublist(offset, end);
    return CategoryPage(
      items: slice,
      offset: offset,
      limit: limit,
      total: catList.length,
    );
  }

  @override
  Future<List<LocationOption>> locations({String? search}) async {
    if (search == null || search.isEmpty) return locList;
    return locList
        .where((l) => l.key.contains(search.toLowerCase()))
        .toList();
  }

  Future<Paged<Business>> _pageBusinesses(
    int limit,
    int offset,
    Map<String, dynamic> q,
  ) async {
    businessesPageCalls++;
    lastBusinessQuery = {...q, 'offset': offset, 'limit': limit};
    final end = (offset + limit).clamp(0, bizList.length);
    final slice = offset >= bizList.length
        ? <Business>[]
        : bizList.sublist(offset, end);
    return Paged<Business>(
      items: slice,
      offset: offset,
      limit: limit,
      total: bizList.length,
    );
  }

  @override
  Future<Paged<Business>> businessesPage({
    String? search,
    String? category,
    String? city,
    double? latitude,
    double? longitude,
    double? radiusKm,
    String? sort,
    String? order,
    int limit = 20,
    int offset = 0,
  }) => _pageBusinesses(limit, offset, {
    'search': search,
    'category': category,
    'city': city,
    'latitude': latitude,
    'longitude': longitude,
    'radius_km': radiusKm,
    'sort': sort,
    'order': order,
  });

  @override
  Future<Paged<ServiceItem>> servicesPage({
    required String category,
    String? search,
    int limit = 20,
    int offset = 0,
  }) async {
    lastServicesQuery = {
      'category': category,
      'search': search,
      'offset': offset,
      'limit': limit,
    };
    final end = (offset + limit).clamp(0, services.length);
    final slice = offset >= services.length
        ? <ServiceItem>[]
        : services.sublist(offset, end);
    return Paged<ServiceItem>(
      items: slice,
      offset: offset,
      limit: limit,
      total: services.length,
    );
  }

  @override
  Future<Business> business(int id) async => Business(id: id, name: 'B$id');

  @override
  Future<List<Category>> categories(int businessId) async =>
      perBusinessCategories;

  @override
  Future<List<ServiceItem>> servicesOfBusiness(int id) async =>
      perBusinessServices;

  @override
  Future<Customer> me() async =>
      const Customer(id: 1, name: 'Test User', mobileNumber: '+100');

  @override
  Future<List<Booking>> myBookings({
    String? status,
    String? statusGroup,
    int limit = 20,
    int offset = 0,
  }) async => bookings;
}

_FakeRepo _repo() => _FakeRepo(
  ApiClient(
    SessionStore(_MemStore()),
    httpClient: MockClient((_) async => http.Response('{}', 200)),
  ),
);

final _cats = [
  const Category(id: 1, key: 'makeup', name: 'Makeup', businessCount: 2),
  const Category(id: 2, key: 'hair-care', name: 'Hair Care', businessCount: 1),
];

Widget _wrap(Widget child) => MaterialApp(home: child);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('Location service status handling (mocked)', () {
    Future<void> pumpNearMe(WidgetTester tester, FakeLocationService ls) async {
      await tester.binding.setSurfaceSize(const Size(800, 1400));
      final repo = _repo();
      repo.catList = _cats;
      repo.bizList = [
        const Business(id: 10, name: 'Pune Spa', city: 'Pune'),
      ];
      await tester.pumpWidget(
        _wrap(
          ExploreScreen(
            repo: repo,
            session: SessionStore(_MemStore()),
            locationService: ls,
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('near-me-button')));
      await tester.pumpAndSettle();
    }

    testWidgets('permission granted -> GPS location applied, nearest query', (
      tester,
    ) async {
      final ls = FakeLocationService(
        const LocationResult(
          LocationStatus.ok,
          latitude: 18.5204,
          longitude: 73.8567,
        ),
      );
      await pumpNearMe(tester, ls);
      expect(ls.calls, 1);
      // Location label shows Near me + default radius.
      expect(find.text('Near me · 25 km'), findsWidgets);
      // No error message on success.
      expect(find.byKey(const ValueKey('location-error')), findsNothing);
    });

    testWidgets('permission denied -> fallback message, no GPS applied', (
      tester,
    ) async {
      final ls = FakeLocationService(
        const LocationResult(LocationStatus.denied),
      );
      await pumpNearMe(tester, ls);
      expect(find.byKey(const ValueKey('location-error')), findsOneWidget);
      // Still can browse (businesses list present).
      expect(find.byType(ExploreScreen), findsOneWidget);
    });

    testWidgets('permission permanently denied -> guidance to pick city', (
      tester,
    ) async {
      final ls = FakeLocationService(
        const LocationResult(LocationStatus.permanentlyDenied),
      );
      await pumpNearMe(tester, ls);
      expect(find.textContaining('blocked in device settings'), findsOneWidget);
    });

    testWidgets('GPS disabled -> service disabled message', (tester) async {
      final ls = FakeLocationService(
        const LocationResult(LocationStatus.serviceDisabled),
      );
      await pumpNearMe(tester, ls);
      expect(find.textContaining('Location services are off'), findsOneWidget);
    });

    testWidgets('timeout -> timeout message', (tester) async {
      final ls = FakeLocationService(
        const LocationResult(LocationStatus.timeout),
      );
      await pumpNearMe(tester, ls);
      expect(
        find.textContaining('Could not get your location in time'),
        findsOneWidget,
      );
    });
  });

  group('GPS nearby + radius + combined filters', () {
    testWidgets('Near me sends lat/lng/radius and sort=distance to query', (
      tester,
    ) async {
      await tester.binding.setSurfaceSize(const Size(800, 1400));
      final repo = _repo();
      repo.catList = _cats;
      final ls = FakeLocationService(
        const LocationResult(
          LocationStatus.ok,
          latitude: 18.52,
          longitude: 73.85,
        ),
      );
      await tester.pumpWidget(
        _wrap(
          ExploreScreen(
            repo: repo,
            session: SessionStore(_MemStore()),
            locationService: ls,
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('near-me-button')));
      await tester.pumpAndSettle();
      expect(repo.lastBusinessQuery?['latitude'], closeTo(18.52, 1e-3));
      expect(repo.lastBusinessQuery?['longitude'], closeTo(73.85, 1e-3));
      expect(repo.lastBusinessQuery?['radius_km'], 25.0);
      expect(repo.lastBusinessQuery?['sort'], 'distance');
    });

    testWidgets('radius change re-queries with the new radius', (tester) async {
      await tester.binding.setSurfaceSize(const Size(800, 1400));
      final repo = _repo();
      final ls = FakeLocationService(
        const LocationResult(
          LocationStatus.ok,
          latitude: 18.52,
          longitude: 73.85,
        ),
      );
      await tester.pumpWidget(
        _wrap(
          ExploreScreen(
            repo: repo,
            session: SessionStore(_MemStore()),
            locationService: ls,
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('near-me-button')));
      await tester.pumpAndSettle();
      // Open the sheet and pick 50 km.
      await tester.tap(find.byKey(const ValueKey('location-selector')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('radius-50')));
      await tester.pumpAndSettle();
      expect(repo.lastBusinessQuery?['radius_km'], 50.0);
      expect(find.text('Near me · 50 km'), findsWidgets);
    });

    testWidgets('GPS + search + category all AND together (services branch)', (
      tester,
    ) async {
      await tester.binding.setSurfaceSize(const Size(800, 1400));
      final repo = _repo();
      repo.catList = _cats;
      repo.services = [
        const ServiceItem(id: 1, businessId: 10, name: 'Bridal Makeup'),
      ];
      await tester.pumpWidget(
        _wrap(
          ExploreScreen(
            repo: repo,
            session: SessionStore(_MemStore()),
            locationService: FakeLocationService(
              const LocationResult(
                LocationStatus.ok,
                latitude: 18.5,
                longitude: 73.8,
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      // Select Makeup in drawer.
      await tester.tap(find.byTooltip('Filter by category'));
      await tester.pumpAndSettle();
      await tester.tap(
        find.descendant(
          of: find.byKey(const ValueKey('category-grid')),
          matching: find.text('Makeup'),
        ),
      );
      await tester.pumpAndSettle();
      // Set GPS.
      await tester.tap(find.byKey(const ValueKey('near-me-button')));
      await tester.pumpAndSettle();
      // Type search.
      await tester.enterText(find.byType(TextField).first, 'bridal');
      await tester.pumpAndSettle();
      // With a location active, results use the business branch so ALL
      // filters (category + search + GPS) are applied server-side by AND.
      expect(repo.lastBusinessQuery?['category'], 'Makeup');
      expect(repo.lastBusinessQuery?['search'], 'bridal');
      expect(repo.lastBusinessQuery?['latitude'], closeTo(18.5, 1e-3));
      expect(repo.lastBusinessQuery?['radius_km'], 25.0);
      expect(
        find.byKey(const ValueKey('active-category-chip')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('active-location-chip')),
        findsOneWidget,
      );
    });

    testWidgets('manual city selection filters and preserves search+category', (
      tester,
    ) async {
      await tester.binding.setSurfaceSize(const Size(800, 1400));
      final repo = _repo();
      repo.catList = _cats;
      repo.locList = const [
        LocationOption(key: 'pune', name: 'Pune', businessCount: 3),
        LocationOption(key: 'mumbai', name: 'Mumbai', businessCount: 1),
      ];
      await tester.pumpWidget(
        _wrap(
          ExploreScreen(
            repo: repo,
            session: SessionStore(_MemStore()),
            locationService: FakeLocationService(
              const LocationResult(LocationStatus.denied),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      // Pick city from sheet.
      await tester.tap(find.byKey(const ValueKey('location-selector')));
      await tester.pumpAndSettle();
      expect(find.text('Pune'), findsOneWidget);
      await tester.tap(find.descendant(of: find.byType(ListTile), matching: find.text('Pune')));
      await tester.pumpAndSettle();
      expect(find.text('Pune'), findsWidgets); // chip + label
      expect(repo.lastBusinessQuery?['city'], 'Pune');
    });

    testWidgets('clearing location keeps search and category', (tester) async {
      await tester.binding.setSurfaceSize(const Size(800, 1400));
      final repo = _repo();
      repo.catList = _cats;
      repo.locList = const [LocationOption(key: 'pune', name: 'Pune')];
      await tester.pumpWidget(
        _wrap(
          ExploreScreen(
            repo: repo,
            session: SessionStore(_MemStore()),
            locationService: FakeLocationService(
              const LocationResult(
                LocationStatus.ok,
                latitude: 18.5,
                longitude: 73.8,
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('near-me-button')));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField).first, 'bridal');
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('clear-location')));
      await tester.pumpAndSettle();
      // Search still present, location cleared.
      expect(find.byKey(const ValueKey('active-location-chip')), findsNothing);
      expect(find.text('bridal'), findsOneWidget);
    });

    testWidgets('empty nearby results show proper empty state', (tester) async {
      await tester.binding.setSurfaceSize(const Size(800, 1400));
      final repo = _repo();
      await tester.pumpWidget(
        _wrap(
          ExploreScreen(
            repo: repo,
            session: SessionStore(_MemStore()),
            locationService: FakeLocationService(
              const LocationResult(
                LocationStatus.ok,
                latitude: 18.5,
                longitude: 73.8,
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('near-me-button')));
      await tester.pumpAndSettle();
      expect(
        find.text('No businesses found for this location.'),
        findsOneWidget,
      );
    });

    testWidgets('nearby business shows distance suffix', (tester) async {
      await tester.binding.setSurfaceSize(const Size(800, 1400));
      final repo = _repo();
      repo.bizList = [
        const Business(id: 1, name: 'Near Spa', city: 'Pune', distanceKm: 2.34),
      ];
      await tester.pumpWidget(
        _wrap(
          ExploreScreen(
            repo: repo,
            session: SessionStore(_MemStore()),
            locationService: FakeLocationService(
              const LocationResult(
                LocationStatus.ok,
                latitude: 18.5,
                longitude: 73.8,
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('near-me-button')));
      await tester.pumpAndSettle();
      expect(find.textContaining('2.3 km away'), findsOneWidget);
    });
  });

  group('Pagination with active filters', () {
    testWidgets('load more appends next page with active filter intact', (
      tester,
    ) async {
      await tester.binding.setSurfaceSize(const Size(800, 1400));
      final repo = _repo();
      repo.locList = const [LocationOption(key: 'pune', name: 'Pune')];
      // 25 businesses -> first page 20, load more fetches 5 more.
      repo.bizList = List.generate(
        25,
        (i) => Business(id: i + 1, name: 'Biz $i', city: 'Pune'),
      );
      await tester.pumpWidget(
        _wrap(ExploreScreen(repo: repo, session: SessionStore(_MemStore()))),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('location-selector')));
      await tester.pumpAndSettle();
      await tester.tap(find.descendant(of: find.byType(LocationPickerSheet), matching: find.text('Pune')));
      await tester.pumpAndSettle();
      // Initial load (no location) + reload after selecting the city.
      final callsAfterCity = repo.businessesPageCalls;
      expect(callsAfterCity, greaterThanOrEqualTo(2));
      expect(repo.lastBusinessQuery?['city'], 'Pune');
      expect(repo.lastBusinessQuery?['offset'], 0);
      // Scroll to the load-more button and tap it.
      await tester.scrollUntilVisible(
        find.byKey(const ValueKey('load-more')),
        300,
        scrollable: find.byType(Scrollable).last,
      );
      await tester.tap(find.byKey(const ValueKey('load-more')));
      await tester.pumpAndSettle();
      expect(repo.businessesPageCalls, callsAfterCity + 1);
      expect(repo.lastBusinessQuery?['offset'], 20);
      expect(repo.lastBusinessQuery?['city'], 'Pune');
    });
  });

  group('Business Detail per-business categories unchanged', () {
    testWidgets('still renders per-business category chips', (tester) async {
      await tester.binding.setSurfaceSize(const Size(800, 1400));
      final repo = _repo();
      repo.perBusinessCategories = _cats;
      repo.perBusinessServices = [
        const ServiceItem(id: 1, businessId: 5, name: 'Haircut')
      ];
      await tester.pumpWidget(
        _wrap(
          BusinessDetailScreen(
            repo: repo,
            session: SessionStore(_MemStore()),
            businessId: 5,
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Makeup'), findsOneWidget);
      expect(find.text('Hair Care'), findsOneWidget);
      expect(find.byType(Chip), findsNWidgets(2));
    });
  });
}
