import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:trip_logic/models/recommendation_group.dart';
import 'package:trip_logic/models/travel_context.dart';
import 'package:trip_logic/widgets/recommendation_group_view.dart';

void main() {
  testWidgets('restored cards keep useful descriptions under 50 words', (
    tester,
  ) async {
    final group = RecommendationGroup.fromJson({
      'requestGroupId': 'museum',
      'recommendationType': 'attraction',
      'required': true,
      'result': {
        'recommendationType': 'attraction',
        'count': 1,
        'topRecommendations': [
          {
            'id': 'one',
            'name': 'Maritime Museum',
            'venueAccessibility': {'status': 'unknown'},
            'route': {
              'available': true,
              'travelMode': 'wheelchair',
              'outboundDurationSeconds': 1080,
              'outboundDistanceMeters': 1120,
            },
            'constraintEvidence': [
              {
                'kind': 'travelTimeLimit',
                'strength': 'required',
                'status': 'met',
                'evidence': 'OpenRouteService API estimates 18 minutes.',
              },
              {
                'kind': 'travelDistanceLimit',
                'strength': 'preferred',
                'status': 'conflict',
              },
            ],
            'explanation': List.filled(
              10,
              'OpenRouteService, Overture Maps and Open-Meteo supplied data.',
            ).join(' '),
          },
        ],
      },
    });
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: RecommendationGroupView(group: group),
          ),
        ),
      ),
    );
    final description = tester
        .widget<Text>(find.textContaining('Venue accessibility is unverified'))
        .data!;
    expect(description.split(RegExp(r'\s+')).length, lessThan(50));
    expect(description, contains('Meets your required constraints'));
    expect(description, contains('Falls outside a preferred constraint'));
    expect(description, contains('18 min, 1.12 km'));
    expect(
      find.textContaining(RegExp(r'OpenRouteService|Overture Maps|Open-Meteo')),
      findsNothing,
    );
  });

  test('restores exact custom constraints and trusted venue facts', () {
    final constraints = [
      {
        'kind': 'travelTimeLimit',
        'scope': 'attraction',
        'strength': 'required',
        'value': 1500.0,
        'wording': 'Attractions must be within 25 minutes one way',
      },
      {
        'kind': 'venueAccess',
        'scope': 'hotel',
        'strength': 'preferred',
        'value': 'accessibleEntrance',
        'wording': 'I prefer a hotel with an accessible entrance',
      },
    ];
    final context = TravelContext.fromJson({
      'revision': 9,
      'customConstraints': constraints,
      'startingLocation': {
        'displayName': 'A verified venue',
        'source': 'fixedPlace',
        'verified': true,
        'latitude': 6.9177,
        'longitude': 79.8558,
        'providerPlaceId': 'venue-id',
        'providerVenueName': 'A verified venue',
        'providerVenueCategories': ['hotel'],
      },
    });
    final saved = context.copyWith(revision: 10).toJson();
    final reopened = TravelContext.fromJson(saved);
    expect(reopened.revision, 10);
    expect(reopened.customConstraints, constraints);
    expect(
      reopened.startingLocation!.copyWith().providerVenueName,
      'A verified venue',
    );
    expect(reopened.startingLocation!.providerVenueCategories, ['hotel']);
    expect(TravelContext().toJson().containsKey('customConstraints'), isFalse);
  });
}
