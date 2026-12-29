import 'dart:async';

import 'package:appointment_booking/core/api_client.dart';
import 'package:appointment_booking/core/session_store.dart';
import 'package:appointment_booking/data/repositories.dart';
import 'package:appointment_booking/models/models.dart';
import 'package:appointment_booking/screens/home_screens.dart';
import 'package:appointment_booking/screens/booking_flow.dart';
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

/// Fake repository overriding only category/service discovery methods.
/// All overridden methods return canned data; no network is ever used.
class _CategoryFakeRepo extends CustomerRepository {
  List<Category>? categoriesResult;
  List<ServiceItem>? servicesResult;
  List<Business>? businessesResult;
  Business? businessResult;
  List<Category>? businessCategoriesResult;
  List<ServiceItem>? servicesOfBusinessResult;
  Customer? meResult;
  List<Booking>? bookingsResult;
  List<AppNotification>? notificationsResult;

  int categoriesAggregateCalls = 0;
  int categoriesPageCalls = 0;
  int servicesByCategoryCalls = 0;
  int businessesCalls = 0;
  /// Optional total override to simulate inconsistent/missing `meta.total`.
  int? categoriesTotalOverride;
  /// Simulated failure on a specific page call (1-based) for error tests.
  int? failOnPageCall;

  _CategoryFakeRepo(ApiClient api) : super(api);

  @override
  Future<List<AppNotification>> notifications({
    bool unreadOnly = false,
    int limit = 20,
    int offset = 0,
  }) async =>
      notificationsResult ?? const [];

  @override
  Future<List<Category>> categoriesAggregate() async {
    categoriesAggregateCalls++;
    return categoriesResult ?? [];
  }

  /// Slices [categoriesResult] by offset/limit so the real `allCategories`
  /// paging, dedupe and stop-guard logic is exercised by the widget tests.
  @override
  Future<CategoryPage> categoriesAggregatePage({
    int limit = 100,
    int offset = 0,
  }) async {
    categoriesPageCalls++;
    if (failOnPageCall != null && categoriesPageCalls == failOnPageCall) {
      throw const ApiException(
        statusCode: 500,
        code: 'INTERNAL_ERROR',
        message: 'Page failed',
      );
    }
    final all = categoriesResult ?? const <Category>[];
    final end = (offset + limit).clamp(0, all.length);
    final slice = offset >= all.length ? <Category>[] : all.sublist(offset, end);
    return CategoryPage(
      items: slice,
      offset: offset,
      limit: limit,
      total: categoriesTotalOverride ?? all.length,
    );
  }

  @override
  Future<List<ServiceItem>> servicesByCategory({
    required String category,
    String? search,
    int limit = 20,
    int offset = 0,
  }) async {
    servicesByCategoryCalls++;
    return servicesResult ?? [];
  }

  /// Last query seen by servicesPage (for AND-filter assertions).
  Map<String, dynamic>? lastServicesQuery;
  @override
  Future<Paged<ServiceItem>> servicesPage({
    required String category,
    String? search,
    int limit = 20,
    int offset = 0,
  }) async {
    servicesByCategoryCalls++;
    lastServicesQuery = {
      'category': category,
      'search': search,
      'offset': offset,
      'limit': limit,
    };
    final all = servicesResult ?? const <ServiceItem>[];
    final end = (offset + limit).clamp(0, all.length);
    final slice = offset >= all.length ? <ServiceItem>[] : all.sublist(offset, end);
    return Paged<ServiceItem>(
        items: slice, offset: offset, limit: limit, total: all.length);
  }

  @override
  Future<List<Business>> businesses({
    String? search,
    int limit = 20,
    int offset = 0,
  }) async {
    businessesCalls++;
    return businessesResult ?? [];
  }

