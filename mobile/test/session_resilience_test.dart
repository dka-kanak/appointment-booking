import 'dart:convert';

import 'package:appointment_booking/core/api_client.dart';
import 'package:appointment_booking/core/session_store.dart';
import 'package:appointment_booking/data/repositories.dart';
import 'package:appointment_booking/main.dart';
import 'package:appointment_booking/models/models.dart';
import 'package:appointment_booking/screens/auth_screens.dart';
import 'package:appointment_booking/screens/home_screens.dart';
import 'package:appointment_booking/services/payment_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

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

http.Response _ok(Object? data) => http.Response(
      jsonEncode({
        'data': data,
        'meta': {'request_id': 'r1'},
      }),
      200,
      headers: {'content-type': 'application/json'},
    );

http.Response _err(int status, String code,
        [Map<String, String> headers = const {}]) =>
    http.Response(
      jsonEncode({
        'error': {'code': code, 'message': 'm', 'request_id': 'r1'},
        'meta': {'request_id': 'r1'},
      }),
      status,
      headers: {'content-type': 'application/json', ...headers},
    );

/// ApiClient whose /auth/refresh is scripted by [refreshHandler]; primary
/// /customers/me always answers 401 for the old access token and 200 for
/// the rotated one.
class _ScriptedClient {
  int refreshCalls = 0;
  final Future<http.Response> Function(http.Request) refreshHandler;
  _ScriptedClient(this.refreshHandler);

  ApiClient build(SessionStore session) => ApiClient(
        session,
        baseUrl: 'https://test/api/v1',
        httpClient: MockClient((req) async {
          if (req.url.path.endsWith('/auth/refresh')) {
            refreshCalls++;
            return refreshHandler(req);
          }
          if (req.headers['Authorization'] == 'Bearer new-access') {
            return _ok({'ok': true});
          }
          return _err(401, 'UNAUTHENTICATED');
        }),
      );
}

Future<SessionStore> _sessionWithTokens() async {
  final s = SessionStore(_MemoryStore());
  await s.saveTokens('old-access', 'old-refresh');
  return s;
}

class _StubRepo extends CustomerRepository {
  int meCalls = 0;
  Object? failNextMeWith;
  _StubRepo(super.api);

  @override
  Future<Customer> me() async {
    meCalls++;
    final f = failNextMeWith;
    if (f != null) {
      failNextMeWith = null;
      throw f;
    }
    return const Customer(id: 9, name: 'H1 Smoke Tester', mobileNumber: '+919999999999');
  }
}

