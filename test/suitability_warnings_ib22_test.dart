import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:trip_logic/models/recommendation_group.dart';
import 'package:trip_logic/widgets/recommendation_group_view.dart';

void main() {
  testWidgets('restored card shows conflicting and unknown evidence separately', (
    tester,
  ) async {
    final group = RecommendationGroup.fromJson({
      'requestGroupId': 'museum',
      'recommendationType': 'attraction',
      'paged': true,
      'result': {
        'recommendationType': 'attraction',
        'count': 1,
        'topRecommendations': [
          {
            'id': 'museum-1',
            'name': 'Maritime Museum',
            'licensedPhoto': {'url': 'https://example.invalid/legacy.jpg'},
            'route': {
              'plannedVisitSeconds': 2700,
              'visitDurationSource': 'estimate',
            },
            'weather': {
              'weatherCodes': [2],
              'temperatureAverageC': 26.5,
              'precipitationProbabilityMax': 0,
            },
            'venueAccessibility': {'status': 'unknown'},
            'explanation': 'Raw provider internals should never appear here.',
            'suitabilityWarnings': [
              {
                'status': 'conflict',
                'message': 'The visit does not fit the available time.',
                'evidence': 'Directed route estimate and trip timing',
              },
              {
                'status': 'unknown',
                'message': 'Toilet accessibility is unverified.',
                'evidence': 'Venue-specific evidence unavailable',
              },
            ],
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
    expect(find.text('Suitability warnings'), findsOneWidget);
    expect(find.textContaining('does not fit the available time'), findsOneWidget);
    expect(
      find.textContaining('Venue-specific evidence unavailable'),
      findsOneWidget,
    );
    expect(find.textContaining('Raw provider internals'), findsNothing);
    expect(find.text('Venue accessibility is unverified.'), findsOneWidget);
    expect(find.text('Estimated visit duration: 45 min'), findsOneWidget);
    expect(
      find.text(
        'Visit forecast: Partly cloudy · Average 26.5 °C · Up to 0% precipitation chance',
      ),
      findsOneWidget,
    );
    expect(find.byType(Image), findsNothing);
    expect(find.text('No image available'), findsNothing);
  });
}
