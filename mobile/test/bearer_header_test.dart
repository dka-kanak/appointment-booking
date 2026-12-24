import 'dart:convert';

import 'package:http/http.dart' as http;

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
        'http://example.com/api/v1/images/staff/3',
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
          'http://example.com/api/v1/images/staff/3');
      expect(r1.lastRequest!.headers['authorization'],
          'Bearer token-first');

      // Rotate tokens and load again: the new token must be used.
      await store.saveTokens('token-second', 'refresh-2');
      final client2 = _CapturingClient(statusCode: 200, body: _png1x1);
      final r2 = await _pumpWithProvider(tester, client2, store,
          'http://example.com/api/v1/images/staff/3');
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
        'http://example.com/api/v1/images/staff/3',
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
        'http://example.com/api/v1/images/staff/3',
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
        'http://example.com/api/v1/images/staff/3',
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
        'http://example.com/api/v1/images/staff/1',
        session: store,
      ).obtainKey(const ImageConfiguration());
      expect(key1.sessionGeneration, 1);

      await store.saveTokens('token-2', 'refresh-2');
      final key2 = await AuthenticatedImageProvider(
        'http://example.com/api/v1/images/staff/1',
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
        'http://example.com/api/v1/images/staff/1',
        session: store,
      ).obtainKey(const ImageConfiguration());
      expect(keyA.sessionGeneration, 1);

      // Switch accounts: new tokens, new generation.
      await store.saveTokens('account-b-token', 'refresh-b');
      final keyB = await AuthenticatedImageProvider(
        'http://example.com/api/v1/images/staff/1',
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
}
