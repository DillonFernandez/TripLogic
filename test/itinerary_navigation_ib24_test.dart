import 'package:flutter_test/flutter_test.dart';
import 'package:trip_logic/models/conversation_message.dart';
import 'package:trip_logic/services/itinerary_navigation.dart';

void main() {
  final plan = {
    'revision': 4,
    'travelMode': 'driving',
    'days': [
      {
        'date': '2026-12-17',
        'points': List.generate(
          7,
          (i) => {'latitude': 6.9, 'longitude': 80 + i / 100},
        ),
      },
    ],
  };
  test('ordered waypoints are encoded and every leg remains available', () {
    final legs = ItineraryNavigation.legs(plan);
    expect(legs, hasLength(2));
    expect(legs[0].url.toString(), contains('%7C'));
    expect(legs[0].url.queryParameters['waypoints']!.split('|'), hasLength(3));
    expect(
      legs[0].url.queryParameters['destination'],
      legs[1].url.queryParameters['origin'],
    );
    expect(legs[1].url.queryParameters['destination'], '6.9,80.06');
    expect(
      ItineraryNavigation.legs({...plan, 'travelMode': 'wheelchair'}),
      isEmpty,
    );
  });
  test(
    'confirmed walking, cycling and driving modes preselect Maps directions',
    () {
      for (final (mode, mapsMode) in [
        ('walking', 'walking'),
        ('cycling', 'bicycling'),
        ('driving', 'driving'),
      ]) {
        final legs = ItineraryNavigation.legs({...plan, 'travelMode': mode});
        expect(legs, hasLength(2));
        expect(
          legs.every(
            (leg) => leg.url.queryParameters['travelmode'] == mapsMode,
          ),
          isTrue,
        );
      }
      expect(
        ItineraryNavigation.modeLabel({...plan, 'travelMode': 'wheelchair'}),
        isNull,
      );
    },
  );
  test(
    'only current finalized backend itinerary messages can offer a launch',
    () {
      final message = ConversationMessage.assistant(
        id: 'route',
        turnId: 'turn',
        sequence: 3,
        type: ConversationMessageType.itinerary,
        text: 'Final itinerary',
        data: {'navigationPlan': plan},
      );
      expect(ItineraryNavigation.currentPlan(message, 4), plan);
      expect(ItineraryNavigation.currentPlan(message, 5), isNull);
      final warning = ConversationMessage.assistant(
        id: 'warning',
        turnId: 'turn',
        sequence: 3,
        type: ConversationMessageType.warning,
        text: 'Time overrun',
        data: {'navigationPlan': plan},
      );
      expect(ItineraryNavigation.currentPlan(warning, 4), isNull);
    },
  );
}
