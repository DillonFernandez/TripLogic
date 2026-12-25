// Gets the phone's current location when a request needs it.

import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:geolocator/geolocator.dart';

enum LocationFailureReason {
  serviceDisabled,
  permissionDenied,
  permissionDeniedForever,
  timeout,
  unavailable,
  approximateUnavailable,
}

class LocationServiceException implements Exception {
  const LocationServiceException(this.message, {required this.reason});

  final String message;
  final LocationFailureReason reason;

  /// Returns only the message, because it can be shown to the traveller
  /// as it is.
  @override
  String toString() => message;
}

class DeviceLocationResult {
  const DeviceLocationResult({
    required this.latitude,
    required this.longitude,
    required this.accuracyMeters,
    required this.timestamp,
    required this.approximate,
  });

  final double latitude;
  final double longitude;
  final double accuracyMeters;
  final DateTime timestamp;
  final bool approximate;

  /// Whether the coordinates and the accuracy are within possible limits.
  bool get isValid {
    return latitude.isFinite &&
        latitude >= -90 &&
        latitude <= 90 &&
        longitude.isFinite &&
        longitude >= -180 &&
        longitude <= 180 &&
        accuracyMeters.isFinite &&
        accuracyMeters >= 0;
  }
}

class DeviceLocationService {
  const DeviceLocationService();

  static const Duration _locationTimeout = Duration(seconds: 20);
  static const _androidLocation = MethodChannel('trip_logic/device_location');

  /// Checks Android's main location switch, because Google's location service
  /// can look unavailable while location is on.
  Future<bool> _locationEnabled() async {
    if (!kIsWeb && defaultTargetPlatform == TargetPlatform.android) {
      return await _androidLocation.invokeMethod<bool>('isLocationEnabled') ??
          false;
    }
    return Geolocator.isLocationServiceEnabled();
  }

  /// Gets a position measured after this request, with a clear reason when that
  /// fails. With approximate access Android can return an old, rough position
  /// first, so this waits for a fresh one within the same time limit.
  Future<DeviceLocationResult> getCurrentLocation({
    bool requestPermission = true,
  }) async {
    try {
      final serviceEnabled = await _locationEnabled();

      if (!serviceEnabled) {
        throw const LocationServiceException(
          'Location services are disabled. '
          'Turn on device location and try again.',
          reason: LocationFailureReason.serviceDisabled,
        );
      }

      var permission = await Geolocator.checkPermission();

      if (permission == LocationPermission.denied && requestPermission) {
        permission = await Geolocator.requestPermission();
      }

      if (permission == LocationPermission.denied) {
        throw const LocationServiceException(
          'Location permission was denied. '
          'Allow access to use your current location.',
          reason: LocationFailureReason.permissionDenied,
        );
      }

      if (permission == LocationPermission.deniedForever) {
        throw const LocationServiceException(
          'Location permission is permanently denied. '
          'Open the app settings and allow location access.',
          reason: LocationFailureReason.permissionDeniedForever,
        );
      }

      if (permission != LocationPermission.whileInUse &&
          permission != LocationPermission.always) {
        throw const LocationServiceException(
          'Your location permission could not be checked. Please try again.',
          reason: LocationFailureReason.unavailable,
        );
      }

      final authorization = await Geolocator.getLocationAccuracy();
      final requestedAt = DateTime.now().toUtc();
      final approximate = authorization != LocationAccuracyStatus.precise;
      final locationSettings = LocationSettings(
        accuracy: LocationAccuracy.high,
        timeLimit: _locationTimeout,
      );

      final Position position;
      if (!kIsWeb &&
          defaultTargetPlatform == TargetPlatform.android &&
          approximate) {
        try {
          position =
              await Geolocator.getPositionStream(
                    locationSettings: AndroidSettings(
                      accuracy: LocationAccuracy.low,
                      maxUpdateAge: Duration.zero,
                    ),
                  )
                  .where(
                    (fix) =>
                        fix.timestamp.millisecondsSinceEpoch >=
                        requestedAt.millisecondsSinceEpoch,
                  )
                  .timeout(_locationTimeout)
                  .first;
        } on TimeoutException {
          throw const LocationServiceException(
            'Your approximate location could not be found. Please try again.',
            reason: LocationFailureReason.approximateUnavailable,
          );
        }
      } else {
        position = await Geolocator.getCurrentPosition(
          locationSettings: locationSettings,
        );
      }

      final result = DeviceLocationResult(
        latitude: position.latitude,
        longitude: position.longitude,
        accuracyMeters: position.accuracy,
        timestamp: position.timestamp,
        approximate: approximate,
      );

      if (!result.isValid ||
          result.timestamp.millisecondsSinceEpoch <
              requestedAt.millisecondsSinceEpoch) {
        throw LocationServiceException(
          'Your current location could not be found. Please try again.',
          reason: result.approximate
              ? LocationFailureReason.approximateUnavailable
              : LocationFailureReason.unavailable,
        );
      }

      return result;
    } on LocationServiceException {
      rethrow;
    } on LocationServiceDisabledException {
      throw const LocationServiceException(
        'Location services are disabled. '
        'Turn on device location and try again.',
        reason: LocationFailureReason.serviceDisabled,
      );
    } on PermissionDeniedException {
      throw const LocationServiceException(
        'Location permission was denied. '
        'Allow access to use your current location.',
        reason: LocationFailureReason.permissionDenied,
      );
    } on TimeoutException {
      throw const LocationServiceException(
        'The device took too long to find your location. '
        'Check your GPS signal and try again.',
        reason: LocationFailureReason.timeout,
      );
    } catch (_) {
      throw const LocationServiceException(
        'Your current location could not be retrieved.',
        reason: LocationFailureReason.unavailable,
      );
    }
  }

  /// Opens the app's settings, where a refused permission can be allowed.
  Future<bool> openAppSettings() {
    return Geolocator.openAppSettings();
  }

  /// Opens the phone's location settings.
  Future<bool> openLocationSettings() {
    return Geolocator.openLocationSettings();
  }
}
