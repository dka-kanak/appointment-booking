import 'dart:async';

import 'package:appointment_booking/core/api_client.dart';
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

  int categoriesAggregateCalls = 0;
  int servicesByCategoryCalls = 0;
  int businessesCalls = 0;

  _CategoryFakeRepo(ApiClient api) : super(api);

  @override
  Future<List<Category>> categoriesAggregate() async {
    categoriesAggregateCalls++;
    return categoriesResult ?? [];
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

  @override
  Future<List<Business>> businesses({
    String? search,
    int limit = 20,
    int offset = 0,
  }) async {
    businessesCalls++;
    return businessesResult ?? [];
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
  Future<Customer> me() async =>
      Customer(id: 1, name: 'Test User', mobileNumber: '+1234567890');

  @override
  Future<List<Booking>> myBookings({
    String? status,
    String? statusGroup,
    int limit = 20,
    int offset = 0,
  }) async =>
      bookingsResult ?? [];
}

/// Fake repo whose categoriesAggregate never completes until we say so.
class _LoadingCategoryRepo extends _CategoryFakeRepo {
  final Completer<List<Category>> _completer = Completer();

  _LoadingCategoryRepo(ApiClient api) : super(api);

  @override
  Future<List<Category>> categoriesAggregate() async {
    categoriesAggregateCalls++;
    return _completer.future;
  }

  Completer<List<Category>> get completer => _completer;
}

/// Fake repo whose categoriesAggregate always throws.
class _ErrorCategoryRepo extends _CategoryFakeRepo {
  _ErrorCategoryRepo(ApiClient api) : super(api);

  @override
  Future<List<Category>> categoriesAggregate() async {
    categoriesAggregateCalls++;
    throw ApiException(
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

      // Verify the aggregate endpoint was called
      expect(repo.categoriesAggregateCalls, 1);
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

      // Retry should call categoriesAggregate again
      expect(repo.categoriesAggregateCalls, greaterThanOrEqualTo(2));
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
          data: MediaQueryData(textScaleFactor: 1.5),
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
            data: MediaQueryData(textScaleFactor: 1.0),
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
            data: MediaQueryData(textScaleFactor: 1.3),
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
    testWidgets('renders category chips and All chip',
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

      expect(find.text('All'), findsOneWidget);
      expect(find.text('Hair Care'), findsOneWidget);
      expect(find.text('Dental Services'), findsOneWidget);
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

      await tester.tap(find.text('Hair Care').first);
      await tester.pumpAndSettle();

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

      await tester.tap(find.text('Hair Care').first);
      await tester.pumpAndSettle();
      expect(find.text('Haircut'), findsOneWidget);

      await tester.tap(find.text('All').first);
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

      await tester.tap(find.text('Hair Care').first);
      await tester.pumpAndSettle();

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

      await tester.tap(find.text('Hair Care').first);
      await tester.pumpAndSettle();

      final searchField = find.byType(TextField).first;
      await tester.enterText(searchField, 'Haircut');
      await tester.pumpAndSettle();
      expect(find.descendant(
              of: find.byType(ListTile), matching: find.text('Haircut')),
          findsOneWidget);

      await tester.tap(find.text('All').first);
      await tester.pumpAndSettle();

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

      await tester.tap(find.text('Hair Care').first);
      await tester.pumpAndSettle();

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
}
