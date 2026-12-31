import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:http/http.dart' as http;

import 'authenticated_image_provider.dart';
import 'config.dart';
import 'session_store.dart';

/// Structured API error decoded from the standard error envelope
/// (API_SPEC §1.5): `{error: {code, message, details, request_id}, meta}`.
class ApiException implements Exception {
  final int statusCode;
  final String code;
  final String message;
  final int? retryAfterSeconds;
  final String? requestId;

  const ApiException({
    required this.statusCode,
    required this.code,
    required this.message,
    this.retryAfterSeconds,
    this.requestId,
  });

  bool get isUnauthorized => statusCode == 401;

  @override
  String toString() => 'ApiException($statusCode, $code): $message';
}

/// Decoded success envelope (API_SPEC §1.4/§1.7): `data` plus `meta`
/// (request_id and, for lists, limit/offset/total).
class ApiResponse {
  final dynamic data;
  final Map<String, dynamic> meta;
  ApiResponse({required this.data, required this.meta});

  int? get limit => meta['limit'] is int ? meta['limit'] as int : null;
  int? get offset => meta['offset'] is int ? meta['offset'] as int : null;
  int? get total => meta['total'] is int ? meta['total'] as int : null;
}

/// Outcome of a single-flight refresh attempt. Only [definitiveFailure]
/// (401/403 rejection of the refresh token itself) may clear the persisted
/// session; [transientFailure] preserves credentials for a later retry.
enum _RefreshOutcome { success, definitiveFailure, transientFailure }

/// HTTP client implementing the frozen mobile contract:
/// - `{data, meta}` / `{error, meta}` envelope decoding
/// - Bearer access token from secure storage
/// - Single-flight refresh on 401 (POST /auth/refresh with the refresh
///   token as Bearer, empty body — API_SPEC §3.3), one retry, then the
///   session is cleared and the app routes to login (COM-08)
/// - Caller-supplied Idempotency-Key for booking/payment mutations
/// - `429` surfaces `Retry-After` to the caller
/// Tokens/OTPs are never logged.
class ApiClient {
  final SessionStore session;
  final http.Client _http;
  final String baseUrl;
  Future<_RefreshOutcome>? _refreshInFlight;

  ApiClient(this.session, {http.Client? httpClient, String? baseUrl})
      : _http = httpClient ?? http.Client(),
        baseUrl = baseUrl ?? AppConfig.apiBaseUrl;

  static String newIdempotencyKey() {
    final rnd = Random.secure();
    final bytes = List<int>.generate(16, (_) => rnd.nextInt(256));
    return bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
  }

  Uri _uri(String path, [Map<String, String>? query]) {
    final clean = path.startsWith('/') ? path : '/$path';
    return Uri.parse('$baseUrl$clean')
        .replace(queryParameters: query?.isEmpty ?? true ? null : query);
  }

  Future<ApiResponse> get(String path,
          {Map<String, String>? query, bool auth = true}) =>
      _send('GET', path, query: query, auth: auth);

  Future<ApiResponse> post(String path,
          {Object? body, bool auth = true, String? idempotencyKey}) =>
      _send('POST', path,
          body: body, auth: auth, idempotencyKey: idempotencyKey);

  Future<ApiResponse> put(String path, {Object? body, bool auth = true}) =>
      _send('PUT', path, body: body, auth: auth);

  Future<ApiResponse> patch(String path, {Object? body, bool auth = true}) =>
      _send('PATCH', path, body: body, auth: auth);

  Future<ApiResponse> delete(String path, {bool auth = true}) =>
      _send('DELETE', path, auth: auth);

  /// An explicitly passed [token] (refresh rotation) is always attached.
  /// When none is passed, the stored access token is attached only if
  /// [includeStoredToken] is true — `auth: false` requests must never
  /// carry a stored token.
  Future<Map<String, String>> _headers(
      {String? token,
      String? idempotencyKey,
      bool includeStoredToken = true}) async {
    final headers = <String, String>{
      'Content-Type': 'application/json',
      'Accept': 'application/json',
    };
    final t = token ??
        (includeStoredToken ? await session.accessToken : null);
    if (t != null && t.isNotEmpty) headers['Authorization'] = 'Bearer $t';
    if (idempotencyKey != null) headers['Idempotency-Key'] = idempotencyKey;
    return headers;
  }

  /// Fail fast (PRD §17.1) before any request — access token, refresh
  /// token, or unauthenticated — is sent to a cleartext remote host or
  /// any non-HTTPS/non-local scheme.
  void _assertAllowedDestination(Uri uri) {
    if (!AppConfig.isSecureOrLocalDev(uri)) {
      throw const ApiException(
        statusCode: 0,
        code: 'INSECURE_BASE_URL',
        message:
            'Insecure server address. API requests require HTTPS (or a local development host).',
      );
    }
  }