void main() {
  group('ApiClient refresh outcome classification', () {
    test('transient network failure during refresh preserves credentials',
        () async {
      final session = await _sessionWithTokens();
      final scripted = _ScriptedClient(
          (req) async => throw http.ClientException('network down'));
      final client = scripted.build(session);

      await expectLater(
        client.get('/customers/me'),
        throwsA(isA<ApiException>()
            .having((e) => e.statusCode, 'statusCode', 503)
            .having((e) => e.code, 'code', 'SESSION_REFRESH_UNAVAILABLE')),
      );
      expect(scripted.refreshCalls, 1);
      expect(await session.accessToken, 'old-access');
      expect(await session.refreshToken, 'old-refresh');
    });

    test('server 5xx during refresh preserves credentials', () async {
      final session = await _sessionWithTokens();
      final scripted =
          _ScriptedClient((req) async => _err(503, 'INTERNAL_ERROR'));
      final client = scripted.build(session);

      await expectLater(
        client.get('/customers/me'),
        throwsA(isA<ApiException>()
            .having((e) => e.statusCode, 'statusCode', 503)
            .having((e) => e.code, 'code', 'SESSION_REFRESH_UNAVAILABLE')),
      );
      expect(await session.accessToken, 'old-access');
      expect(await session.refreshToken, 'old-refresh');
    });

    test('429 during refresh preserves credentials for later retry', () async {
      final session = await _sessionWithTokens();
      final scripted = _ScriptedClient((req) async =>
          _err(429, 'RATE_LIMITED', {'retry-after': '30'}));
      final client = scripted.build(session);

      await expectLater(
        client.get('/customers/me'),
        throwsA(isA<ApiException>()
            .having((e) => e.statusCode, 'statusCode', 503)
            .having((e) => e.code, 'code', 'SESSION_REFRESH_UNAVAILABLE')),
      );
      expect(await session.accessToken, 'old-access');
      expect(await session.refreshToken, 'old-refresh');
    });

    test('malformed refresh success payload preserves credentials', () async {
      final session = await _sessionWithTokens();
      final scripted = _ScriptedClient((req) async => _ok(<String, dynamic>{}));
      final client = scripted.build(session);

      await expectLater(
        client.get('/customers/me'),
        throwsA(isA<ApiException>()
            .having((e) => e.statusCode, 'statusCode', 503)
            .having((e) => e.code, 'code', 'SESSION_REFRESH_UNAVAILABLE')),
      );
      expect(await session.accessToken, 'old-access');
      expect(await session.refreshToken, 'old-refresh');
    });

    test('definitive 401 refresh rejection clears the session', () async {
      final session = await _sessionWithTokens();
      final scripted =
          _ScriptedClient((req) async => _err(401, 'TOKEN_EXPIRED'));
      final client = scripted.build(session);

      await expectLater(client.get('/customers/me'), throwsA(isA<ApiException>()));
      expect(await session.accessToken, isNull);
      expect(await session.refreshToken, isNull);
    });

    test('definitive 403 refresh rejection clears the session', () async {
      final session = await _sessionWithTokens();
      final scripted =
          _ScriptedClient((req) async => _err(403, 'FORBIDDEN'));
      final client = scripted.build(session);

      await expectLater(client.get('/customers/me'), throwsA(isA<ApiException>()));
      expect(await session.accessToken, isNull);
      expect(await session.refreshToken, isNull);
    });

    test('successful refresh rotates tokens and retries once', () async {
      final session = await _sessionWithTokens();
      final scripted = _ScriptedClient(
        (req) async => _ok({
          'access_token': 'new-access',
          'refresh_token': 'new-refresh',
        }),
      );
      final client = scripted.build(session);

      final resp = await client.get('/customers/me');
      expect((resp.data as Map)['ok'], isTrue);
      expect(await session.accessToken, 'new-access');
      expect(await session.refreshToken, 'new-refresh');
      expect(scripted.refreshCalls, 1);
    });

    test('concurrent 401s share a single refresh (no duplicate rotation)',
        () async {
      final session = await _sessionWithTokens();
      final scripted = _ScriptedClient((req) async {
        await Future<void>.delayed(const Duration(milliseconds: 50));
        return _ok({
          'access_token': 'new-access',
          'refresh_token': 'new-refresh',
        });
      });
      final client = scripted.build(session);

      final results = await Future.wait([
        client.get('/customers/me'),
        client.get('/customers/me'),
      ]);
      expect(results.every((r) => (r.data as Map)['ok'] == true), isTrue);
      expect(scripted.refreshCalls, 1);
    });

    test('primary-call network failure preserves credentials, no refresh',
        () async {
      final session = await _sessionWithTokens();
      var refreshCalls = 0;
      final client = ApiClient(
        session,
        baseUrl: 'https://test/api/v1',
        httpClient: MockClient((req) async {
          if (req.url.path.endsWith('/auth/refresh')) {
            refreshCalls++;
            return _ok({});
          }
          throw http.ClientException('socket closed');
        }),
      );

      await expectLater(
        client.get('/customers/me'),
        throwsA(isA<ApiException>()
            .having((e) => e.statusCode, 'statusCode', 0)
            .having((e) => e.code, 'code', 'NETWORK_ERROR')),
      );
      expect(refreshCalls, 0);
      expect(await session.accessToken, 'old-access');
      expect(await session.refreshToken, 'old-refresh');
    });
  });

  group('SplashGate session initialization', () {
    Widget app(SessionStore session, CustomerRepository repo) => MaterialApp(
          home: SplashGate(
            repo: repo,
            session: session,
            paymentService: PaymentService(repo),
          ),
        );

    Future<void> settle(WidgetTester tester) async {
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));
    }

    testWidgets('no credentials routes straight to Login without API call',
        (tester) async {
      final session = SessionStore(_MemoryStore());
      await session.setOnboardingCompleted();
      final repo = _StubRepo(ApiClient(session, baseUrl: 'https://test/api/v1'));

      await tester.pumpWidget(app(session, repo));
      await settle(tester);

      expect(find.byType(LoginScreen), findsOneWidget);
      expect(repo.meCalls, 0);
      expect(tester.takeException(), isNull);
    });

    testWidgets(
        'transient failure keeps credentials, shows Retry, then succeeds',
        (tester) async {
      final session = await _sessionWithTokens();
      await session.setOnboardingCompleted();
      final client = ApiClient(
        session,
        baseUrl: 'https://test/api/v1',
        httpClient: MockClient((req) async => _ok(const [])),
      );
      final repo = _StubRepo(client)
        ..failNextMeWith = const ApiException(
          statusCode: 0,
          code: 'NETWORK_ERROR',
          message: 'Network error. Please check your connection and retry.',
        );

      await tester.pumpWidget(app(session, repo));
      await settle(tester);

      // Error state with Retry — not Login, and credentials intact.
      expect(find.text('Retry'), findsOneWidget);
      expect(find.byType(LoginScreen), findsNothing);
      expect(await session.accessToken, 'old-access');
      expect(await session.refreshToken, 'old-refresh');

      await tester.tap(find.text('Retry'));
      await tester.pumpAndSettle();

      expect(find.byType(HomeShell), findsOneWidget);
      expect(repo.meCalls, greaterThanOrEqualTo(2));
      expect(await session.accessToken, 'old-access');
      expect(tester.takeException(), isNull);
    });

    testWidgets('valid persisted session opens Home directly', (tester) async {
      final session = await _sessionWithTokens();
      await session.setOnboardingCompleted();
      final client = ApiClient(
        session,
        baseUrl: 'https://test/api/v1',
        httpClient: MockClient((req) async => _ok(const [])),
      );
      final repo = _StubRepo(client);

      await tester.pumpWidget(app(session, repo));
      await tester.pumpAndSettle();

      expect(find.byType(HomeShell), findsOneWidget);
      expect(find.byType(LoginScreen), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('definitive 401 at splash routes to Login', (tester) async {
      final session = await _sessionWithTokens();
      await session.setOnboardingCompleted();
      final repo = _StubRepo(ApiClient(session, baseUrl: 'https://test/api/v1'))
        ..failNextMeWith = const ApiException(
          statusCode: 401,
          code: 'UNAUTHENTICATED',
          message: 'expired',
        );

      await tester.pumpWidget(app(session, repo));
      await settle(tester);

      expect(find.byType(LoginScreen), findsOneWidget);
      expect(find.byType(HomeShell), findsNothing);
      expect(tester.takeException(), isNull);
    });
  });

  group('SplashGate x ApiClient composition (expired access token)',
      () {
    // Real ApiClient + SplashGate: the access token is expired (primary
    // 401) and the refresh outcome varies by scenario. Transient refresh
    // failures must land on SplashGate's Retry state with credentials
    // preserved; only definitive 401/403 may clear + route to Login.
    late _RefreshScript script;
    late SessionStore session;
    late CustomerRepository repo;

    setUp(() async {
      script = _RefreshScript();
      session = await _sessionWithTokens();
      await session.setOnboardingCompleted();
      final client = ApiClient(
        session,
        baseUrl: 'https://test/api/v1',
        httpClient: MockClient(script.handle),
      );
      repo = CustomerRepository(client);
    });

    Widget app() => MaterialApp(
          home: SplashGate(
            repo: repo,
            session: session,
            paymentService: PaymentService(repo),
          ),
        );

    Future<void> settle(WidgetTester tester) async {
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));
    }

    testWidgets('refresh 429 -> Retry state, credentials preserved, '
        'manual retry then succeeds', (tester) async {
      script.mode = '429';
      await tester.pumpWidget(app());
      await settle(tester);

      expect(find.text('Retry'), findsOneWidget);
      expect(find.byType(LoginScreen), findsNothing);
      expect(await session.accessToken, 'old-access');
      expect(await session.refreshToken, 'old-refresh');
      expect(script.refreshCalls, 1);

      script.mode = 'success';
      await tester.tap(find.text('Retry'));
      await tester.pumpAndSettle();

      expect(find.byType(HomeShell), findsOneWidget);
      expect(await session.accessToken, 'new-access');
      expect(await session.refreshToken, 'new-refresh');
      expect(script.refreshCalls, 2); // one per attempt, never concurrent dupes
      expect(tester.takeException(), isNull);
    });

    testWidgets('refresh 5xx -> Retry state, credentials preserved',
        (tester) async {
      script.mode = '500';
      await tester.pumpWidget(app());
      await settle(tester);

      expect(find.text('Retry'), findsOneWidget);
      expect(find.byType(LoginScreen), findsNothing);
      expect(await session.accessToken, 'old-access');
      expect(await session.refreshToken, 'old-refresh');
      expect(tester.takeException(), isNull);
    });

    testWidgets('refresh network failure -> Retry state, credentials preserved',
        (tester) async {
      script.mode = 'network';
      await tester.pumpWidget(app());
      await settle(tester);

      expect(find.text('Retry'), findsOneWidget);
      expect(find.byType(LoginScreen), findsNothing);
      expect(await session.accessToken, 'old-access');
      expect(await session.refreshToken, 'old-refresh');
      expect(tester.takeException(), isNull);
    });

    testWidgets('unexpected refresh 400 -> Retry state, credentials preserved',
        (tester) async {
      script.mode = '400';
      await tester.pumpWidget(app());
      await settle(tester);

      expect(find.text('Retry'), findsOneWidget);
      expect(find.byType(LoginScreen), findsNothing);
      expect(await session.accessToken, 'old-access');
      expect(await session.refreshToken, 'old-refresh');
      expect(tester.takeException(), isNull);
    });

    testWidgets('definitive refresh 401 -> Login and credentials cleared',
        (tester) async {
      script.mode = '401';
      await tester.pumpWidget(app());
      await settle(tester);

      expect(find.byType(LoginScreen), findsOneWidget);
      expect(find.text('Retry'), findsNothing);
      expect(await session.accessToken, isNull);
      expect(await session.refreshToken, isNull);
      expect(tester.takeException(), isNull);
    });

    testWidgets('definitive refresh 403 -> Login and credentials cleared',
        (tester) async {
      script.mode = '403';
      await tester.pumpWidget(app());
      await settle(tester);

      expect(find.byType(LoginScreen), findsOneWidget);
      expect(await session.accessToken, isNull);
      expect(await session.refreshToken, isNull);
      expect(tester.takeException(), isNull);
    });

    testWidgets('successful refresh -> Home directly', (tester) async {
      script.mode = 'success';
      await tester.pumpWidget(app());
      await tester.pumpAndSettle();

      expect(find.byType(HomeShell), findsOneWidget);
      expect(await session.accessToken, 'new-access');
      expect(await session.refreshToken, 'new-refresh');
      expect(script.refreshCalls, 1);
      expect(tester.takeException(), isNull);
    });

    test('refresh success then second protected 401: no second refresh, '
        'rotated credentials preserved', () async {
      script.mode = 'successThen401';
      final client = ApiClient(
        session,
        baseUrl: 'https://test/api/v1',
        httpClient: MockClient(script.handle),
      );

      await expectLater(
        client.get('/customers/me'),
        throwsA(isA<ApiException>()
            .having((e) => e.statusCode, 'statusCode', 401)),
      );
      expect(script.refreshCalls, 1);
      expect(await session.accessToken, 'new-access');
      expect(await session.refreshToken, 'new-refresh');
    });
  });
}

