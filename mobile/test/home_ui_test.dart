import 'dart:async';

import 'package:appointment_booking/core/api_client.dart';
import 'package:appointment_booking/core/session_store.dart';
import 'package:appointment_booking/data/repositories.dart';
import 'package:appointment_booking/models/models.dart';
import 'package:appointment_booking/screens/home_screens.dart';
import 'package:appointment_booking/screens/account_screens.dart';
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

/// Fake repository for Home screen tests. All methods return canned data;
/// no network is ever used. Call counters let tests assert API reuse.
class _HomeFakeRepo extends CustomerRepository {
  List<Category>? categoriesResult;
  List<ServiceItem>? servicesResult;
  List<Business>? businessesResult;
  Customer? meResult;
  List<Booking>? bookingsResult;
  String? lastServicesCategory;

  int categoriesPageCalls = 0;
  int businessesCalls = 0;
  int servicesByCategoryCalls = 0;
  int meCalls = 0;
  int myBookingsCalls = 0;

  /// When set, [allCategories] waits on this completer before returning.
  Completer<List<Category>>? categoriesCompleter;
  /// When true, [allCategories] throws instead of returning data.
  bool failCategories = false;

  _HomeFakeRepo(ApiClient api) : super(api);

  @override
  Future<List<Category>> allCategories({
    int pageSize = 100,
    int maxPages = 200,
  }) async {
    categoriesPageCalls++;
    if (failCategories) {
      throw const ApiException(
        statusCode: 500,
        code: 'INTERNAL_ERROR',
        message: 'Failed to load categories.',
      );
    }
    if (categoriesCompleter != null) {
      return categoriesCompleter!.future;
    }
    return categoriesResult ?? const <Category>[];
  }

  @override
  Future<List<Business>> businesses({
    String? search,
    int limit = 20,
    int offset = 0,
  }) async {
    businessesCalls++;
    return businessesResult ?? const <Business>[];
  }

  @override
  Future<List<ServiceItem>> servicesByCategory({
    required String category,
    String? search,
    int limit = 20,
    int offset = 0,
  }) async {
    servicesByCategoryCalls++;
    lastServicesCategory = category;
    return servicesResult ?? const <ServiceItem>[];
  }

  @override
  Future<Customer> me() async {
    meCalls++;
    return meResult ??
        const Customer(
          id: 1,
          name: 'Test User',
          mobileNumber: '+1234567890',
        );
  }

  @override
  Future<List<Booking>> myBookings({
    String? status,
    String? statusGroup,
    int limit = 20,
    int offset = 0,
  }) async {
    myBookingsCalls++;
    return bookingsResult ?? const <Booking>[];
  }

  @override
  Future<Business> business(int id) async {
    return businessesResult?.firstWhere(
      (b) => b.id == id,
      orElse: () => Business(id: id, name: 'Business $id'),
    ) ?? Business(id: id, name: 'Business $id');
  }

  @override
  Future<List<Category>> categories(int businessId) async =>
      const <Category>[];

  @override
  Future<List<ServiceItem>> servicesOfBusiness(int id) async =>
      const <ServiceItem>[];

  @override
  Future<Booking> booking(int id) async => Booking(
        bookingId: id,
        status: 'confirmed',
        paymentStatus: 'unpaid',
        businessId: id,
        serviceId: id,
        serviceName: 'Service',
      );
}

final _homeCategories = [
  Category(id: 1, key: 'hair-care', name: 'Hair Care', imageUrl: null, businessCount: 3),
  Category(id: 2, key: 'nail-services', name: 'Nail Services', imageUrl: null, businessCount: 2),
  Category(id: 3, key: 'facial-services', name: 'Facial Services', imageUrl: null, businessCount: 5),
  Category(id: 4, key: 'makeup', name: 'Makeup', imageUrl: null, businessCount: 1),
  Category(id: 5, key: 'massage', name: 'Massage', imageUrl: null, businessCount: 4),
];