  Future<ApiResponse> _send(
    String method,
    String path, {
    Map<String, String>? query,
    Object? body,
    bool auth = true,
    String? idempotencyKey,
    bool isRetry = false,
  }) async {
    _assertAllowedDestination(_uri(path, query));
    final http.Response resp;
    try {
      final headers = await _headers(
          idempotencyKey: idempotencyKey, includeStoredToken: auth);
      final encoded = body == null ? null : jsonEncode(body);
      switch (method) {
        case 'GET':
          resp = await _http.get(_uri(path, query), headers: headers);
          break;
        case 'POST':
          resp = await _http.post(_uri(path, query),
              headers: headers, body: encoded);
          break;
        case 'PUT':
          resp = await _http.put(_uri(path, query),
              headers: headers, body: encoded);
          break;
        case 'PATCH':
          resp = await _http.patch(_uri(path, query),
              headers: headers, body: encoded);
          break;
        case 'DELETE':
          resp = await _http.delete(_uri(path, query), headers: headers);
          break;
        default:
          throw ArgumentError('unsupported method $method');
      }
    } on ApiException {
      rethrow;
    } catch (_) {
      throw const ApiException(
          statusCode: 0, code: 'NETWORK_ERROR', message: 'Network error. Please check your connection and retry.');
    }

    if (resp.statusCode == 401 && auth && !isRetry) {
      final outcome = await _refreshOnce();
      if (outcome == _RefreshOutcome.success) {
        return _send(method, path,
            query: query,
            body: body,
            auth: auth,
            idempotencyKey: idempotencyKey,
            isRetry: true);
      }
      // Only a definitive auth rejection (401/403 from /auth/refresh:
      // expired/revoked/reused refresh token) may destroy the persisted
      // session. Transient failures (network, timeout, 429, 5xx,
      // malformed response) preserve credentials so a later retry can
      // still refresh. For those, surface a distinct transient signal
      // instead of the protected request's 401: callers (SplashGate in
      // particular) must not mistake a recoverable refresh outage for
      // an auth verdict and drop the user at Login while a valid
      // session is still stored.
      if (outcome == _RefreshOutcome.definitiveFailure) {
        await session.clearSession();
        // Definitive session invalidation: drop cached images so a
        // previous account's images cannot be reused.
        await clearImageCache();
      } else {
        throw const ApiException(
          statusCode: 503,
          code: 'SESSION_REFRESH_UNAVAILABLE',
          message:
              'Your session could not be refreshed. Please try again.',
        );
      }
    }
    return _decode(resp);
  }

  /// Single-flight refresh: concurrent 401s share one rotation request.
  Future<_RefreshOutcome> _refreshOnce() {
    _refreshInFlight ??=
        _doRefresh().whenComplete(() => _refreshInFlight = null);
    return _refreshInFlight!;
  }

  Future<_RefreshOutcome> _doRefresh() async {
    final refresh = await session.refreshToken;
    if (refresh == null || refresh.isEmpty) {
      return _RefreshOutcome.definitiveFailure;
    }
    // Defense in depth: never send a refresh token to a prohibited
    // cleartext/non-local destination. Unreachable via _send (which
    // fails fast first), but keeps this path safe if ever reused.
    if (!AppConfig.isSecureOrLocalDev(_uri('/auth/refresh'))) {
      return _RefreshOutcome.transientFailure;
    }
    try {
      final resp = await _http.post(
        _uri('/auth/refresh'),
        headers: await _headers(token: refresh),
        body: jsonEncode(<String, dynamic>{}),
      );
      if (resp.statusCode >= 200 && resp.statusCode < 300) {
        final decoded = _decode(resp);
        final data = decoded.data as Map<String, dynamic>;
        final access = data['access_token'] as String?;
        final newRefresh = data['refresh_token'] as String?;
        if (access == null || newRefresh == null) {
          // Malformed success payload: not an auth verdict; preserve.
          return _RefreshOutcome.transientFailure;
        }
        await session.saveTokens(access, newRefresh);
        return _RefreshOutcome.success;
      }
      // Per API_SPEC section 3.3, definitive refresh rejection is 401
      // (expired/invalid) or 403 (revoked/reused). Everything else
      // (429 rate-limited, 5xx, other 4xx) is treated as transient.
      if (resp.statusCode == 401 || resp.statusCode == 403) {
        return _RefreshOutcome.definitiveFailure;
      }
      return _RefreshOutcome.transientFailure;
    } catch (_) {
      // Network error / timeout / malformed body: transient by definition.
      return _RefreshOutcome.transientFailure;
    }
  }

  ApiResponse _decode(http.Response resp) {
    dynamic payload;
    try {
      payload = resp.body.isEmpty ? <String, dynamic>{} : jsonDecode(resp.body);
    } catch (_) {
      throw ApiException(
        statusCode: resp.statusCode,
        code: 'BAD_RESPONSE',
        message: 'Unexpected server response.',
      );
    }
    final map = payload is Map<String, dynamic> ? payload : <String, dynamic>{};
    final metaRaw = map['meta'];
    final meta = metaRaw is Map<String, dynamic> ? metaRaw : <String, dynamic>{};
    if (resp.statusCode >= 200 && resp.statusCode < 300) {
      return ApiResponse(data: map['data'], meta: meta);
    }
    final errRaw = map['error'];
    final err = errRaw is Map<String, dynamic> ? errRaw : <String, dynamic>{};
    final retryHeader = resp.headers['retry-after'];
    throw ApiException(
      statusCode: resp.statusCode,
      code: (err['code'] as String?) ?? 'ERROR',
      message: (err['message'] as String?) ??
          'Request failed (${resp.statusCode}).',
      retryAfterSeconds:
          retryHeader == null ? null : int.tryParse(retryHeader),
      requestId: (err['request_id'] as String?) ?? meta['request_id']?.toString(),
    );
  }
}

/// Decodes a Razorpay decimal-string amount ("499.00") into exact paise
/// without floating-point error. Throws [FormatException] on bad input.
int amountToPaise(String decimalAmount) {
  final match = RegExp(r'^(\d+)(?:\.(\d{1,2}))?$').firstMatch(decimalAmount.trim());
  if (match == null) {
    throw FormatException('invalid decimal amount: $decimalAmount');
  }
  final rupees = int.parse(match.group(1)!);
  final paise = int.parse((match.group(2) ?? '0').padRight(2, '0'));
  return rupees * 100 + paise;
}
