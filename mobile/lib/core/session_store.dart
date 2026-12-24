import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Minimal storage contract so unit tests can inject an in-memory store.
abstract class TokenStore {
  Future<String?> read(String key);
  Future<void> write(String key, String value);
  Future<void> delete(String key);
  Future<void> clear();
}

class SecureTokenStore implements TokenStore {
  final FlutterSecureStorage _storage;
  SecureTokenStore([FlutterSecureStorage? storage])
      : _storage = storage ??
            const FlutterSecureStorage(
              aOptions: AndroidOptions(encryptedSharedPreferences: true),
            );

  @override
  Future<String?> read(String key) => _storage.read(key: key);

  @override
  Future<void> write(String key, String value) =>
      _storage.write(key: key, value: value);

  @override
  Future<void> delete(String key) => _storage.delete(key: key);

  @override
  Future<void> clear() => _storage.deleteAll();
}

/// Holds the opaque access/refresh tokens and the registered device id in
/// Android Keystore-backed storage (API_SPEC §8.2). Tokens are never logged,
/// never placed in URLs, and never embedded in the app binary.
class SessionStore {
  static const _kAccess = 'access_token';
  static const _kRefresh = 'refresh_token';
  static const _kDeviceId = 'device_id';
  static const _kOnboarded = 'onboarding_completed';

  final TokenStore _store;

  /// Monotonic session generation. Bumped whenever tokens are (re)saved
  /// (login / refresh rotation) and reset on clearSession. Used by the
  /// authenticated image provider to build session-isolated image cache
  /// keys, so images from one account are never reused for another.
  int _sessionGeneration = 0;

  SessionStore(this._store);

  int get sessionGeneration => _sessionGeneration;

  Future<String?> get accessToken => _store.read(_kAccess);
  Future<String?> get refreshToken => _store.read(_kRefresh);
  Future<int?> get deviceId async {
    final raw = await _store.read(_kDeviceId);
    return raw == null ? null : int.tryParse(raw);
  }

  Future<bool> get onboardingCompleted async =>
      (await _store.read(_kOnboarded)) == '1';

  Future<void> saveTokens(String access, String refresh) async {
    await _store.write(_kAccess, access);
    await _store.write(_kRefresh, refresh);
    _sessionGeneration++;
  }

  Future<void> saveDeviceId(int id) => _store.write(_kDeviceId, '$id');

  Future<void> setOnboardingCompleted() =>
      _store.write(_kOnboarded, '1');

  Future<void> clearSession() async {
    await _store.delete(_kAccess);
    await _store.delete(_kRefresh);
    await _store.delete(_kDeviceId);
    _sessionGeneration = 0;
  }
}
