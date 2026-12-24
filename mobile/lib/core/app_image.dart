import 'package:flutter/material.dart';

import 'authenticated_image_provider.dart';
import 'image_url.dart';

/// Network image with centralized URL resolution and a caller-supplied
/// fallback for every failure mode: null/empty/invalid URL, load error,
/// or HTTP error. While loading, the fallback is shown in the same box
/// (no broken-image icon, no layout jump); once loaded, the image wins.
class AppImage extends StatelessWidget {
  final String? url;
  final Widget fallback;
  final double? width;
  final double? height;
  final BoxFit fit;

  const AppImage({
    super.key,
    required this.url,
    required this.fallback,
    this.width,
    this.height,
    this.fit = BoxFit.cover,
  });

  @override
  Widget build(BuildContext context) {
    final uri = resolveImageUrl(url);
    if (uri == null) return fallback;
    // Customer-authenticated image endpoint URLs (/api/v1/images/...)
    // are fetched with the current session's Bearer token.
    if (uri.path.startsWith('/api/v1/images/')) {
      final provider = AuthenticatedImageProvider(uri.toString());
      return Image(
        image: provider,
        width: width,
        height: height,
        fit: fit,
        loadingBuilder: (context, child, progress) =>
            progress == null ? child : fallback,
        errorBuilder: (context, error, stackTrace) => fallback,
      );
    }
    return Image.network(
      uri.toString(),
      width: width,
      height: height,
      fit: fit,
      loadingBuilder: (context, child, progress) =>
          progress == null ? child : fallback,
      errorBuilder: (context, error, stackTrace) => fallback,
    );
  }
}

/// Circular avatar backed by [AppImage]; [fallbackChild] (typically an
/// icon) is shown whenever no usable image exists or loading fails.
class AppAvatar extends StatelessWidget {
  final String? url;
  final double radius;
  final Widget fallbackChild;

  const AppAvatar({
    super.key,
    required this.url,
    required this.fallbackChild,
    this.radius = 20,
  });

  @override
  Widget build(BuildContext context) {
    return ClipOval(
      child: AppImage(
        url: url,
        width: radius * 2,
        height: radius * 2,
        fallback: CircleAvatar(
          radius: radius,
          child: fallbackChild,
        ),
      ),
    );
  }
}
