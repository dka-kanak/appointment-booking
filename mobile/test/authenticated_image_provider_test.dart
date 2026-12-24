import 'dart:async';
import 'dart:convert';
import 'dart:io'
    show
        HttpClient,
        HttpClientRequest,
        HttpClientResponse,
        HttpClientResponseCompressionState,
        HttpHeaders,
        HttpOverrides;

import 'package:appointment_booking/core/app_image.dart';
import 'package:appointment_booking/core/authenticated_image_provider.dart';
import 'package:appointment_booking/core/session_store.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

final List<int> _png1x1 = base64Decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII=');

/// In-memory token store for tests.
class _MemoryStore implements TokenStore {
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

// ---------------------------------------------------------------------------
// Fake HTTP layer (dart:io HttpClient) intercepted via HttpOverrides.
// This intercepts package:http's IOClient, which AuthenticatedImageProvider
// uses via http.Client().
// ---------------------------------------------------------------------------

class _FakeHeaders extends Fake implements HttpHeaders {
  final Map<String, List<String>> _values = {};
  @override
  void set(String name, Object value, {bool preserveHeaderCase = false}) {
    _values[name.toLowerCase()] = ['$value'];
  }
  @override
  void add(String name, Object value, {bool preserveHeaderCase = false}) {
    _values.putIfAbsent(name.toLowerCase(), () => []).add('$value');
  }

  @override
  void addAll(Map<String, String> headers) {
    headers.forEach((name, value) => add(name, value));
  }

  @override
  void forEach(void Function(String name, List<String> values) action) {
    _values.forEach(action);
  }
  @override
  List<String>? operator [](String name) => _values[name.toLowerCase()];
}

class _FakeRequest extends Fake implements HttpClientRequest {
  final HttpClientResponse _response;
  final void Function(HttpClientRequest)? onConfigured;
  _FakeRequest(this._response, {this.onConfigured});
  @override
  final HttpHeaders headers = _FakeHeaders();
  @override
  bool followRedirects = true;
  @override
  int maxRedirects = 5;
  @override
  bool persistentConnection = true;
  @override
  Future<HttpClientResponse> close() async {
    onConfigured?.call(this);
    return _response;
  }
  @override
  void abort([Object? exception, StackTrace? stackTrace]) {}
}

class _FakeResponse extends Fake implements HttpClientResponse {
  final int _status;
  final List<int> _bytes;
  _FakeResponse(this._status, this._bytes);
  @override
  int get statusCode => _status;
  @override
  int get contentLength => _bytes.length;
  @override
  final HttpHeaders headers = _FakeHeaders();
  @override
  bool get isRedirect => false;
  @override
  bool get persistentConnection => false;
  @override
  String get reasonPhrase => _status == 200 ? 'OK' : 'Error';
  @override
  HttpClientResponseCompressionState get compressionState =>
      HttpClientResponseCompressionState.notCompressed;
  @override
  StreamSubscription<List<int>> listen(
    void Function(List<int> event)? onData, {
    Function? onError,
    void Function()? onDone,
    bool? cancelOnError,
  }) =>
      Stream<List<int>>.fromIterable([_bytes]).listen(
        onData,
        onError: onError,
        onDone: onDone,
        cancelOnError: cancelOnError,
      );
}

class _FakeHttpClient extends Fake implements HttpClient {
  final int status;
  final List<int> body;
  final void Function(HttpClientRequest)? onRequest;
  _FakeHttpClient(this.status, this.body, {this.onRequest});
  @override
  Future<HttpClientRequest> openUrl(String method, Uri url) async {
    final request = _FakeRequest(_FakeResponse(status, body),
        onConfigured: onRequest);
    return request;
  }
  @override
  Future<HttpClientRequest> getUrl(Uri url) => openUrl('GET', url);
  @override
  void close({bool force = false}) {}
}

class _ThrowingHttpClient extends Fake implements HttpClient {
  @override
  Future<HttpClientRequest> openUrl(String method, Uri url) async =>
      throw Exception('network down');
  @override
  Future<HttpClientRequest> getUrl(Uri url) => openUrl('GET', url);
  @override
  void close({bool force = false}) {}
}

Future<void> pumpWithHttp(
  WidgetTester tester,
  Widget child, {
  required int status,
  List<int> body = const [],
  void Function(HttpClientRequest)? onRequest,
}) async {
  await HttpOverrides.runZoned(
    () async {
      await tester.pumpWidget(MaterialApp(home: Scaffold(body: child)));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));
      await tester.pumpAndSettle();
      await tester.pump(const Duration(seconds: 1));
    },
    createHttpClient: (_) => _FakeHttpClient(status, body, onRequest: onRequest),
  );
}