final _homeServices = [
  ServiceItem(
    id: 10,
    businessId: 58,
    businessName: 'Glow Salon',
    name: 'Haircut',
    imageUrl: '/api/v1/images/service/10',
    durationMinutes: 30,
    price: '499.00',
    currency: 'INR',
    onlineBookingEnabled: true,
  ),
  ServiceItem(
    id: 11,
    businessId: 59,
    businessName: 'Nail Studio',
    name: 'Manicure',
    imageUrl: null,
    durationMinutes: 45,
    price: '299.00',
    currency: 'INR',
    onlineBookingEnabled: true,
  ),
];

final _homeBusinesses = [
  Business(
    id: 58,
    name: 'Glow Salon',
    logoUrl: '/api/v1/images/business-logo/58',
    coverImageUrl: '/api/v1/images/business-cover/58',
    city: 'Mumbai',
    currency: 'INR',
  ),
  Business(
    id: 59,
    name: 'Nail Studio',
    logoUrl: null,
    coverImageUrl: null,
    city: 'Delhi',
    currency: 'INR',
  ),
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

Future<void> _pumpHome(WidgetTester tester, {
  required _HomeFakeRepo repo,
  required SessionStore session,
  bool authenticated = false,
}) async {
  if (authenticated) {
    await _saveTokens(session);
  }
  await tester.pumpWidget(_wrap(HomeScreen(repo: repo, session: session)));
  await tester.pumpAndSettle();
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  // ------------------------------------------------------------------
  // Category fallback icon unit tests
  // ------------------------------------------------------------------
  group('homeCategoryFallbackIcon', () {
    test('hair category maps to cut icon', () {
      expect(homeCategoryFallbackIcon(const Category(key: 'hair-care', name: 'Hair Care')), Icons.cut);
    });

    test('nail category maps to person outline icon', () {
      expect(
        homeCategoryFallbackIcon(const Category(key: 'nail-services', name: 'Nail Services')),
        Icons.person_outline,
      );
    });

    test('facial/skin/spa maps to spa icon', () {
      expect(
        homeCategoryFallbackIcon(const Category(key: 'facial-services', name: 'Facial Services')),
        Icons.spa,
      );
    });

    test('makeup maps to face icon', () {
      expect(homeCategoryFallbackIcon(const Category(key: 'makeup', name: 'Makeup')), Icons.face);
    });

    test('bridal maps to person outline icon', () {
      expect(
        homeCategoryFallbackIcon(const Category(key: 'bridal', name: 'Bridal')),
        Icons.person_outline,
      );
    });

    test('dental maps to medical services icon', () {
      expect(
        homeCategoryFallbackIcon(const Category(key: 'dental', name: 'Dental')),
        Icons.medical_services,
      );
    });

    test('unknown category falls back to generic category icon', () {
      expect(
        homeCategoryFallbackIcon(const Category(key: 'weird-thing', name: 'Weird Thing')),
        Icons.category_outlined,
      );
    });
  });

  // ------------------------------------------------------------------
  // HomeScreen tests
  // ------------------------------------------------------------------
  group('HomeScreen compact header', () {
    testWidgets('guest shows Welcome greeting', (tester) async {
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = _homeCategories;
      final session = SessionStore(_MemStore()); // guest: no tokens

      await _pumpHome(tester, repo: repo, session: session);

      expect(find.text('Welcome'), findsOneWidget);
      expect(repo.meCalls, 0);
      expect(repo.myBookingsCalls, 0);
    });

    testWidgets('authenticated shows Hello Name', (tester) async {
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = _homeCategories;
      repo.meResult = const Customer(id: 1, name: 'Rahul', mobileNumber: '+919876543210');
      final session = SessionStore(_MemStore());

      await _pumpHome(tester, repo: repo, session: session, authenticated: true);

      expect(find.text('Hello, Rahul'), findsOneWidget);
      expect(repo.meCalls, 1);
    });
  });

  group('HomeScreen search bar', () {
    testWidgets('renders the home search bar', (tester) async {
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = _homeCategories;
      final session = SessionStore(_MemStore());

      await _pumpHome(tester, repo: repo, session: session);

      expect(find.text('Search services, salons, businesses...'), findsOneWidget);
    });

    testWidgets('tapping search navigates to Explore search', (tester) async {
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = _homeCategories;
      final session = SessionStore(_MemStore());

      await _pumpHome(tester, repo: repo, session: session);

      await tester.tap(find.text('Search services, salons, businesses...').first);
      await tester.pumpAndSettle();

      expect(find.byType(ExploreScreen), findsOneWidget);
    });
  });

  group('HomeScreen category strip', () {
    testWidgets('renders compact category cards with names', (tester) async {
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = _homeCategories;
      final session = SessionStore(_MemStore());

      await _pumpHome(tester, repo: repo, session: session);

      expect(find.byType(CategoryCard), findsNWidgets(_homeCategories.length));
      expect(find.text('Hair Care'), findsOneWidget);
      expect(find.text('Nail Services'), findsOneWidget);
      expect(find.text('Facial Services'), findsOneWidget);
      expect(find.text('Makeup'), findsOneWidget);
      expect(find.text('Massage'), findsOneWidget);
    });

    testWidgets('category tap navigates to Explore with selected category', (tester) async {
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = _homeCategories;
      final session = SessionStore(_MemStore());

      await _pumpHome(tester, repo: repo, session: session);

      await tester.tap(find.text('Hair Care').first);
      await tester.pumpAndSettle();

      expect(find.byType(ExploreScreen), findsOneWidget);
    });

    testWidgets('See All navigates to Explore', (tester) async {
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = _homeCategories;
      final session = SessionStore(_MemStore());

      await _pumpHome(tester, repo: repo, session: session);

      await tester.tap(find.text('See All').first);
      await tester.pumpAndSettle();

      expect(find.byType(ExploreScreen), findsOneWidget);
    });

    testWidgets('no horizontal overflow on narrow phone width', (tester) async {
      await tester.binding.setSurfaceSize(const Size(360, 800));
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = _homeCategories;
      final session = SessionStore(_MemStore());

      await _pumpHome(tester, repo: repo, session: session);

      expect(tester.takeException(), isNull);
    });

    testWidgets('no overflow at 1.5x text scale', (tester) async {
      await tester.binding.setSurfaceSize(const Size(360, 800));
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = _homeCategories;
      final session = SessionStore(_MemStore());

      await tester.pumpWidget(
        MediaQuery(
          data: MediaQueryData(textScaler: TextScaler.linear(1.5)),
          child: _wrap(HomeScreen(repo: repo, session: session)),
        ),
      );
      await tester.pumpAndSettle();

      expect(tester.takeException(), isNull);
      expect(find.text('Hair Care'), findsOneWidget);
    });
  });

  group('HomeScreen services around you', () {
    testWidgets('renders service cards with name, business, price and currency', (tester) async {
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = _homeCategories;
      repo.servicesResult = _homeServices;
      final session = SessionStore(_MemStore());

      await _pumpHome(tester, repo: repo, session: session);

      expect(find.byType(HomeServiceCard), findsNWidgets(_homeServices.length));
      expect(find.text('Haircut'), findsOneWidget);
      expect(find.text('Manicure'), findsOneWidget);
      expect(find.text('Glow Salon'), findsOneWidget);
      expect(find.text('Nail Studio'), findsOneWidget);
      expect(find.text('INR 499.00'), findsOneWidget);
      expect(find.text('INR 299.00'), findsOneWidget);
      expect(repo.servicesByCategoryCalls, 1);
      expect(repo.lastServicesCategory, 'Hair Care');
    });

    testWidgets('missing service image shows fallback icon', (tester) async {
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = _homeCategories;
      repo.servicesResult = _homeServices; // Manicure has imageUrl null
      final session = SessionStore(_MemStore());

      await _pumpHome(tester, repo: repo, session: session);

      expect(find.byIcon(Icons.image_outlined), findsAtLeastNWidgets(1));
    });

    testWidgets('service card tap navigates to ServiceDetailScreen', (tester) async {
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = _homeCategories;
      repo.servicesResult = _homeServices;
      final session = SessionStore(_MemStore());

      await _pumpHome(tester, repo: repo, session: session);

      await tester.tap(find.text('Haircut').first);
      await tester.pumpAndSettle();

      expect(find.byType(ServiceDetailScreen), findsOneWidget);
    });
  });

  group('HomeScreen nearby businesses', () {
    testWidgets('renders business cards with name and city', (tester) async {
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = _homeCategories;
      repo.businessesResult = _homeBusinesses;
      final session = SessionStore(_MemStore());

      await _pumpHome(tester, repo: repo, session: session);

      expect(find.byType(HomeBusinessCard), findsNWidgets(_homeBusinesses.length));
      expect(find.text('Glow Salon'), findsOneWidget);
      expect(find.text('Nail Studio'), findsOneWidget);
      expect(find.text('Mumbai'), findsOneWidget);
      expect(find.text('Delhi'), findsOneWidget);
      expect(repo.businessesCalls, 1);
    });

    testWidgets('missing business image shows storefront fallback', (tester) async {
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = _homeCategories;
      repo.businessesResult = _homeBusinesses; // Nail Studio has null images
      final session = SessionStore(_MemStore());

      await _pumpHome(tester, repo: repo, session: session);

      expect(find.byIcon(Icons.storefront), findsAtLeastNWidgets(1));
    });

    testWidgets('business card tap navigates to BusinessDetailScreen', (tester) async {
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = _homeCategories;
      repo.businessesResult = _homeBusinesses;
      final session = SessionStore(_MemStore());

      await _pumpHome(tester, repo: repo, session: session);

      await tester.tap(find.text('Glow Salon').first);
      await tester.pumpAndSettle();

      expect(find.byType(BusinessDetailScreen), findsOneWidget);
    });
  });

  group('HomeScreen loading / error / empty states', () {
    testWidgets('category loading shows indicator', (tester) async {
      final completer = Completer<List<Category>>();
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesCompleter = completer;
      final session = SessionStore(_MemStore());

      await tester.pumpWidget(_wrap(HomeScreen(repo: repo, session: session)));
      await tester.pump();
      await tester.pump();

      // Both categories and businesses load in parallel, so at least one
      // progress indicator is shown.
      expect(find.byType(CircularProgressIndicator), findsAtLeastNWidgets(1));

      completer.complete(_homeCategories);
      await tester.pumpAndSettle();
      expect(find.text('Hair Care'), findsOneWidget);
    });

    testWidgets('category error shows retry', (tester) async {
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.failCategories = true;
      final session = SessionStore(_MemStore());

      await _pumpHome(tester, repo: repo, session: session);

      expect(find.textContaining('Failed to load categories'), findsOneWidget);
      expect(find.text('Retry'), findsOneWidget);
    });

    testWidgets('empty categories shows empty state', (tester) async {
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = const <Category>[];
      final session = SessionStore(_MemStore());

      await _pumpHome(tester, repo: repo, session: session);

      expect(find.text('No categories available.'), findsOneWidget);
    });

    testWidgets('empty services shows empty state', (tester) async {
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = _homeCategories;
      repo.servicesResult = const <ServiceItem>[];
      final session = SessionStore(_MemStore());

      await _pumpHome(tester, repo: repo, session: session);

      expect(find.text('No services available.'), findsOneWidget);
    });

    testWidgets('empty businesses shows empty state', (tester) async {
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = const <Category>[];
      repo.businessesResult = const <Business>[];
      final session = SessionStore(_MemStore());

      await _pumpHome(tester, repo: repo, session: session);

      expect(find.text('No businesses available yet.'), findsOneWidget);
    });
  });

  group('HomeScreen preserves navigation', () {
    testWidgets('upcoming booking card taps to BookingDetailScreen', (tester) async {
      final repo = _HomeFakeRepo(
        ApiClient(SessionStore(_MemStore()), httpClient: MockClient((_) async => http.Response('{}', 200))),
      );
      repo.categoriesResult = _homeCategories;
      repo.meResult = const Customer(id: 1, name: 'Rahul', mobileNumber: '+919876543210');
      repo.bookingsResult = [
        const Booking(
          bookingId: 7,
          status: 'confirmed',
          paymentStatus: 'unpaid',
          businessId: 58,
          serviceId: 10,
          serviceName: 'Haircut',
          date: '2026-12-15',
          startTime: '09:00',
        ),
      ];
      final session = SessionStore(_MemStore());

      await _pumpHome(tester, repo: repo, session: session, authenticated: true);

      expect(find.text('Haircut'), findsOneWidget);
      await tester.tap(find.text('Haircut').first);
      await tester.pumpAndSettle();

      expect(find.byType(BookingDetailScreen), findsOneWidget);
    });
  });
}
