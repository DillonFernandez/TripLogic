import 'dart:async';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:trip_logic/models/conversation_turn_request.dart';
import 'package:trip_logic/models/travel_context.dart';
import 'package:trip_logic/services/device_location_service.dart';
import 'package:trip_logic/services/gps_chat_intent.dart';

void main() {
  final binding = TestWidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('flutter.baseflow.com/geolocator');
  const updates = MethodChannel('flutter.baseflow.com/geolocator_updates');
  const androidLocation = MethodChannel('trip_logic/device_location');
  const service = DeviceLocationService();
  late List<String> calls;
  int checked = 0;
  int requested = 2;
  int accuracy = 1;
  bool enabled = true;
  bool stale = false;
  bool error = false;
  bool timesOut = false;

  setUp(() {
    calls = [];
    checked = 0;
    requested = 2;
    accuracy = 1;
    enabled = true;
    stale = false;
    error = false;
    timesOut = false;
    binding.defaultBinaryMessenger.setMockMethodCallHandler(androidLocation, (
      call,
    ) async {
      expect(call.method, 'isLocationEnabled');
      calls.add('isLocationServiceEnabled');
      return enabled;
    });
    binding.defaultBinaryMessenger.setMockMethodCallHandler(channel, (
      call,
    ) async {
      calls.add(call.method);
      return switch (call.method) {
        'isLocationServiceEnabled' => enabled,
        'checkPermission' => checked,
        'requestPermission' => requested,
        'getLocationAccuracy' => accuracy,
        'openAppSettings' || 'openLocationSettings' => true,
        'getCurrentPosition' =>
          timesOut
              ? await Completer<Map<String, dynamic>>().future
              : error
              ? throw PlatformException(code: 'ERROR')
              : {
                  'latitude': 7.29061234,
                  'longitude': 80.63371234,
                  'accuracy': 6.0,
                  'timestamp':
                      DateTime.now().millisecondsSinceEpoch -
                      (stale ? 120000 : 0),
                },
        _ => throw StateError(call.method),
      };
    });
  });
  tearDown(() {
    binding.defaultBinaryMessenger.setMockMethodCallHandler(channel, null);
    binding.defaultBinaryMessenger.setMockMethodCallHandler(
      androidLocation,
      null,
    );
  });

  test('only explicit GPS requests opt in', () {
    for (final text in [
      'Use my GPS',
      'Can you use my current location?',
      'Finish at my current GPS location',
    ]) {
      expect(requestsCurrentGps(text), isTrue, reason: text);
    }
    for (final text in [
      'Plan around Kandy',
      'How do I use GPS?',
      "Don't use my GPS",
      'Use GPS navigation',
    ]) {
      expect(requestsCurrentGps(text), isFalse, reason: text);
    }
    expect(calls, isEmpty);
  });

  test(
    'explicit retry rechecks services and permission and rejects stale fixes',
    () async {
      const original = 'Finish at my current GPS location';
      final pending = PendingGpsRequest('saved-chat', original);
      enabled = false;
      await expectLater(
        service.getCurrentLocation(),
        throwsA(
          isA<LocationServiceException>().having(
            (e) => e.reason,
            'reason',
            LocationFailureReason.serviceDisabled,
          ),
        ),
      );
      expect(calls, ['isLocationServiceEnabled']);
      enabled = true;
      requested = 0;
      for (var attempt = 0; attempt < 2; attempt++) {
        await expectLater(
          service.getCurrentLocation(),
          throwsA(
            isA<LocationServiceException>().having(
              (e) => e.reason,
              'reason',
              LocationFailureReason.permissionDenied,
            ),
          ),
        );
      }
      expect(calls, isNot(contains('getCurrentPosition')));
      checked = 2;
      stale = true;
      await expectLater(
        service.getCurrentLocation(),
        throwsA(isA<LocationServiceException>()),
      );
      stale = false;
      expect((await service.getCurrentLocation()).isValid, isTrue);
      expect(
        calls.where((call) => call == 'isLocationServiceEnabled'),
        hasLength(5),
      );
      expect(pending.text, original);
      expect(pending.chatId, 'saved-chat');
    },
  );

  testWidgets('an acquisition timeout can be retried with a fresh fix', (
    tester,
  ) async {
    checked = 2;
    timesOut = true;
    final outcome = expectLater(
      service.getCurrentLocation(),
      throwsA(
        isA<LocationServiceException>().having(
          (e) => e.reason,
          'reason',
          LocationFailureReason.timeout,
        ),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(seconds: 21));
    await outcome;
    timesOut = false;
    expect((await service.getCurrentLocation()).isValid, isTrue);
  });

  test(
    'permission and precise device fix transfer unchanged into the payload',
    () async {
      final fix = await service.getCurrentLocation();
      expect(calls, [
        'isLocationServiceEnabled',
        'checkPermission',
        'requestPermission',
        'getLocationAccuracy',
        'getCurrentPosition',
      ]);
      final payload = ConversationDeviceLocation(
        latitude: fix.latitude,
        longitude: fix.longitude,
        capturedAt: fix.timestamp,
        accuracyMetres: fix.accuracyMeters,
        approximate: fix.approximate,
      ).toJson();
      expect(payload['latitude'], 7.29061234);
      expect(payload['longitude'], 80.63371234);
      expect(payload['accuracyMetres'], 6.0);
      expect(payload['capturedAt'], fix.timestamp.toUtc().toIso8601String());
      expect(payload['approximate'], isFalse);
    },
  );

  test(
    'approximate permission is represented explicitly and survives restored context',
    () async {
      checked = 2;
      accuracy = 0;
      final cancelled = Completer<void>();
      final messenger = binding.defaultBinaryMessenger;
      messenger.setMockMethodCallHandler(updates, (call) async {
        if (call.method == 'cancel') {
          cancelled.complete();
          return null;
        }
        expect(call.method, 'listen');
        expect(call.arguments['maxUpdateAge'], 0);
        Future<void>(() async {
          for (final (latitude, age) in [(7.0, 120000), (7.29061234, 0)]) {
            await binding.defaultBinaryMessenger.handlePlatformMessage(
              updates.name,
              const StandardMethodCodec().encodeSuccessEnvelope({
                'latitude': latitude,
                'longitude': 80.63371234,
                'accuracy': 1000.0,
                'timestamp': DateTime.now().millisecondsSinceEpoch - age,
              }),
              null,
            );
          }
        });
        return null;
      });
      addTearDown(() => messenger.setMockMethodCallHandler(updates, null));
      final fix = await service.getCurrentLocation();
      expect(fix.approximate, isTrue);
      expect(fix.latitude, 7.29061234);
      expect(fix.accuracyMeters, 1000);
      await cancelled.future.timeout(const Duration(seconds: 2));
      final restored = TravelLocation.fromJson({
        'displayName': 'Approximate current location',
        'source': 'current',
        'latitude': fix.latitude,
        'longitude': fix.longitude,
        'gpsApproximate': true,
        'gpsAccuracyMetres': fix.accuracyMeters,
        'gpsCapturedAt': fix.timestamp.toIso8601String(),
      });
      expect(restored.copyWith().toJson()['gpsApproximate'], isTrue);
      expect(restored.gpsCapturedAt, fix.timestamp);
      expect(calls, isNot(contains('requestPermission')));
      expect(calls, isNot(contains('getCurrentPosition')));
    },
  );

  test(
    'denial performs no acquisition and rechecking never opens a permission prompt',
    () async {
      requested = 0;
      await expectLater(
        service.getCurrentLocation(),
        throwsA(
          isA<LocationServiceException>().having(
            (e) => e.reason,
            'reason',
            LocationFailureReason.permissionDenied,
          ),
        ),
      );
      expect(calls, isNot(contains('getCurrentPosition')));
      calls.clear();
      await expectLater(
        service.getCurrentLocation(requestPermission: false),
        throwsA(isA<LocationServiceException>()),
      );
      expect(calls, ['isLocationServiceEnabled', 'checkPermission']);
    },
  );

  test(
    'permanently denied and disabled services expose distinct Android settings',
    () async {
      requested = 1;
      await expectLater(
        service.getCurrentLocation(),
        throwsA(
          isA<LocationServiceException>().having(
            (e) => e.canOpenAppSettings,
            'app settings',
            true,
          ),
        ),
      );
      expect(await service.openAppSettings(), isTrue);
      enabled = false;
      await expectLater(
        service.getCurrentLocation(),
        throwsA(
          isA<LocationServiceException>().having(
            (e) => e.canOpenLocationSettings,
            'location settings',
            true,
          ),
        ),
      );
      expect(await service.openLocationSettings(), isTrue);
      expect(calls, isNot(contains('getCurrentPosition')));
      enabled = true;
      checked = 2;
      expect(
        (await service.getCurrentLocation(requestPermission: false)).isValid,
        isTrue,
      );
    },
  );

  test('acquisition errors and cached positions are rejected', () async {
    checked = 2;
    stale = true;
    await expectLater(
      service.getCurrentLocation(),
      throwsA(
        isA<LocationServiceException>().having(
          (e) => e.reason,
          'reason',
          LocationFailureReason.unavailable,
        ),
      ),
    );
    error = true;
    await expectLater(
      service.getCurrentLocation(),
      throwsA(isA<LocationServiceException>()),
    );
  });
}
