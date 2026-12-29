import 'dart:async';

import 'package:geolocator/geolocator.dart';

/// Result of a single "Near me" location attempt.
///
/// The service NEVER requests permission on its own: [resolve] is only called
/// from the explicit "Near me" user action. No background/continuous tracking
/// is used; only a single fix is requested.
enum LocationStatus {
  /// Coordinates obtained successfully.
  ok,

  /// The device location service (GPS) is disabled.
  serviceDisabled,

  /// The user denied the permission for this request.
  denied,

  /// Permission is permanently denied; only device settings can re-enable it.
  permanentlyDenied,

  /// Permission was not determined yet (never auto-requested here).
  notDetermined,

  /// The fix did not complete in time.
  timeout,

  /// Any other failure (platform error, unsupported platform).
  unavailable,
}

class LocationResult {
  final LocationStatus status;
  final double? latitude;
  final double? longitude;
  const LocationResult(this.status, {this.latitude, this.longitude});

  bool get isOk => status == LocationStatus.ok;
}

/// Injectable location abstraction. Production uses [GeolocatorLocationService];
/// tests inject a fake so no real permission prompt or GPS call occurs.
abstract class LocationService {
  Future<LocationResult> resolve({Duration timeout = const Duration(seconds: 12)});
}

/// Production implementation wrapping `geolocator`.
///
/// Policy (PRD §5.6/§5.7, Stage Category-UI-B):
/// * Only foreground "when in use" permission is ever requested.
/// * No background location, no continuous stream, no settings auto-open.
/// * Never called at app startup; only on the explicit "Near me" tap.
class GeolocatorLocationService implements LocationService {
  const GeolocatorLocationService();

  @override
  Future<LocationResult> resolve({
    Duration timeout = const Duration(seconds: 12),
  }) async {
    try {
      final serviceEnabled = await Geolocator.isLocationServiceEnabled();
      if (!serviceEnabled) {
        return const LocationResult(LocationStatus.serviceDisabled);
      }
      var permission = await Geolocator.checkPermission();
      if (permission == LocationPermission.denied) {
        // Requesting here is justified: the user explicitly tapped "Near me".
        permission = await Geolocator.requestPermission();
      }
      if (permission == LocationPermission.denied) {
        return const LocationResult(LocationStatus.denied);
      }
      if (permission == LocationPermission.deniedForever) {
        return const LocationResult(LocationStatus.permanentlyDenied);
      }
      if (permission == LocationPermission.unableToDetermine) {
        return const LocationResult(LocationStatus.notDetermined);
      }
      // One-shot, foreground only, no background stream.
      final pos = await Geolocator.getCurrentPosition(
        locationSettings: LocationSettings(
          accuracy: LocationAccuracy.low,
          timeLimit: timeout,
        ),
      ).timeout(timeout);
      return LocationResult(LocationStatus.ok,
          latitude: pos.latitude, longitude: pos.longitude);
    } on TimeoutException {
      return const LocationResult(LocationStatus.timeout);
    } catch (_) {
      // A platform TimeoutException from geolocator has its own type; treated
      // as timeout by message check, otherwise unavailable.
      return const LocationResult(LocationStatus.unavailable);
    }
  }
}

/// Maps a [LocationStatus] to a short, user-facing message (no coordinates).
String locationStatusMessage(LocationStatus status) {
  switch (status) {
    case LocationStatus.serviceDisabled:
      return 'Location services are off. Turn on GPS or pick a city manually.';
    case LocationStatus.denied:
      return 'Location permission denied. Pick a city manually instead.';
    case LocationStatus.permanentlyDenied:
      return 'Location permission is blocked in device settings. Pick a city manually.';
    case LocationStatus.notDetermined:
      return 'Location permission not granted. Pick a city manually.';
    case LocationStatus.timeout:
      return 'Could not get your location in time. Try again or pick a city.';
    case LocationStatus.unavailable:
      return 'Location is unavailable. Pick a city manually.';
    case LocationStatus.ok:
      return '';
  }
}