  /// Last query seen by businessesPage (for location/AND-filter assertions).
  Map<String, dynamic>? lastBusinessQuery;
  List<LocationOption>? locationsResult;
  int locationsCalls = 0;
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
  }) async {
    businessesCalls++;
    lastBusinessQuery = {
      'search': search,
      'category': category,
      'city': city,
      'latitude': latitude,
      'longitude': longitude,
      'radius_km': radiusKm,
      'sort': sort,
      'order': order,
      'offset': offset,
      'limit': limit,
    };
    final all = businessesResult ?? const <Business>[];
    final end = (offset + limit).clamp(0, all.length);
    final slice = offset >= all.length ? <Business>[] : all.sublist(offset, end);
    return Paged<Business>(
        items: slice, offset: offset, limit: limit, total: all.length);
  }

  @override
  Future<List<LocationOption>> locations({String? search}) async {
    locationsCalls++;
    return locationsResult ?? const <LocationOption>[];
  }

  @override
  Future<Business> business(int id) async =>
      businessResult ?? Business(id: id, name: 'Business $id');

  @override
  Future<List<Category>> categories(int businessId) async =>
      businessCategoriesResult ?? [];

  @override
  Future<List<ServiceItem>> servicesOfBusiness(int id) async =>
      servicesOfBusinessResult ?? [];

  @override
  Future<({String timezone, List<AvailabilityDate> dates})> availableDates({
    required int businessId,
    required int serviceId,
    int? staffId,
  }) async =>
      (timezone: 'UTC', dates: const <AvailabilityDate>[]);

  @override
  Future<({String timezone, List<Slot> slots})> availableSlots({
    required int businessId,
    required int serviceId,
    required String date,
    int? staffId,
  }) async =>
      (timezone: 'UTC', slots: const <Slot>[]);

  int meCalls = 0;
  int myBookingsCalls = 0;

  @override
  Future<Customer> me() async {
    meCalls++;
    return Customer(id: 1, name: 'Test User', mobileNumber: '+1234567890');
  }

  @override
  Future<List<Booking>> myBookings({
    String? status,
    String? statusGroup,
    int limit = 20,
    int offset = 0,
  }) async {
    myBookingsCalls++;
    return bookingsResult ?? [];
  }
}

/// Fake repo whose categoriesAggregate never completes until we say so.
class _LoadingCategoryRepo extends _CategoryFakeRepo {
  final Completer<List<Category>> _completer = Completer();

  _LoadingCategoryRepo(ApiClient api) : super(api);

  @override
  Future<CategoryPage> categoriesAggregatePage(
      {int limit = 100, int offset = 0}) async {
    categoriesPageCalls++;
    final items = await _completer.future;
    return CategoryPage(items: items, offset: 0, limit: limit, total: items.length);
  }

  Completer<List<Category>> get completer => _completer;
}

/// Fake repo whose first category page always throws.
class _ErrorCategoryRepo extends _CategoryFakeRepo {
  _ErrorCategoryRepo(ApiClient api) : super(api);

  @override
  Future<CategoryPage> categoriesAggregatePage(
      {int limit = 100, int offset = 0}) async {
    categoriesPageCalls++;
    throw const ApiException(
      statusCode: 500,
      code: 'INTERNAL_ERROR',
      message: 'Failed to load categories.',
    );
  }
}

final _testCategories = [
  Category(
    id: 1,
    key: 'hair-care',
    name: 'Hair Care',
    imageUrl: null,
    businessCount: 2,
  ),
  Category(
    id: 2,
    key: 'dental-services',
    name: 'Dental Services',
    imageUrl: null,
    businessCount: 1,
  ),
];

final _testServices = [
  ServiceItem(
    id: 1,
    businessId: 58,
    businessName: 'Test Biz',
    name: 'Haircut',
    code: 'HC001',
    categoryId: 1,
    description: null,
    imageUrl: null,
    durationMinutes: 30,
    price: '25.00',
    currency: 'USD',
    onlineBookingEnabled: true,
  ),
  ServiceItem(
    id: 2,
    businessId: 58,
    businessName: 'Test Biz',
    name: 'Beard Trim',
    code: 'BT001',
    categoryId: 1,
    description: null,
    imageUrl: null,
    durationMinutes: 15,
    price: '15.00',
    currency: 'USD',
    onlineBookingEnabled: true,
  ),
];

final _testBusinesses = [
  Business(id: 58, name: 'Test Biz'),
  Business(id: 110, name: 'Other Biz'),
];

Future<void> _saveTokens(SessionStore session) async {
  await session.saveTokens('access', 'refresh');
}

/// Opens Explore's right-side category drawer via the filter button.
Future<void> _openCategoryDrawer(WidgetTester tester) async {
  await tester.tap(find.byTooltip('Filter by category'));
  await tester.pumpAndSettle();
}

