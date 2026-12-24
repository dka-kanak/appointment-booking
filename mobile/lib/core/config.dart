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

  /// True only for local/development hosts. Production must use HTTPS
  /// (PRD §17.1); the app refuses to attach tokens to cleartext remote hosts.
  static bool get allowCleartextLocal {
    final uri = Uri.tryParse(apiBaseUrl);
    if (uri == null || uri.scheme != 'http') return false;
    const localHosts = {'10.0.2.2', '127.0.0.1', 'localhost', '192.168.'};
    final host = uri.host;
    return localHosts.contains(host) || host.startsWith('192.168.');
  }
}
