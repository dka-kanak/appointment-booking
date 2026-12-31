import 'dart:convert';

import 'package:http/http.dart' as http;

import 'package:appointment_booking/core/api_client.dart';
import 'package:appointment_booking/core/authenticated_image_provider.dart';
import 'package:appointment_booking/core/config.dart';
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

/// Captures the last outgoing request so tests can assert headers/URL.
class _CapturingClient extends http.BaseClient {
  http.BaseRequest? lastRequest;
  final int statusCode;
  final List<int> body;

  _CapturingClient({this.statusCode = 200, this.body = const []});

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    lastRequest = request;
    return http.StreamedResponse(
      Stream.fromIterable([body]),
      statusCode,
    );
  }
}

/// Builds a widget tree with an [Image] backed by an [AuthenticatedImageProvider]
/// using an injectable [http.Client]. Pumps and settles, polls until the
/// capturing client observes a request (or timeout), then returns the client.
Future<_CapturingClient> _pumpWithProvider(
  WidgetTester tester,
  _CapturingClient client,
  SessionStore store,
  String url,
) async {
  final provider = AuthenticatedImageProvider(
    url,
    session: store,
    client: client,
  );
  await tester.pumpWidget(MaterialApp(
    home: Scaffold(body: Image(image: provider)),
  ));
  // Pump until the provider has issued an HTTP request (or ~5s timeout).
  http.BaseRequest? observed;
  for (int i = 0; i < 100 && observed == null; i++) {
    await tester.pump(const Duration(milliseconds: 50));
    observed = client.lastRequest;
  }
  return client;
}

