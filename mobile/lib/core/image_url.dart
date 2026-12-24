import 'config.dart';

/// Resolves a backend image reference against the configured API origin.
///
/// Backend DTOs return root-relative Odoo paths (e.g.
/// `/web/image/appointment.business/3/logo`). Dart's `NetworkImage` cannot
/// resolve those, so they are resolved here against the **origin**
/// (scheme + host + port) of [AppConfig.apiBaseUrl] — never against the
/// `/api/v1` path prefix, and never via naive string concatenation.
///
/// Returns `null` for anything that should render a fallback instead:
/// null/empty/whitespace values, unparsable values, unsupported schemes
/// (anything but http/https), protocol-relative `//host/...` references,
/// and absolute URLs without a host. Invalid input is never silently
/// rewritten into a different valid URL.
Uri? resolveImageUrl(String? raw, {String? baseUrl}) {
  final value = raw?.trim() ?? '';
  if (value.isEmpty || value.contains(' ')) return null;

  final parsed = Uri.tryParse(value);
  if (parsed == null) return null;

  if (parsed.hasScheme) {
    final scheme = parsed.scheme.toLowerCase();
    if ((scheme != 'http' && scheme != 'https') || parsed.host.isEmpty) {
      return null;
    }
    return parsed;
  }
  if (parsed.hasAuthority) {
    // Protocol-relative reference (//host/path): refusing is safer than
    // guessing a scheme/host rewrite.
    return null;
  }

  final base = Uri.tryParse(baseUrl ?? AppConfig.apiBaseUrl);
  if (base == null || base.host.isEmpty) return null;
  final scheme = base.scheme.toLowerCase();
  if (scheme != 'http' && scheme != 'https') return null;

  var path = parsed.path;
  if (path.isEmpty) return null;
  if (!path.startsWith('/')) path = '/$path';
  return Uri(
    scheme: scheme,
    host: base.host,
    port: base.hasPort ? base.port : null,
    path: path,
    query: parsed.hasQuery ? parsed.query : null,
  );
}