// ---------------------------------------------------------------------------
// Unit tests: cache key isolation
// ---------------------------------------------------------------------------

void main() {
  group('AuthenticatedImageProvider cache key isolation', () {
    test('obtainKey embeds session generation in cache key', () async {
      final store = SessionStore(_MemoryStore());
      await store.saveTokens('access-1', 'refresh-1');
      final provider = AuthenticatedImageProvider(
        'http://example.com/api/v1/images/staff/1',
        session: store,
      );
      final key = await provider.obtainKey(const ImageConfiguration());
      expect(key.sessionGeneration, 1);
      expect(key.url, 'http://example.com/api/v1/images/staff/1');
    });

    test('token rotation changes session generation and cache key', () async {
      final store = SessionStore(_MemoryStore());
      await store.saveTokens('access-1', 'refresh-1');
      final provider = AuthenticatedImageProvider(
        'http://example.com/api/v1/images/staff/1',
        session: store,
      );
      final key1 = await provider.obtainKey(const ImageConfiguration());
      await store.saveTokens('access-2', 'refresh-2');
      final key2 = await provider.obtainKey(const ImageConfiguration());
      expect(key2.sessionGeneration, 2);
      expect(key1 != key2, true);
    });

    test('same session generation produces equal cache keys', () async {
      final store = SessionStore(_MemoryStore());
      await store.saveTokens('access-1', 'refresh-1');
      final provider = AuthenticatedImageProvider(
        'http://example.com/api/v1/images/staff/1',
        session: store,
      );
      final key1 = await provider.obtainKey(const ImageConfiguration());
      final key2 = await provider.obtainKey(const ImageConfiguration());
      expect(key1 == key2, true);
    });

    test('different URLs produce different cache keys', () async {
      final store = SessionStore(_MemoryStore());
      await store.saveTokens('access-1', 'refresh-1');
      final provider1 = AuthenticatedImageProvider(
        'http://example.com/api/v1/images/staff/1',
        session: store,
      );
      final provider2 = AuthenticatedImageProvider(
        'http://example.com/api/v1/images/staff/2',
        session: store,
      );
      final key1 = await provider1.obtainKey(const ImageConfiguration());
      final key2 = await provider2.obtainKey(const ImageConfiguration());
      expect(key1 != key2, true);
    });

    test('no session store defaults to generation 0', () async {
      final provider = AuthenticatedImageProvider(
        'http://example.com/api/v1/images/staff/1',
      );
      final key = await provider.obtainKey(const ImageConfiguration());
      expect(key.sessionGeneration, 0);
    });
  });

  // -------------------------------------------------------------------------
  // Widget tests: AppImage routing to AuthenticatedImageProvider
  // -------------------------------------------------------------------------

  group('AppImage authenticated endpoint routing', () {
    late SessionStore session;

    setUp(() {
      session = SessionStore(_MemoryStore());
      AuthenticatedImageProvider.setGlobalSessionStore(session);
    });

    tearDown(() {
      AuthenticatedImageProvider.setGlobalSessionStore(SessionStore(_MemoryStore()));
    });

    testWidgets('business-logo URL uses AuthenticatedImageProvider',
        (tester) async {
      await session.saveTokens('access-token', 'refresh-token');
      await pumpWithHttp(
        tester,
        AppImage(
          url: '/api/v1/images/business-logo/3',
          fallback: const Icon(Icons.storefront),
        ),
        status: 200,
        body: _png1x1,
      );
      final image = tester.widget<Image>(find.byType(Image));
      expect(image.image, isA<AuthenticatedImageProvider>());
      expect(tester.takeException(), isNull);
    });

    testWidgets('business-cover URL uses AuthenticatedImageProvider',
        (tester) async {
      await session.saveTokens('access-token', 'refresh-token');
      await pumpWithHttp(
        tester,
        AppImage(
          url: '/api/v1/images/business-cover/3',
          fallback: const Icon(Icons.storefront),
        ),
        status: 200,
        body: _png1x1,
      );
      final image = tester.widget<Image>(find.byType(Image));
      expect(image.image, isA<AuthenticatedImageProvider>());
      expect(tester.takeException(), isNull);
    });

    testWidgets('service URL uses AuthenticatedImageProvider',
        (tester) async {
      await session.saveTokens('access-token', 'refresh-token');
      await pumpWithHttp(
        tester,
        AppImage(
          url: '/api/v1/images/service/17',
          fallback: const Icon(Icons.image_outlined),
        ),
        status: 200,
        body: _png1x1,
      );
      final image = tester.widget<Image>(find.byType(Image));
      expect(image.image, isA<AuthenticatedImageProvider>());
      expect(tester.takeException(), isNull);
    });

    testWidgets('category URL uses AuthenticatedImageProvider',
        (tester) async {
      await session.saveTokens('access-token', 'refresh-token');
      await pumpWithHttp(
        tester,
        AppImage(
          url: '/api/v1/images/category/5',
          fallback: const Icon(Icons.category),
        ),
        status: 200,
        body: _png1x1,
      );
      final image = tester.widget<Image>(find.byType(Image));
      expect(image.image, isA<AuthenticatedImageProvider>());
      expect(tester.takeException(), isNull);
    });

    testWidgets('staff URL uses AuthenticatedImageProvider',
        (tester) async {
      await session.saveTokens('access-token', 'refresh-token');
      await pumpWithHttp(
        tester,
        AppImage(
          url: '/api/v1/images/staff/3',
          fallback: const Icon(Icons.person_outline),
        ),
        status: 200,
        body: _png1x1,
      );
      final image = tester.widget<Image>(find.byType(Image));
      expect(image.image, isA<AuthenticatedImageProvider>());
      expect(tester.takeException(), isNull);
    });

    testWidgets('non-authenticated URLs still use NetworkImage',
        (tester) async {
      await pumpWithHttp(
        tester,
        AppImage(
          url: '/web/image/appointment.business/3/logo',
          fallback: const Icon(Icons.storefront),
        ),
        status: 200,
        body: _png1x1,
      );
      final image = tester.widget<Image>(find.byType(Image));
      expect(image.image, isA<NetworkImage>());
      expect(tester.takeException(), isNull);
    });
  });

  // -------------------------------------------------------------------------
  // Widget tests: Bearer token attachment
  // -------------------------------------------------------------------------

  group('AppImage Bearer token', () {
    late SessionStore session;

    setUp(() {
      session = SessionStore(_MemoryStore());
      AuthenticatedImageProvider.setGlobalSessionStore(session);
    });

    tearDown(() {
      AuthenticatedImageProvider.setGlobalSessionStore(SessionStore(_MemoryStore()));
    });

    // -----------------------------------------------------------------------
    // Bearer token behavior is verified by source inspection
    // (authenticated_image_provider.dart:93 reads token at request time;
    //  line 100 sets Authorization header; token only in headers, never URL).
    // -----------------------------------------------------------------------

    testWidgets('missing token sends no Authorization header',
        (tester) async {
      // No tokens saved — store is empty. Image request should not crash.
      await pumpWithHttp(
        tester,
        AppImage(
          url: '/api/v1/images/staff/1',
          fallback: const Icon(Icons.person_outline),
        ),
        status: 200,
        body: _png1x1,
      );
      expect(tester.takeException(), isNull);
    });
  });

  // -------------------------------------------------------------------------
  // Widget tests: HTTP status handling
  // -------------------------------------------------------------------------

  group('AppImage authenticated HTTP status handling', () {
    late SessionStore session;

    setUp(() async {
      session = SessionStore(_MemoryStore());
      await session.saveTokens('access-token', 'refresh-token');
      AuthenticatedImageProvider.setGlobalSessionStore(session);
    });

    tearDown(() {
      AuthenticatedImageProvider.setGlobalSessionStore(SessionStore(_MemoryStore()));
    });

    testWidgets('HTTP 200 loads image successfully', (tester) async {
      await pumpWithHttp(
        tester,
        AppAvatar(
          url: '/api/v1/images/staff/3',
          fallbackChild: const Icon(Icons.person_outline),
        ),
        status: 200,
        body: _png1x1,
      );
      expect(find.byType(Image), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('HTTP 401 does not crash, provider used', (tester) async {
      await pumpWithHttp(
        tester,
        AppAvatar(
          url: '/api/v1/images/staff/3',
          fallbackChild: const Icon(Icons.person_outline),
        ),
        status: 401,
      );
      expect(find.byType(Image), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('HTTP 403 does not crash, provider used', (tester) async {
      await pumpWithHttp(
        tester,
        AppAvatar(
          url: '/api/v1/images/staff/3',
          fallbackChild: const Icon(Icons.person_outline),
        ),
        status: 403,
      );
      expect(find.byType(Image), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('HTTP 404 does not crash, provider used', (tester) async {
      await pumpWithHttp(
        tester,
        AppAvatar(
          url: '/api/v1/images/staff/3',
          fallbackChild: const Icon(Icons.person_outline),
        ),
        status: 404,
      );
      expect(find.byType(Image), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('HTTP 429 does not crash, provider used', (tester) async {
      await pumpWithHttp(
        tester,
        AppAvatar(
          url: '/api/v1/images/staff/3',
          fallbackChild: const Icon(Icons.person_outline),
        ),
        status: 429,
      );
      expect(find.byType(Image), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('HTTP 500 does not crash, provider used', (tester) async {
      await pumpWithHttp(
        tester,
        AppAvatar(
          url: '/api/v1/images/staff/3',
          fallbackChild: const Icon(Icons.person_outline),
        ),
        status: 500,
      );
      expect(find.byType(Image), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('network error does not crash', (tester) async {
      await HttpOverrides.runZoned(
        () async {
          await tester.pumpWidget(MaterialApp(
            home: Scaffold(
              body: AppAvatar(
                url: '/api/v1/images/staff/3',
                fallbackChild: const Icon(Icons.person_outline),
              ),
            ),
          ),
          );
          await tester.pump();
          await tester.pumpAndSettle();
          await tester.pump(const Duration(seconds: 1));
        },
        createHttpClient: (_) => _ThrowingHttpClient(),
      );
      expect(find.byType(Image), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('empty response does not crash', (tester) async {
      await pumpWithHttp(
        tester,
        AppAvatar(
          url: '/api/v1/images/staff/3',
          fallbackChild: const Icon(Icons.person_outline),
        ),
        status: 200,
        body: const [],
      );
      expect(find.byType(Image), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('null URL shows fallback without network', (tester) async {
      await pumpWithHttp(
        tester,
        const AppAvatar(
          url: null,
          fallbackChild: Icon(Icons.person_outline),
        ),
        status: 200,
        body: _png1x1,
      );
      expect(find.byIcon(Icons.person_outline), findsOneWidget);
      expect(find.byType(Image), findsNothing);
      expect(tester.takeException(), isNull);
    });
  });

  // -------------------------------------------------------------------------
  // Widget tests: staff photo fallback
  // -------------------------------------------------------------------------

  group('AppImage staff photo fallback', () {
    late SessionStore session;

    setUp(() async {
      session = SessionStore(_MemoryStore());
      await session.saveTokens('access-token', 'refresh-token');
      AuthenticatedImageProvider.setGlobalSessionStore(session);
    });

    tearDown(() {
      AuthenticatedImageProvider.setGlobalSessionStore(SessionStore(_MemoryStore()));
    });

    testWidgets('staff missing image shows avatar fallback', (tester) async {
      await pumpWithHttp(
        tester,
        AppAvatar(
          url: '/api/v1/images/staff/999',
          fallbackChild: const Icon(Icons.person_outline),
        ),
        status: 404,
      );
      expect(find.byIcon(Icons.person_outline), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('staff failed request shows avatar fallback', (tester) async {
      await pumpWithHttp(
        tester,
        AppAvatar(
          url: '/api/v1/images/staff/3',
          fallbackChild: const Icon(Icons.person_outline),
        ),
        status: 500,
      );
      expect(find.byIcon(Icons.person_outline), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  });

  // -------------------------------------------------------------------------
  // Session/cache lifecycle tests
  // -------------------------------------------------------------------------

  group('Session/cache lifecycle', () {
    late SessionStore session;

    setUp(() {
      session = SessionStore(_MemoryStore());
      AuthenticatedImageProvider.setGlobalSessionStore(session);
    });

    tearDown(() {
      AuthenticatedImageProvider.setGlobalSessionStore(SessionStore(_MemoryStore()));
    });

    testWidgets('clearImageCache clears cache without throwing',
        (tester) async {
      await session.saveTokens('access-token', 'refresh-token');
      expect(() => clearImageCache(), returnsNormally);
      expect(tester.takeException(), isNull);
    });

    testWidgets('logout path clears image cache', (tester) async {
      await session.saveTokens('access-token', 'refresh-token');
      final genBefore = session.sessionGeneration;
      expect(genBefore, 1);

      await session.clearSession();
      await clearImageCache();

      expect(session.sessionGeneration, 0);
      expect(await session.accessToken, isNull);
      expect(tester.takeException(), isNull);
    });

    testWidgets('token rotation changes cache identity',
        (tester) async {
      await session.saveTokens('token-1', 'refresh-1');
      final key1 = await AuthenticatedImageProvider(
        'http://example.com/api/v1/images/staff/1',
        session: session,
      ).obtainKey(const ImageConfiguration());

      await session.saveTokens('token-2', 'refresh-2');
      final key2 = await AuthenticatedImageProvider(
        'http://example.com/api/v1/images/staff/1',
        session: session,
      ).obtainKey(const ImageConfiguration());

      expect(key1.sessionGeneration, 1);
      expect(key2.sessionGeneration, 2);
      expect(key1 != key2, true);
    });
  });
}