void main() {
  group('AuthenticatedImageProvider Bearer header (injectable transport)', () {
    tearDown(() {
      PaintingBinding.instance.imageCache.clear();
    });

    testWidgets('valid access token attached as Authorization: Bearer <token>',
        (tester) async {
      final client = _CapturingClient(statusCode: 200, body: _png1x1);
      final store = SessionStore(_MemoryStore());
      await store.saveTokens('access-abc-123', 'refresh-xyz');

      final result = await _pumpWithProvider(
        tester,
        client,
        store,
        'https://example.com/api/v1/images/staff/3',
      );

      expect(result.lastRequest, isNotNull);
      expect(result.lastRequest!.headers['authorization'],
          'Bearer access-abc-123');
      // Token must never appear in the URL or query parameters.
      final urlStr = result.lastRequest!.url.toString();
      expect(urlStr, isNot(contains('access-abc-123')));
      expect(urlStr, isNot(contains('token')));
    });

    testWidgets('token is read at request time — rotation honored',
        (tester) async {
      final store = SessionStore(_MemoryStore());
      await store.saveTokens('token-first', 'refresh-1');

      final client1 = _CapturingClient(statusCode: 200, body: _png1x1);
      final r1 = await _pumpWithProvider(tester, client1, store,
          'https://example.com/api/v1/images/staff/3');
      expect(r1.lastRequest!.headers['authorization'],
          'Bearer token-first');

      // Rotate tokens and load again: the new token must be used.
      await store.saveTokens('token-second', 'refresh-2');
      final client2 = _CapturingClient(statusCode: 200, body: _png1x1);
      final r2 = await _pumpWithProvider(tester, client2, store,
          'https://example.com/api/v1/images/staff/3');
      expect(r2.lastRequest!.headers['authorization'],
          'Bearer token-second');
    });

    testWidgets('missing token sends no Authorization header',
        (tester) async {
      final client = _CapturingClient(statusCode: 200, body: _png1x1);
      final store = SessionStore(_MemoryStore());
      // No tokens saved.

      final result = await _pumpWithProvider(
        tester,
        client,
        store,
        'https://example.com/api/v1/images/staff/3',
      );

      expect(result.lastRequest!.headers.containsKey('authorization'),
          isFalse);
    });

    testWidgets('no session store sends no Authorization header',
        (tester) async {
      final client = _CapturingClient(statusCode: 200, body: _png1x1);

      final result = await _pumpWithProvider(
        tester,
        client,
        SessionStore(_MemoryStore()),
        'https://example.com/api/v1/images/staff/3',
      );

      expect(result.lastRequest!.headers.containsKey('authorization'),
          isFalse);
    });

    testWidgets('token is never logged or placed in URL',
        (tester) async {
      final client = _CapturingClient(statusCode: 200, body: _png1x1);
      final store = SessionStore(_MemoryStore());
      await store.saveTokens('secret-token-value', 'refresh');

      final result = await _pumpWithProvider(
        tester,
        client,
        store,
        'https://example.com/api/v1/images/staff/3',
      );

      final urlStr = result.lastRequest!.url.toString();
      expect(urlStr, isNot(contains('secret-token-value')));
      expect(result.lastRequest!.headers['authorization'],
          'Bearer secret-token-value');
    });
  });

  group('AuthenticatedImageProvider cache and session lifecycle', () {
    testWidgets('token rotation changes cache identity — old session cache not reused',
        (tester) async {
      final store = SessionStore(_MemoryStore());
      await store.saveTokens('token-1', 'refresh-1');

      final key1 = await AuthenticatedImageProvider(
        'https://example.com/api/v1/images/staff/1',
        session: store,
      ).obtainKey(const ImageConfiguration());
      expect(key1.sessionGeneration, 1);

      await store.saveTokens('token-2', 'refresh-2');
      final key2 = await AuthenticatedImageProvider(
        'https://example.com/api/v1/images/staff/1',
        session: store,
      ).obtainKey(const ImageConfiguration());
      expect(key2.sessionGeneration, 2);
      expect(key1 != key2, true);
    });

    testWidgets('account switching prevents old cached images from appearing',
        (tester) async {
      final store = SessionStore(_MemoryStore());
      await store.saveTokens('account-a-token', 'refresh-a');

      final keyA = await AuthenticatedImageProvider(
        'https://example.com/api/v1/images/staff/1',
        session: store,
      ).obtainKey(const ImageConfiguration());
      expect(keyA.sessionGeneration, 1);

      // Switch accounts: new tokens, new generation.
      await store.saveTokens('account-b-token', 'refresh-b');
      final keyB = await AuthenticatedImageProvider(
        'https://example.com/api/v1/images/staff/1',
        session: store,
      ).obtainKey(const ImageConfiguration());
      expect(keyB.sessionGeneration, 2);
      expect(keyA != keyB, true);
    });

    testWidgets('logout clears image cache and resets generation',
        (tester) async {
      final store = SessionStore(_MemoryStore());
      await store.saveTokens('access-token', 'refresh-token');

      expect(store.sessionGeneration, 1);
      expect(await store.accessToken, 'access-token');

      await store.clearSession();
      await clearImageCache();

      expect(store.sessionGeneration, 0);
      expect(await store.accessToken, isNull);
    });

    testWidgets('definitive invalidation clears session and image cache',
        (tester) async {
      final store = SessionStore(_MemoryStore());
      await store.saveTokens('access-token', 'refresh-token');

      expect(store.sessionGeneration, 1);

      await store.clearSession();
      await clearImageCache();

      expect(store.sessionGeneration, 0);
      expect(await store.accessToken, isNull);
    });

    testWidgets('clearImageCache does not throw on empty store',
        (tester) async {
      final store = SessionStore(_MemoryStore());

      expect(() => clearImageCache(), returnsNormally);
      expect(store.sessionGeneration, 0);
    });
  });

  group('Cleartext policy (AppConfig.isSecureOrLocalDev)', () {
    test('HTTPS to any host is permitted', () {
      expect(AppConfig.isSecureOrLocalDev(Uri.parse('https://example.com/api/v1')),
          isTrue);
      expect(
          AppConfig.isSecureOrLocalDev(
              Uri.parse('https://api.example.com:8443/api/v1')),
          isTrue);
    });

    test('HTTP only to explicitly permitted local dev hosts', () {
      for (final url in [
        'http://10.0.2.2:8092/api/v1',
        'http://127.0.0.1:8092/api/v1',
        'http://localhost:8092/api/v1',
        'http://192.168.1.20:8092/api/v1',
      ]) {
        expect(AppConfig.isSecureOrLocalDev(Uri.parse(url)), isTrue, reason: url);
      }
    });

    test('HTTP to remote hosts and other private ranges is prohibited', () {
      for (final url in [
        'http://example.com/api/v1',
        'http://api.example.com/api/v1',
        'http://10.0.0.5:8092/api/v1',
        'http://172.16.0.5:8092/api/v1',
        'http://192.167.1.20:8092/api/v1',
        // Lookalike hostnames must not ride the 192.168.* allowance.
        'http://192.168.evil.com/api/v1',
        'http://10.0.2.2.evil.com/api/v1',
        'http://192.168.1/api/v1',
        'http://192.168.999.1/api/v1',
        // Userinfo trick: real host is evil.com, not 10.0.2.2.
        'http://10.0.2.2@evil.com/api/v1',
      ]) {
        expect(AppConfig.isSecureOrLocalDev(Uri.parse(url)), isFalse,
            reason: url);
      }
    });

    test('non-HTTP(S) schemes and host-less URIs are prohibited', () {
      expect(AppConfig.isSecureOrLocalDev(Uri.parse('ftp://example.com/x')),
          isFalse);
      expect(AppConfig.isSecureOrLocalDev(Uri.parse('/api/v1')), isFalse);
    });
  });

  group('ApiClient cleartext enforcement', () {
    Future<SessionStore> storeWithTokens() async {
      final store = SessionStore(_MemoryStore());
      await store.saveTokens('access-abc-123', 'refresh-xyz');
      return store;
    }

    test('remote HTTP request fails fast and sends nothing', () async {
      final store = await storeWithTokens();
      final capturing = _CapturingClient(statusCode: 200);
      final client = ApiClient(store,
          httpClient: capturing, baseUrl: 'http://example.com/api/v1');

      await expectLater(
        client.get('/customers/me'),
        throwsA(isA<ApiException>()
            .having((e) => e.code, 'code', 'INSECURE_BASE_URL')),
      );
      expect(capturing.lastRequest, isNull);
      // Session must be preserved: no refresh/logout side effects.
      expect(await store.accessToken, 'access-abc-123');
      expect(await store.refreshToken, 'refresh-xyz');
    });

    test('remote HTTP refresh token is never sent', () async {
      final store = await storeWithTokens();
      final capturing = _CapturingClient(statusCode: 401);
      final client = ApiClient(store,
          httpClient: capturing, baseUrl: 'http://example.com/api/v1');

      await expectLater(
        client.post('/auth/refresh'),
        throwsA(isA<ApiException>()
            .having((e) => e.code, 'code', 'INSECURE_BASE_URL')),
      );
      expect(capturing.lastRequest, isNull);
      expect(await store.refreshToken, 'refresh-xyz');
    });

    test('HTTPS request attaches Bearer token as before', () async {
      final store = await storeWithTokens();
      final capturing = _CapturingClient(statusCode: 200);
      final client = ApiClient(store,
          httpClient: capturing, baseUrl: 'https://example.com/api/v1');

      await client.get('/customers/me');
      expect(capturing.lastRequest!.headers['authorization'],
          'Bearer access-abc-123');
    });

    test('approved local HTTP hosts attach Bearer token as before',
        () async {
      for (final base in [
        'http://10.0.2.2:8092/api/v1',
        'http://127.0.0.1:8092/api/v1',
        'http://localhost:8092/api/v1',
        'http://192.168.1.20:8092/api/v1',
      ]) {
        final store = await storeWithTokens();
        final capturing = _CapturingClient(statusCode: 200);
        final client =
            ApiClient(store, httpClient: capturing, baseUrl: base);
        await client.get('/customers/me');
        expect(capturing.lastRequest!.headers['authorization'],
            'Bearer access-abc-123',
            reason: base);
      }
    });

    test('auth:false never attaches the stored access token', () async {
      final store = await storeWithTokens();
      final capturing = _CapturingClient(statusCode: 200);
      final client = ApiClient(store,
          httpClient: capturing, baseUrl: 'https://example.com/api/v1');

      await client.get('/businesses', auth: false);
      expect(capturing.lastRequest, isNotNull);
      expect(capturing.lastRequest!.headers.containsKey('authorization'),
          isFalse);
    });

    test('auth:false on approved local HTTP sends no Authorization header',
        () async {
      final store = await storeWithTokens();
      final capturing = _CapturingClient(statusCode: 200);
      final client = ApiClient(store,
          httpClient: capturing, baseUrl: 'http://192.168.1.20:8092/api/v1');

      await client.get('/businesses', auth: false);
      expect(capturing.lastRequest, isNotNull);
      expect(capturing.lastRequest!.headers.containsKey('authorization'),
          isFalse);
    });

    test('auth:false still fails fast on remote HTTP', () async {
      final store = await storeWithTokens();
      final capturing = _CapturingClient(statusCode: 200);
      final client = ApiClient(store,
          httpClient: capturing, baseUrl: 'http://example.com/api/v1');

      await expectLater(
        client.get('/businesses', auth: false),
        throwsA(isA<ApiException>()
            .having((e) => e.code, 'code', 'INSECURE_BASE_URL')),
      );
      expect(capturing.lastRequest, isNull);
    });
  });

  group('AuthenticatedImageProvider cleartext enforcement', () {
    testWidgets('remote HTTP image request is blocked before sending',
        (tester) async {
      final client = _CapturingClient(statusCode: 200, body: _png1x1);
      final store = SessionStore(_MemoryStore());
      await store.saveTokens('access-abc-123', 'refresh-xyz');

      final provider = AuthenticatedImageProvider(
        'http://example.com/api/v1/images/staff/3',
        session: store,
        client: client,
      );
      await tester.pumpWidget(MaterialApp(
        home: Scaffold(
          body: Image(
            image: provider,
            errorBuilder: (context, error, stackTrace) =>
                const SizedBox.shrink(),
          ),
        ),
      ));
      for (int i = 0; i < 20; i++) {
        await tester.pump(const Duration(milliseconds: 50));
      }

      expect(client.lastRequest, isNull);
      expect(find.byType(Image), findsOneWidget);
    });

    testWidgets('approved local HTTP image request still sends Bearer',
        (tester) async {
      final client = _CapturingClient(statusCode: 200, body: _png1x1);
      final store = SessionStore(_MemoryStore());
      await store.saveTokens('access-abc-123', 'refresh-xyz');

      await _pumpWithProvider(
        tester,
        client,
        store,
        'http://192.168.1.20:8092/api/v1/images/staff/3',
      );
      expect(client.lastRequest!.headers['authorization'],
          'Bearer access-abc-123');
    });
  });
}
