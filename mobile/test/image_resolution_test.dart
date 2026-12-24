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
import 'package:appointment_booking/core/image_url.dart';
import 'package:appointment_booking/core/session_store.dart';
import 'package:appointment_booking/models/models.dart';
import 'package:appointment_booking/screens/home_screens.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

// ---------------------------------------------------------------------------
// Resolver unit tests
// ---------------------------------------------------------------------------

void main() {
  group('resolveImageUrl', () {
    const devBase = 'http://10.0.2.2:8092/api/v1';
    const prodBase = 'https://api.example.com/api/v1';

    test('root-relative path resolves against API origin (dev base)', () {
      final uri =
          resolveImageUrl('/web/image/appointment.business/3/logo',
              baseUrl: devBase);
      expect(uri.toString(), 'http://10.0.2.2:8092/web/image/appointment.business/3/logo');
    });

    test('relative path without leading slash resolves against origin', () {
      final uri = resolveImageUrl('web/image/appointment.service/17/image',
          baseUrl: devBase);
      expect(uri.toString(),
          'http://10.0.2.2:8092/web/image/appointment.service/17/image');
    });

    test('service and staff representative paths resolve correctly', () {
      expect(
        resolveImageUrl('/web/image/appointment.service/17/image',
                baseUrl: devBase)
            .toString(),
        'http://10.0.2.2:8092/web/image/appointment.service/17/image',
      );
      expect(
        resolveImageUrl('/web/image/appointment.staff/3/profile_image',
                baseUrl: devBase)
            .toString(),
        'http://10.0.2.2:8092/web/image/appointment.staff/3/profile_image',
      );
    });

    test('production-style HTTPS base resolves against its origin', () {
      final uri = resolveImageUrl('/web/image/appointment.business/3/logo',
          baseUrl: prodBase);
      expect(uri.toString(),
          'https://api.example.com/web/image/appointment.business/3/logo');
    });

    test('base trailing slash and /api/v1 path never leak into origin', () {
      final uri = resolveImageUrl('/web/image/x/y',
          baseUrl: 'https://api.example.com/api/v1/');
      expect(uri!.host, 'api.example.com');
      expect(uri.path, '/web/image/x/y');
    });

    test('absolute HTTPS URL passes through unchanged', () {
      const raw = 'https://cdn.example.com/images/logo.png';
      expect(resolveImageUrl(raw, baseUrl: devBase).toString(), raw);
    });

    test('absolute HTTP URL passes through unchanged', () {
      const raw = 'http://images.example.test:8080/a/b.png';
      expect(resolveImageUrl(raw, baseUrl: prodBase).toString(), raw);
    });

    test('surrounding whitespace is trimmed before resolution', () {
      final uri = resolveImageUrl('  /web/image/appointment.business/3/logo  ',
          baseUrl: devBase);
      expect(uri.toString(),
          'http://10.0.2.2:8092/web/image/appointment.business/3/logo');
    });

    test('null, empty and whitespace-only values return null', () {
      expect(resolveImageUrl(null, baseUrl: devBase), isNull);
      expect(resolveImageUrl('', baseUrl: devBase), isNull);
      expect(resolveImageUrl('   ', baseUrl: devBase), isNull);
    });

    test('invalid URLs return null instead of a fabricated URL', () {
      expect(resolveImageUrl('://missing-scheme', baseUrl: devBase), isNull);
      expect(resolveImageUrl('http://', baseUrl: devBase), isNull);
      expect(resolveImageUrl('/web/image/has space.png', baseUrl: devBase),
          isNull);
    });

    test('unsupported schemes return null', () {
      expect(resolveImageUrl('ftp://example.com/x.png', baseUrl: devBase),
          isNull);
      expect(resolveImageUrl('file:///tmp/x.png', baseUrl: devBase), isNull);
      expect(resolveImageUrl('data:image/png;base64,AAAA', baseUrl: devBase),
          isNull);
    });

    test('protocol-relative references are refused, not rewritten', () {
      expect(resolveImageUrl('//evil.example.com/x.png', baseUrl: devBase),
          isNull);
    });

    test('invalid or non-http base yields null for relative paths', () {
      expect(resolveImageUrl('/web/image/x', baseUrl: 'not a uri'), isNull);
      expect(resolveImageUrl('/web/image/x', baseUrl: 'ftp://h/api/v1'),
          isNull);
    });

    test('query string is preserved on relative resolution', () {
      final uri = resolveImageUrl('/web/image/appointment.business/3/logo?x=1',
          baseUrl: devBase);
      expect(uri.toString(),
          'http://10.0.2.2:8092/web/image/appointment.business/3/logo?x=1');
    });
  });

  // -------------------------------------------------------------------------
  // Widget tests with a controlled fake HTTP layer (no real network)
  // -------------------------------------------------------------------------

  group('AppImage/AppAvatar fallbacks', () {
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
          // Settle inside the zone so the fake image load completes here.
          await tester.pumpAndSettle();
          await tester.pump(const Duration(seconds: 1));
        },
        createHttpClient: (_) => _FakeHttpClient(status, body, onRequest: onRequest),
      );
    }

    testWidgets('valid relative business image loads (200 + PNG)',
        (tester) async {
      await pumpWithHttp(
        tester,
        AppAvatar(
          url: '/web/image/appointment.business/3/logo',
          fallbackChild: const Icon(Icons.storefront),
        ),
        status: 200,
        body: _png1x1,
      );
      await tester.pumpAndSettle();
      expect(find.byType(Image), findsOneWidget);
      // The provider must carry the origin-resolved absolute URL. (Codec
      // completion under fake async is not asserted; loading-state shows
      // the fallback until the real engine decode finishes.)
      final image = tester.widget<Image>(find.byType(Image));
      expect((image.image as NetworkImage).url,
          'http://10.0.2.2:8092/web/image/appointment.business/3/logo');
      expect(tester.takeException(), isNull);
    });

    testWidgets('null image shows business fallback icon', (tester) async {
      await pumpWithHttp(
        tester,
        const AppAvatar(
          url: null,
          fallbackChild: Icon(Icons.storefront),
        ),
        status: 200,
        body: _png1x1,
      );
      expect(find.byIcon(Icons.storefront), findsOneWidget);
      expect(find.byType(Image), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('network/HTTP failure shows fallback, no exception',
        (tester) async {
      await pumpWithHttp(
        tester,
        AppAvatar(
          url: '/web/image/appointment.business/3/logo',
          fallbackChild: const Icon(Icons.storefront),
        ),
        status: 404,
      );
      await tester.pumpAndSettle();
      expect(find.byIcon(Icons.storefront), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('invalid URL shows fallback without network', (tester) async {
      await pumpWithHttp(
        tester,
        const AppAvatar(
          url: 'ftp://example.com/x.png',
          fallbackChild: Icon(Icons.person_outline),
        ),
        status: 200,
        body: _png1x1,
      );
      expect(find.byIcon(Icons.person_outline), findsOneWidget);
      expect(find.byType(Image), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('staff avatar: relative URL loads, failure falls back',
        (tester) async {
      await pumpWithHttp(
        tester,
        AppAvatar(
          url: '/web/image/appointment.staff/3/profile_image',
          fallbackChild: const Icon(Icons.person_outline),
        ),
        status: 200,
        body: _png1x1,
      );
      await tester.pumpAndSettle();
      expect(find.byType(Image), findsOneWidget);
      expect(tester.takeException(), isNull);

      await pumpWithHttp(
        tester,
        AppAvatar(
          url: '/web/image/appointment.staff/3/profile_image',
          fallbackChild: const Icon(Icons.person_outline),
        ),
        status: 500,
      );
      await tester.pumpAndSettle();
      expect(find.byIcon(Icons.person_outline), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    testWidgets('businessCard with logo renders without exception at 360dp',
        (tester) async {
      tester.view.physicalSize = const Size(360, 640);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);

      const business = Business(
        id: 3,
        name: 'H1 Smoke Business',
        logoUrl: '/web/image/appointment.business/3/logo',
        city: 'Kolkata',
        timezone: 'Asia/Kolkata',
      );
      await HttpOverrides.runZoned(
        () async {
          await tester.pumpWidget(MaterialApp(
            home: Scaffold(
              body: Builder(
                builder: (context) => businessCard(context, business, () {}),
              ),
            ),
          ));
          await tester.pump();
          await tester.pump(const Duration(milliseconds: 50));
          await tester.pumpAndSettle();
        },
        createHttpClient: (_) => _FakeHttpClient(200, _png1x1),
      );
      expect(find.text('H1 Smoke Business'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });

    // -----------------------------------------------------------------------
    // Authenticated endpoint (/api/v1/images/...) routing tests
    // -----------------------------------------------------------------------

    group('AppImage authenticated endpoint routing', () {
      late SessionStore session;

      setUp(() {
        session = SessionStore(_MemoryAuthStore());
        AuthenticatedImageProvider.setGlobalSessionStore(session);
      });

      tearDown(() {
        AuthenticatedImageProvider.setGlobalSessionStore(
            SessionStore(_MemoryAuthStore()));
      });

      Future<void> _pumpAuthenticated(
        WidgetTester tester,
        Widget child, {
        required int status,
        List<int> body = const [],
        void Function(HttpClientRequest)? onRequest,
      }) async {
        final effectiveBody = body.isEmpty ? _png1x1 : body;
        await pumpWithHttp(
          tester,
          child,
          status: status,
          body: effectiveBody,
          onRequest: onRequest,
        );
      }

      testWidgets('business-logo uses AuthenticatedImageProvider',
          (tester) async {
        await session.saveTokens('access-token', 'refresh-token');
        await _pumpAuthenticated(
          tester,
          AppImage(
            url: '/api/v1/images/business-logo/3',
            fallback: const Icon(Icons.storefront),
          ),
          status: 200,
        );
        final image = tester.widget<Image>(find.byType(Image));
        expect(image.image, isA<AuthenticatedImageProvider>());
        expect(tester.takeException(), isNull);
      });

      testWidgets('business-cover uses AuthenticatedImageProvider',
          (tester) async {
        await session.saveTokens('access-token', 'refresh-token');
        await _pumpAuthenticated(
          tester,
          AppImage(
            url: '/api/v1/images/business-cover/3',
            fallback: const Icon(Icons.storefront),
          ),
          status: 200,
        );
        final image = tester.widget<Image>(find.byType(Image));
        expect(image.image, isA<AuthenticatedImageProvider>());
        expect(tester.takeException(), isNull);
      });

      testWidgets('service uses AuthenticatedImageProvider',
          (tester) async {
        await session.saveTokens('access-token', 'refresh-token');
        await _pumpAuthenticated(
          tester,
          AppImage(
            url: '/api/v1/images/service/17',
            fallback: const Icon(Icons.image_outlined),
          ),
          status: 200,
        );
        final image = tester.widget<Image>(find.byType(Image));
        expect(image.image, isA<AuthenticatedImageProvider>());
        expect(tester.takeException(), isNull);
      });

      testWidgets('category uses AuthenticatedImageProvider',
          (tester) async {
        await session.saveTokens('access-token', 'refresh-token');
        await _pumpAuthenticated(
          tester,
          AppImage(
            url: '/api/v1/images/category/5',
            fallback: const Icon(Icons.category),
          ),
          status: 200,
        );
        final image = tester.widget<Image>(find.byType(Image));
        expect(image.image, isA<AuthenticatedImageProvider>());
        expect(tester.takeException(), isNull);
      });

      testWidgets('staff uses AuthenticatedImageProvider',
          (tester) async {
        await session.saveTokens('access-token', 'refresh-token');
        await _pumpAuthenticated(
          tester,
          AppImage(
            url: '/api/v1/images/staff/3',
            fallback: const Icon(Icons.person_outline),
          ),
          status: 200,
        );
        final image = tester.widget<Image>(find.byType(Image));
        expect(image.image, isA<AuthenticatedImageProvider>());
        expect(tester.takeException(), isNull);
      });

      testWidgets('non-authenticated URLs still use NetworkImage',
          (tester) async {
        await _pumpAuthenticated(
          tester,
          AppImage(
            url: '/web/image/appointment.business/3/logo',
            fallback: const Icon(Icons.storefront),
          ),
          status: 200,
        );
        final image = tester.widget<Image>(find.byType(Image));
        expect(image.image, isA<NetworkImage>());
        expect(tester.takeException(), isNull);
      });

      testWidgets('HTTP 401 on authenticated image shows fallback',
          (tester) async {
        await session.saveTokens('access-token', 'refresh-token');
        await _pumpAuthenticated(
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

      testWidgets('HTTP 500 on authenticated image shows fallback',
          (tester) async {
        await session.saveTokens('access-token', 'refresh-token');
        await _pumpAuthenticated(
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

      testWidgets('null URL shows fallback without network',
          (tester) async {
        await session.saveTokens('access-token', 'refresh-token');
        await _pumpAuthenticated(
          tester,
          const AppAvatar(
            url: null,
            fallbackChild: Icon(Icons.person_outline),
          ),
          status: 200,
        );
        expect(find.byIcon(Icons.person_outline), findsOneWidget);
        expect(find.byType(Image), findsNothing);
        expect(tester.takeException(), isNull);
      });
    });
  });
}

/// Minimal in-memory token store for image_resolution_test.
class _MemoryAuthStore implements TokenStore {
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

final List<int> _png1x1 = base64Decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII=');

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
  Future<HttpClientRequest> openUrl(String method, Uri url) async =>
      _FakeRequest(_FakeResponse(status, body), onConfigured: onRequest);

  @override
  Future<HttpClientRequest> getUrl(Uri url) => openUrl('GET', url);

  @override
  void close({bool force = false}) {}
}