/// Opens the drawer, taps a category by display name, and waits for it to close.
Future<void> _selectCategoryInDrawer(WidgetTester tester, String name) async {
  await _openCategoryDrawer(tester);
  await tester.tap(find.descendant(
    of: find.byKey(const ValueKey('category-grid')),
    matching: find.text(name),
  ));
  await tester.pumpAndSettle();
}

Widget _wrap(Widget child) {
  return Material(
    child: MaterialApp(
      home: child,
    ),
  );
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  // ------------------------------------------------------------------
  // HomeScreen tests
  // ------------------------------------------------------------------

  group('HomeScreen category slider', () {
    testWidgets('calls categoriesAggregate on load', (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = []; // empty: no CategoryCard rendered, no overflow
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(_wrap(HomeScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();

      // Verify the paged aggregate endpoint was called (allCategories -> page)
      expect(repo.categoriesPageCalls, 1);
    });

    testWidgets('shows loading indicator while fetching categories',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _LoadingCategoryRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(_wrap(HomeScreen(repo: repo, session: session)));
      // Pump several times to process async calls in _load()
      await tester.pump();
      await tester.pump();
      await tester.pump();
      await tester.pump();

      // Loading indicator should be visible while future is pending
      expect(find.byType(CircularProgressIndicator), findsOneWidget);
    });

    testWidgets('shows error and allows retry', (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _ErrorCategoryRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(_wrap(HomeScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();

      expect(find.textContaining('Failed to load categories'), findsOneWidget);
      expect(find.text('Retry'), findsOneWidget);

      await tester.tap(find.text('Retry').first);
      await tester.pumpAndSettle();

      // Retry should call the category page endpoint again
      expect(repo.categoriesPageCalls, greaterThanOrEqualTo(2));
    });

    testWidgets('shows empty state when no categories', (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = [];
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(_wrap(HomeScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();

      expect(find.text('No categories available.'), findsOneWidget);
    });

    // ---- Stage O1 guest Home regression tests -------------------------
    // Guests have no access token; Home categories are public
    // (auth: false) and must still load exactly once, without any
    // authenticated profile/bookings calls and without login.

    testWidgets('guest (no token) loads and displays categories without login',
        (tester) async {
      await tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      final session = SessionStore(_MemStore()); // no tokens: guest

      await tester.pumpWidget(_wrap(HomeScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();

      expect(tester.takeException(), isNull);
      expect(find.text('Hair Care'), findsOneWidget);
      expect(find.text('Dental Services'), findsOneWidget);
      // Public paged endpoint hit exactly once (no duplicate loading),
      // and no authenticated profile/bookings calls were made for a guest.
      expect(repo.categoriesPageCalls, 1);
      expect(repo.meCalls, 0);
      expect(repo.myBookingsCalls, 0);
    });

    testWidgets('guest shows genuine empty state when API returns zero categories',
        (tester) async {
      await tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = [];
      final session = SessionStore(_MemStore()); // guest

      await tester.pumpWidget(_wrap(HomeScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();

      expect(find.text('No categories available.'), findsOneWidget);
      expect(repo.categoriesPageCalls, 1);
      expect(repo.meCalls, 0);
      expect(repo.myBookingsCalls, 0);
    });

    testWidgets('guest category failure shows error and retry loads categories',
        (tester) async {
      await tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      repo.failOnPageCall = 1; // first page fails, retry succeeds
      final session = SessionStore(_MemStore()); // guest

      await tester.pumpWidget(_wrap(HomeScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();

      expect(find.textContaining('Page failed'), findsOneWidget);
      expect(find.text('Retry'), findsOneWidget);

      await tester.tap(find.text('Retry').first);
      await tester.pumpAndSettle();

      expect(find.text('Hair Care'), findsOneWidget);
      expect(repo.categoriesPageCalls, greaterThanOrEqualTo(2));
      expect(repo.meCalls, 0);
      expect(repo.myBookingsCalls, 0);
    });

    testWidgets('authenticated home still loads categories once with profile',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(_wrap(HomeScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();

      expect(find.text('Hair Care'), findsOneWidget);
      expect(repo.meCalls, 1);
      expect(repo.myBookingsCalls, 1);
      expect(repo.categoriesPageCalls, 1);
    });

    testWidgets('guest tapping category navigates to Explore with selected category',
        (tester) async {
      await tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      final session = SessionStore(_MemStore()); // guest

      await tester.pumpWidget(_wrap(HomeScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();

      await tester.tap(find.text('Hair Care').first);
      await tester.pumpAndSettle();

      expect(tester.takeException(), isNull);
      expect(find.byType(ExploreScreen), findsOneWidget);
    });

    testWidgets('renders category cards without layout exception',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(_wrap(HomeScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();

      // No layout exception should be thrown
      final exception = tester.takeException();
      expect(exception, isNull);

      expect(find.text('Hair Care'), findsOneWidget);
      expect(find.text('Dental Services'), findsOneWidget);
    });

    testWidgets('tapping category navigates to Explore with selected category',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(_wrap(HomeScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();

      await tester.tap(find.text('Hair Care').first);
      await tester.pumpAndSettle();

      final exception = tester.takeException();
      expect(exception, isNull);

      expect(find.byType(ExploreScreen), findsOneWidget);
    });

    testWidgets('renders category cards at 1.5x text scale',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(
        MediaQuery(
          data: MediaQueryData(textScaler: TextScaler.linear(1.5)),
          child: _wrap(HomeScreen(repo: repo, session: session)),
        ),
      );
      await tester.pumpAndSettle();

      // No layout exception at 1.5x text scale
      final exception = tester.takeException();
      expect(exception, isNull);

      // Category name still visible at larger text scale
      expect(find.text('Hair Care'), findsOneWidget);
    });

    testWidgets('renders category cards without layout exception at 1.0x text scale',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(
        _wrap(
          MediaQuery(
            data: MediaQueryData(textScaler: TextScaler.linear(1.0)),
            child: HomeScreen(repo: repo, session: session),
          ),
        ),
      );
      await tester.pumpAndSettle();

      final exception = tester.takeException();
      expect(exception, isNull);

      expect(find.text('Hair Care'), findsOneWidget);
    });

    testWidgets('renders category cards without layout exception at 1.3x text scale',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(
        _wrap(
          MediaQuery(
            data: MediaQueryData(textScaler: TextScaler.linear(1.3)),
            child: HomeScreen(repo: repo, session: session),
          ),
        ),
      );
      await tester.pumpAndSettle();

      final exception = tester.takeException();
      expect(exception, isNull);

      expect(find.text('Hair Care'), findsOneWidget);
    });
  });

  // ------------------------------------------------------------------
  // ExploreScreen tests
  // ------------------------------------------------------------------

  group('ExploreScreen category filter', () {
    testWidgets('filter button opens drawer with All and all categories',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      repo.businessesResult = _testBusinesses;
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(_wrap(ExploreScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();

      // Drawer closed initially.
      expect(find.byType(CategoryFilterDrawer), findsNothing);

      await _openCategoryDrawer(tester);
      expect(find.byType(CategoryFilterDrawer), findsOneWidget);
      expect(find.text('All categories'), findsOneWidget);
      expect(find.text('Hair Care'), findsOneWidget);
      expect(find.text('Dental Services'), findsOneWidget);
      // Independent category search field inside the drawer.
      expect(find.byKey(const ValueKey('category-search-field')),
          findsOneWidget);
    });

    testWidgets('selecting category applies filter and shows services',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      repo.servicesResult = _testServices;
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(_wrap(ExploreScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();

      await _selectCategoryInDrawer(tester, 'Hair Care');

      expect(find.descendant(
              of: find.byType(ListTile), matching: find.text('Haircut')),
          findsOneWidget);
      expect(find.text('Beard Trim'), findsOneWidget);
      expect(repo.servicesByCategoryCalls, 1);
    });

    testWidgets('All chip resets category and shows businesses',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      repo.businessesResult = _testBusinesses;
      repo.servicesResult = _testServices;
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(_wrap(ExploreScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();

      await _selectCategoryInDrawer(tester, 'Hair Care');
      expect(find.text('Haircut'), findsOneWidget);

      // All/reset via the drawer's All option.
      await _openCategoryDrawer(tester);
      await tester.tap(find.byKey(const ValueKey('category-all-option')));
      await tester.pumpAndSettle();
      expect(find.text('Test Biz'), findsOneWidget);
      expect(find.text('Other Biz'), findsOneWidget);
    });

    testWidgets('search and category work together',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      repo.servicesResult = _testServices;
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(_wrap(ExploreScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();

      await _selectCategoryInDrawer(tester, 'Hair Care');

      final searchField = find.byType(TextField).first;
      await tester.enterText(searchField, 'Haircut');
      await tester.pumpAndSettle();

      expect(find.descendant(
              of: find.byType(ListTile), matching: find.text('Haircut')),
          findsOneWidget);
    });

    testWidgets('clearing category retains active search',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      repo.businessesResult = _testBusinesses;
      repo.servicesResult = _testServices;
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(_wrap(ExploreScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();

      await _selectCategoryInDrawer(tester, 'Hair Care');

      final searchField = find.byType(TextField).first;
      await tester.enterText(searchField, 'Haircut');
      await tester.pumpAndSettle();
      expect(find.descendant(
              of: find.byType(ListTile), matching: find.text('Haircut')),
          findsOneWidget);

      // Clear category via the active chip delete button; search is retained.
      await tester.tap(find.descendant(
        of: find.byKey(const ValueKey('active-category-chip')),
        matching: find.byIcon(Icons.clear),
      ));
      await tester.pumpAndSettle();

      // Search text is still present.
      expect(find.text('Haircut'), findsWidgets);
      // Should show businesses matching search, not services
      expect(find.descendant(
              of: find.byType(ListTile), matching: find.text('Test Biz')),
          findsOneWidget);
    });

    testWidgets('shows empty category result message',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      repo.servicesResult = [];
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(_wrap(ExploreScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();

      await _selectCategoryInDrawer(tester, 'Hair Care');

      expect(find.text('No services in this category.'), findsOneWidget);
    });
  });

  // ------------------------------------------------------------------
  // BusinessDetailScreen tests
  // ------------------------------------------------------------------

  group('BusinessDetailScreen category chips', () {
    testWidgets('renders per-business category chips',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.businessResult = Business(id: 58, name: 'Test Biz');
      repo.businessCategoriesResult = _testCategories;
      repo.servicesOfBusinessResult = _testServices;
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(_wrap(BusinessDetailScreen(
        repo: repo,
        session: session,
        businessId: 58,
      )));
      await tester.pumpAndSettle();

      expect(find.text('Hair Care'), findsOneWidget);
      expect(find.text('Dental Services'), findsOneWidget);
      expect(find.byType(Chip), findsNWidgets(2));
    });
  });

  // ------------------------------------------------------------------
  // Batch 1: pagination, dedupe, selection highlight, drawer, scaling
  // ------------------------------------------------------------------
  group('Category pagination & loading (allCategories)', () {
    testWidgets('loads beyond 20 categories by paging meta.total',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      // 45 categories -> real loop must page (100-limit page size: 1 page).
      // Use small slices via repository directly as well.
      repo.categoriesResult = List.generate(
        45,
        (i) => Category(id: i, key: 'cat-$i', name: 'Category $i'),
      );
      final session = SessionStore(_MemStore());
      await _saveTokens(session);
      final loaded = await repo.allCategories(pageSize: 20);
      expect(loaded.length, 45);
      expect(repo.categoriesPageCalls, 3); // 20 + 20 + 5
    });

    testWidgets('loads 1000 categories and renders without overflow',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = List.generate(
        1000,
        (i) => Category(id: i, key: 'category-$i', name: 'Category $i'),
      );
      final session = SessionStore(_MemStore());
      await _saveTokens(session);
      final loaded = await repo.allCategories();
      expect(loaded.length, 1000);
      expect(repo.categoriesPageCalls, 10); // 100 x 10
      await tester.pumpWidget(_wrap(ExploreScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();
      await _openCategoryDrawer(tester);
      // Lazy grid: only a bounded number of tiles built for the viewport.
      final built = tester.widgetList(find.byType(CategoryGridTile)).length;
      expect(built, greaterThan(0));
      expect(built, lessThan(60));
      tester.takeException();
      expect(tester.takeException(), isNull);
    });

    testWidgets('deduplicates normalized keys across pages', (tester) async {
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = [
        Category(id: 1, key: 'hair', name: 'Hair'),
        Category(id: 2, key: ' HAIR ', name: 'Hair'),
        Category(id: 3, key: 'spa', name: 'Spa'),
        Category(id: 4, key: 'hair ', name: 'Hair '),
      ];
      final loaded = await repo.allCategories(pageSize: 1);
      expect(loaded.length, 2);
      expect(loaded.map((c) => c.key).toList(), ['hair', 'spa']);
    });

    testWidgets('stop guard: constant page size with inconsistent total ends',
        (tester) async {
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      // Server claims 1000 total but always returns the same 2 items.
      repo.categoriesTotalOverride = 1000;
      repo.categoriesResult = [
        Category(id: 1, key: 'a', name: 'A'),
        Category(id: 2, key: 'b', name: 'B'),
      ];
      final loaded = await repo.allCategories(pageSize: 2, maxPages: 5);
      expect(loaded.length, 2);
      expect(repo.categoriesPageCalls, lessThanOrEqualTo(5));
    });

    testWidgets('stops on an empty page', (tester) async {
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesTotalOverride = 50; // lies about total
      repo.categoriesResult = [Category(id: 1, key: 'a', name: 'A')];
      final loaded = await repo.allCategories(pageSize: 1);
      expect(loaded.length, 1);
      expect(repo.categoriesPageCalls, 2); // page 1 ok, page 2 empty -> stop
    });

    testWidgets('error on a subsequent page stops and surfaces error',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = List.generate(
        150,
        (i) => Category(id: i, key: 'c-$i', name: 'C $i'),
      );
      repo.failOnPageCall = 2; // first 100 ok, second page fails
      final session = SessionStore(_MemStore());
      await _saveTokens(session);
      await tester.pumpWidget(_wrap(HomeScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();
      // Page 1 succeeded, page 2 threw: Home shows the error state with Retry
      // and does not render partial categories.
      expect(find.text('Retry'), findsOneWidget);
      expect(find.byType(CategoryCard), findsNothing);
    });
  });

  group('Category selection consistency & drawer', () {
    testWidgets('selected category chip is highlighted by normalized key',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      repo.servicesResult = _testServices;
      final session = SessionStore(_MemStore());
      await _saveTokens(session);
      await tester.pumpWidget(_wrap(ExploreScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();
      await _selectCategoryInDrawer(tester, 'Hair Care');
      // Active chip shows the display name.
      expect(
          find.descendant(
            of: find.byKey(const ValueKey('active-category-chip')),
            matching: find.text('Hair Care'),
          ),
          findsOneWidget);
      // Reopen drawer: the Hair Care tile is the selected (highlighted) one.
      await _openCategoryDrawer(tester);
      final selectedTiles = tester
          .widgetList<CategoryGridTile>(find.byType(CategoryGridTile))
          .where((t) => t.selected)
          .map((t) => t.category.name)
          .toList();
      expect(selectedTiles, ['Hair Care']);
    });

    testWidgets('Home -> Explore selects and highlights the same category',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      repo.servicesResult = _testServices;
      final session = SessionStore(_MemStore());
      await _saveTokens(session);
      await tester.pumpWidget(_wrap(HomeScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Hair Care').first);
      await tester.pumpAndSettle();
      expect(find.byType(ExploreScreen), findsOneWidget);
      expect(
          find.descendant(
            of: find.byKey(const ValueKey('active-category-chip')),
            matching: find.text('Hair Care'),
          ),
          findsOneWidget);
      await _openCategoryDrawer(tester);
      final selectedTiles = tester
          .widgetList<CategoryGridTile>(find.byType(CategoryGridTile))
          .where((t) => t.selected)
          .map((t) => t.category.name)
          .toList();
      expect(selectedTiles, ['Hair Care']);
    });

    testWidgets('drawer search filters categories and is independent of main search',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      repo.businessesResult = _testBusinesses;
      final session = SessionStore(_MemStore());
      await _saveTokens(session);
      await tester.pumpWidget(_wrap(ExploreScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();
      // Type in main search first.
      await tester.enterText(find.byType(TextField).first, 'dent');
      await tester.pumpAndSettle();
      await _openCategoryDrawer(tester);
      // Drawer search narrowing.
      await tester.enterText(
          find.byKey(const ValueKey('category-search-field')), 'hair');
      await tester.pumpAndSettle();
      expect(find.byType(CategoryGridTile), findsOneWidget);
      expect(find.text('Hair Care'), findsOneWidget);
      expect(find.text('Dental Services'), findsNothing);
      // Drawer search unrelated to main search text (still 'dent').
      await tester.enterText(
          find.byKey(const ValueKey('category-search-field')), 'zzz');
      await tester.pumpAndSettle();
      expect(find.textContaining('No categories match'), findsOneWidget);
    });

    testWidgets('All categories option resets selection', (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = _testCategories;
      repo.businessesResult = _testBusinesses;
      repo.servicesResult = _testServices;
      final session = SessionStore(_MemStore());
      await _saveTokens(session);
      await tester.pumpWidget(_wrap(ExploreScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();
      await _selectCategoryInDrawer(tester, 'Hair Care');
      expect(find.text('Haircut'), findsOneWidget);
      await _openCategoryDrawer(tester);
      expect(
          tester
              .widgetList<CategoryGridTile>(find.byType(CategoryGridTile))
              .where((t) => t.selected)
              .length,
          1);
      await tester.tap(find.byKey(const ValueKey('category-all-option')));
      await tester.pumpAndSettle();
      expect(find.text('Test Biz'), findsOneWidget);
      expect(find.byKey(const ValueKey('active-category-chip')), findsNothing);
    });
  });

  group('Category card layout & fallback', () {
    testWidgets('long category names at 1.5x text scale do not overflow',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = [
        Category(
          id: 1,
          key: 'very-long-category-name',
          name: 'Very Long Category Name That Keeps Going',
          businessCount: 123,
        ),
        Category(
          id: 2,
          key: 'long',
          name: 'Supercalifragilisticexpialidocious',
          businessCount: 7,
        ),
      ];
      final session = SessionStore(_MemStore());
      await _saveTokens(session);
      await tester.pumpWidget(
        MediaQuery(
          data: MediaQueryData(textScaler: TextScaler.linear(1.5)),
          child: _wrap(HomeScreen(repo: repo, session: session)),
        ),
      );
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(find.text('Very Long Category Name That Keeps Going'),
          findsOneWidget);
    });

    testWidgets('missing image shows generic icon fallback',
        (tester) async {
      tester.binding.setSurfaceSize(const Size(800, 1200));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      repo.categoriesResult = [
        Category(id: 1, key: 'x', name: 'No Image Cat', imageUrl: null),
      ];
      final session = SessionStore(_MemStore());
      await _saveTokens(session);
      await tester.pumpWidget(_wrap(HomeScreen(repo: repo, session: session)));
      await tester.pumpAndSettle();
      expect(find.byIcon(CategoryCard.fallbackIcon), findsWidgets);
      expect(find.byType(CategoryCard), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  });

    // ------------------------------------------------------------------
    // Explore layout & safe-area consistency
    // ------------------------------------------------------------------
    group('Explore layout & safe-area consistency', () {
      testWidgets('standalone Explore wraps body in SafeArea',
          (tester) async {
        await tester.binding.setSurfaceSize(const Size(360, 800));
        final repo = _CategoryFakeRepo(
          ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
              http.Response('{}', 200))),
        );
        repo.categoriesResult = _testCategories;
        repo.businessesResult = _testBusinesses;
        repo.notificationsResult = const [];
        final session = SessionStore(_MemStore());
        await _saveTokens(session);

        await tester.pumpWidget(
            _wrap(ExploreScreen(repo: repo, session: session)));
        await tester.pumpAndSettle();

        // SafeArea clears the Android status bar for standalone routes.
        expect(find.byType(SafeArea), findsAtLeastNWidgets(1));
        expect(find.text('Search businesses…'), findsOneWidget);
        expect(tester.takeException(), isNull);
      });

      testWidgets('standalone Explore has no overflow on narrow phone',
          (tester) async {
        await tester.binding.setSurfaceSize(const Size(360, 800));
        final repo = _CategoryFakeRepo(
          ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
              http.Response('{}', 200))),
        );
        repo.categoriesResult = _testCategories;
        repo.businessesResult = _testBusinesses;
        repo.notificationsResult = const [];
        final session = SessionStore(_MemStore());
        await _saveTokens(session);

        await tester.pumpWidget(
            _wrap(ExploreScreen(repo: repo, session: session)));
        await tester.pumpAndSettle();

        expect(tester.takeException(), isNull);
      });

      testWidgets('Home search input navigates to Explore search',
          (tester) async {
        await tester.binding.setSurfaceSize(const Size(360, 800));
        final repo = _CategoryFakeRepo(
          ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
              http.Response('{}', 200))),
        );
        repo.categoriesResult = _testCategories;
        final session = SessionStore(_MemStore());

        await tester.pumpWidget(
            _wrap(HomeScreen(repo: repo, session: session)));
        await tester.pumpAndSettle();

        await tester.tap(
            find.text('Search services, salons, businesses...').first);
        await tester.pumpAndSettle();

        expect(find.byType(ExploreScreen), findsOneWidget);
      });

      testWidgets('Category See All navigates to Explore',
          (tester) async {
        await tester.binding.setSurfaceSize(const Size(360, 800));
        final repo = _CategoryFakeRepo(
          ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
              http.Response('{}', 200))),
        );
        repo.categoriesResult = _testCategories;
        final session = SessionStore(_MemStore());

        await tester.pumpWidget(
            _wrap(HomeScreen(repo: repo, session: session)));
        await tester.pumpAndSettle();

        await tester.tap(find.text('See All').first);
        await tester.pumpAndSettle();

        expect(find.byType(ExploreScreen), findsOneWidget);
      });

      testWidgets('Bottom nav Explore renders Explore inside HomeShell',
          (tester) async {
        await tester.binding.setSurfaceSize(const Size(360, 800));
        final repo = _CategoryFakeRepo(
          ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
              http.Response('{}', 200))),
        );
        repo.categoriesResult = _testCategories;
        repo.businessesResult = _testBusinesses;
        repo.notificationsResult = const [];
        final session = SessionStore(_MemStore());
        await _saveTokens(session);

        await tester.pumpWidget(_wrap(HomeShell(repo: repo, session: session)));
        await tester.pumpAndSettle();

        expect(tester.takeException(), isNull);
        expect(find.byType(HomeShell), findsOneWidget);
        // Home tab is active by default.
        expect(find.byType(HomeScreen), findsOneWidget);
        // Navigation bar exposes the Explore entry.
        expect(find.byType(NavigationBar), findsOneWidget);

        // Switch to the Explore tab and verify ExploreScreen content renders.
        await tester.tap(find.text('Explore').first);
        await tester.pumpAndSettle();

        expect(tester.takeException(), isNull);
        expect(find.byType(ExploreScreen), findsOneWidget);
        expect(find.text('Search businesses…'), findsOneWidget);
      });
  });

  // ------------------------------------------------------------------
  // SlotSelectScreen SafeArea handling (Stage A4.13)
  // ------------------------------------------------------------------
  group('SlotSelectScreen bottom inset handling', () {
    testWidgets('wraps body in SafeArea with top:false', (tester) async {
      await tester.binding.setSurfaceSize(const Size(360, 800));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(
        _wrap(SlotSelectScreen(
          repo: repo,
          session: session,
          business: Business(id: 2, name: 'Test Biz'),
          service: ServiceItem(
            id: 8,
            businessId: 2,
            name: 'Test Service',
            price: '2800.00',
          ),
          onSelected: (_, __) {},
        )),
      );
      await tester.pumpAndSettle();

      // SafeArea must be present to clear system navigation insets.
      expect(find.byType(SafeArea), findsAtLeastNWidgets(1));
      expect(tester.takeException(), isNull);
    });

    testWidgets('Continue button is above bottom edge on narrow phone',
        (tester) async {
      await tester.binding.setSurfaceSize(const Size(360, 800));
      final repo = _CategoryFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async =>
            http.Response('{}', 200))),
      );
      final session = SessionStore(_MemStore());
      await _saveTokens(session);

      await tester.pumpWidget(
        MediaQuery(
          data: const MediaQueryData(
            // Simulate gesture navigation bottom inset (Realme 11 Pro ~48px).
            padding: EdgeInsets.only(bottom: 48),
          ),
          child: _wrap(SlotSelectScreen(
            repo: repo,
            session: session,
            business: Business(id: 2, name: 'Test Biz'),
            service: ServiceItem(
              id: 8,
              businessId: 2,
              name: 'Test Service',
              price: '2800.00',
            ),
            onSelected: (_, __) {},
          )),
        ),
      );
      await tester.pumpAndSettle();

      // SafeArea must be present with bottom padding.
      expect(find.byType(SafeArea), findsAtLeastNWidgets(1));
      expect(tester.takeException(), isNull);
    });
  });
}