/// Scripted server for the composition tests: primary endpoints reject the
/// old access token (401), accept the rotated one (except successThen401),
/// and /auth/refresh behaves according to [mode].
class _RefreshScript {
  String mode = 'success';
  int refreshCalls = 0;

  Future<http.Response> handle(http.Request req) async {
    final path = req.url.path;
    if (path.endsWith('/auth/refresh')) {
      refreshCalls++;
      return switch (mode) {
        '429' => _err(429, 'RATE_LIMITED', {'retry-after': '30'}),
        '500' => _err(500, 'INTERNAL_ERROR'),
        '400' => _err(400, 'BAD_REQUEST'),
        '401' => _err(401, 'TOKEN_EXPIRED'),
        '403' => _err(403, 'FORBIDDEN'),
        'network' => throw http.ClientException('network down'),
        _ => _ok({
            'access_token': 'new-access',
            'refresh_token': 'new-refresh',
          }),
      };
    }
    if (path.endsWith('/customers/me')) {
      final authed = req.headers['Authorization'] == 'Bearer new-access' &&
          mode != 'successThen401';
      return authed
          ? _ok({
              'id': 9,
              'name': 'H1 Smoke Tester',
              'mobile_number': '+919999999999',
              'email': null,
            })
          : _err(401, 'UNAUTHENTICATED');
    }
    return _ok(const <dynamic>[]);
  }
}
