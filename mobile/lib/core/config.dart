/// Runtime configuration. The base URL is supplied at build/run time via
/// `--dart-define=API_BASE_URL=...` (flavor/environment config, API_SPEC
/// §8.6). No secrets are ever compiled into the app.
///
/// Defaults:
/// - Android emulator: http://10.0.2.2:8092/api/v1
/// - Physical device via `adb reverse tcp:8092 tcp:8092`: same host works.
/// - LAN/staging: pass the real staging origin explicitly.
class AppConfig {
  static const String _envBase = String.fromEnvironment(
    'API_BASE_URL',
    defaultValue: 'http://10.0.2.2:8092/api/v1',
  );

  static String get apiBaseUrl => _envBase.replaceAll(RegExp(r'/+$'), '');

  /// Hosts explicitly permitted for cleartext development HTTP: the
  /// Android emulator loopback alias, loopback, and the development LAN
  /// prefix. This allowlist must not be widened to other private ranges
  /// without approval.
  static bool isLocalDevHost(String host) {
    final normalized = host.toLowerCase();
    if (normalized == '10.0.2.2' ||
        normalized == '127.0.0.1' ||
        normalized == 'localhost') {
      return true;
    }
    // 192.168.* means a full dotted-quad IPv4 LAN address only. A bare
    // prefix check would also admit lookalike hostnames such as
    // "192.168.evil.com", so every octet must be numeric (0-255).
    final parts = normalized.split('.');
    if (parts.length != 4 || parts[0] != '192' || parts[1] != '168') {
      return false;
    }
    for (final part in parts.sublist(2)) {
      if (part.isEmpty ||
          part.length > 3 ||
          !RegExp(r'^\d+$').hasMatch(part) ||
          int.parse(part) > 255) {
        return false;
      }
    }
    return true;
  }

  /// Shared cleartext policy (PRD §17.1): a URL is permitted only over
  /// HTTPS (any host) or HTTP to an explicitly permitted local
  /// development host. All other schemes and cleartext remote hosts are
  /// prohibited. Callers must fail fast before sending any request —
  /// token-bearing or not — to a prohibited URL.
  static bool isSecureOrLocalDev(Uri uri) {
    if (uri.host.isEmpty) return false;
    final scheme = uri.scheme.toLowerCase();
    if (scheme == 'https') return true;
    if (scheme == 'http') return isLocalDevHost(uri.host);
    return false;
  }

  /// True only when the configured base URL uses cleartext HTTP to a
  /// permitted local/development host.
  static bool get allowCleartextLocal {
    final uri = Uri.tryParse(apiBaseUrl);
    return uri != null &&
        uri.scheme.toLowerCase() == 'http' &&
        isLocalDevHost(uri.host);
  }
}
