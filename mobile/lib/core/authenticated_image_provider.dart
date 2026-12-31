import 'dart:async';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/foundation.dart';
import 'package:flutter/painting.dart';
import 'package:http/http.dart' as http;

import 'config.dart';
import 'session_store.dart';

/// Cache key for [AuthenticatedImageProvider]. The key embeds the
/// session generation so that cached image bytes are never shared
/// across accounts/sessions (cache isolation).
class AuthenticatedImageKey {
  final String url;
  final int sessionGeneration;

  const AuthenticatedImageKey(this.url, this.sessionGeneration);

  @override
  bool operator ==(Object other) =>
      other is AuthenticatedImageKey &&
      other.url == url &&
      other.sessionGeneration == sessionGeneration;

  @override
  int get hashCode => Object.hash(url, sessionGeneration);
}

/// Fetches images from the backend's customer-authenticated image
/// endpoint (`/api/v1/images/...`) and attaches the current access
/// token as an `Authorization: Bearer <token>` header.
///
/// - The token is read from the [SessionStore] at request time (never
///   baked in at provider construction, so token rotation is honored).
/// - Requests to cleartext remote hosts (or non-HTTPS/non-local schemes)
///   fail before any request is sent; see [AppConfig.isSecureOrLocalDev].
/// - The token is never placed in the URL or logged.
/// - Errors (network, non-200 status, invalid/empty bytes) surface as
///   image load errors, letting the caller show its fallback.
class AuthenticatedImageProvider extends ImageProvider<AuthenticatedImageKey> {
  static const Duration _requestTimeout = Duration(seconds: 10);

  final String _url;
  final SessionStore? _session;
  final http.Client _client;

  AuthenticatedImageProvider(this._url, {this._session, http.Client? client})
      : _client = client ?? http.Client();

  /// Global session store (set by main) so image widgets do not need
  /// to thread the store through every call site.
  static SessionStore? _globalSession;

  static void setGlobalSessionStore(SessionStore store) =>
      _globalSession = store;

  static SessionStore? get globalSessionStore => _globalSession;

  SessionStore? get _effectiveSession => _session ?? _globalSession;

  @override
  Future<AuthenticatedImageKey> obtainKey(ImageConfiguration configuration) async {
    final store = _effectiveSession;
    final generation = store?.sessionGeneration ?? 0;
    return AuthenticatedImageKey(_url, generation);
  }

  @override
  ImageStreamCompleter loadImage(
      AuthenticatedImageKey key, ImageDecoderCallback decode) {
    return MultiFrameImageStreamCompleter(
      codec: _loadAsync(key, decode),
      scale: 1.0,
      debugLabel: 'AuthenticatedImage(${describeIdentity(key.url)})',
    );
  }

  Future<ui.Codec> _loadAsync(
      AuthenticatedImageKey key, ImageDecoderCallback decode) async {
    final bytes = await _fetchBytes();
    if (bytes.isEmpty) {
      throw Exception('Empty image response');
    }
    final buffer = await ui.ImmutableBuffer.fromUint8List(bytes);
    return decode(buffer);
  }

  Future<Uint8List> _fetchBytes() async {
    final uri = Uri.tryParse(_url);
    if (uri == null || !uri.hasScheme) {
      throw Exception('Invalid image URL');
    }
    // Same cleartext policy as ApiClient (PRD §17.1): never send the
    // Bearer token — or any request — to a cleartext remote host or a
    // non-HTTPS/non-local scheme. The thrown error surfaces through the
    // normal image error/fallback path.
    if (!AppConfig.isSecureOrLocalDev(uri)) {
      throw Exception('Insecure image URL');
    }
    final store = _effectiveSession;
    if (store == null) {
      throw Exception('No session store available');
    }
    // Read the token at request time: rotation is honored.
    final token = await store.accessToken;
    final headers = <String, String>{};
    if (token != null && token.isNotEmpty) {
      headers['Authorization'] = 'Bearer $token';
    }
    final response = await _client
        .get(uri, headers: headers)
        .timeout(_requestTimeout, onTimeout: () => throw Exception('Request timeout'));
    if (response.statusCode != 200) {
      throw Exception('Image request failed: ${response.statusCode}');
    }
    return response.bodyBytes;
  }
}

/// Clears Flutter's image cache so cached images (e.g. from a previous
/// account/session) are not reused after logout or definitive session
/// invalidation.
Future<void> clearImageCache() async {
  final binding = PaintingBinding.instance;
  binding.imageCache.clear();
}
