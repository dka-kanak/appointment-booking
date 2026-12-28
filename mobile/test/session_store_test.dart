import 'package:appointment_booking/core/session_store.dart';
import 'package:flutter_test/flutter_test.dart';

/// In-memory [TokenStore] double with optional write-failure injection.
///
/// These tests exercise [SessionStore] logic only; they make no claim about
/// Android Keystore behaviour or on-device persistence.
class _FakeTokenStore implements TokenStore {
  final Map<String, String> data = {};

  /// When set, [write] throws for this key (message carries no values).
  String? failOnWriteKey;

  @override
  Future<String?> read(String key) async => data[key];

  @override
  Future<void> write(String key, String value) async {
    if (failOnWriteKey == key) {
      throw StateError('storage unavailable');
    }
    data[key] = value;
  }

  @override
  Future<void> delete(String key) async => data.remove(key);

  @override
  Future<void> clear() async => data.clear();
}

void main() {
  group('SessionStore token persistence (fake store)', () {
    test('saveTokens stores the pair and bumps generation', () async {
      final store = _FakeTokenStore();
      final session = SessionStore(store);

      await session.saveTokens('access-test-value', 'refresh-test-value');

      expect(await session.accessToken, 'access-test-value');
      expect(await session.refreshToken, 'refresh-test-value');
      expect(session.sessionGeneration, 1);
    });

    test('second saveTokens replaces the pair and bumps generation', () async {
      final store = _FakeTokenStore();
      final session = SessionStore(store);

      await session.saveTokens('access-one', 'refresh-one');
      await session.saveTokens('access-two', 'refresh-two');

      expect(await session.accessToken, 'access-two');
      expect(await session.refreshToken, 'refresh-two');
      expect(session.sessionGeneration, 2);
    });

    test('clearSession removes tokens and device id, resets generation',
        () async {
      final store = _FakeTokenStore();
      final session = SessionStore(store);

      await session.saveTokens('access-test-value', 'refresh-test-value');
      await session.saveDeviceId(42);
      await session.clearSession();

      expect(await session.accessToken, isNull);
      expect(await session.refreshToken, isNull);
      expect(await session.deviceId, isNull);
      expect(session.sessionGeneration, 0);
    });

    test('device id and onboarding flag round-trip', () async {
      final store = _FakeTokenStore();
      final session = SessionStore(store);

      await session.saveDeviceId(7);
      await session.setOnboardingCompleted();

      expect(await session.deviceId, 7);
      expect(await session.onboardingCompleted, isTrue);
    });

    test('write failure propagates, bumps no generation, leaks no token value',
        () async {
      final store = _FakeTokenStore()..failOnWriteKey = 'access_token';
      final session = SessionStore(store);

      Object? error;
      try {
        await session.saveTokens('access-secret-x', 'refresh-secret-y');
      } catch (e) {
        error = e;
      }

      expect(error, isNotNull);
      expect(error.toString(), isNot(contains('access-secret-x')));
      expect(error.toString(), isNot(contains('refresh-secret-y')));
      expect(session.sessionGeneration, 0);
      expect(await session.accessToken, isNull);
      expect(await session.refreshToken, isNull);
    });

    // Documents CURRENT (non-atomic) behaviour: saveTokens writes access
    // then refresh sequentially, so a refresh-write failure leaves an
    // access token without its pair. Atomic persistence is a known,
    // deferred risk (Stage 8.1 scope) — this test pins the behaviour so
    // a future fix changes it deliberately.
    test('documents current non-atomic behaviour on refresh-write failure',
        () async {
      final store = _FakeTokenStore()..failOnWriteKey = 'refresh_token';
      final session = SessionStore(store);

      Object? error;
      try {
        await session.saveTokens('access-secret-x', 'refresh-secret-y');
      } catch (e) {
        error = e;
      }

      expect(error, isNotNull);
      expect(error.toString(), isNot(contains('access-secret-x')));
      expect(error.toString(), isNot(contains('refresh-secret-y')));
      expect(await session.accessToken, 'access-secret-x');
      expect(await session.refreshToken, isNull);
      expect(session.sessionGeneration, 0);
    });
  });
}
