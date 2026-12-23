import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:trip_logic/models/recommendation_group.dart';
import 'package:trip_logic/models/travel_context.dart';
import 'package:trip_logic/widgets/recommendation_group_view.dart';

void main() {
  testWidgets('restored group selections mark only the matching stable ID', (
    tester,
  ) async {
    final group = RecommendationGroup.fromJson({
      'requestGroupId': 'hotel-a',
      'recommendationType': 'hotel',
      'paged': true,
      'result': {
        'topRecommendations': [
          {'id': 'hotel-2', 'name': 'Twin Hotel', 'rank': 4},
          {'id': 'hotel-3', 'name': 'Twin Hotel', 'rank': 5},
        ],
      },
    });
    final context = TravelContext.fromJson({
      'revision': 10,
      'selectedPlaceIds': ['hotel-2'],
      'requestGroups': [
        {
          'id': 'hotel-a',
          'kind': 'hotel',
          'query': 'hotels',
          'selectedPlaceIds': ['hotel-2'],
        },
      ],
    });
    final restored = TravelContext.fromJson(context.toJson());
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: RecommendationGroupView(
            group: group,
            selectedPlaceIds: restored.requestGroups.single.selectedPlaceIds
                .toSet(),
          ),
        ),
      ),
    );
    expect(find.text('Twin Hotel'), findsNWidgets(2));
    expect(find.text('Selected'), findsOneWidget);
    expect(restored.selectedPlaceIds, ['hotel-2']);
    expect(restored.revision, 10);
  });

  testWidgets('distance names the place that was searched', (tester) async {
    for (final (place, label) in [
      ('Weligama, Galbokka East, Matara District', '1.9 km from Weligama'),
      ('Kandy (7.29060, 80.63370)', '1.9 km from Kandy'),
      ('Current location', '1.9 km from your location'),
      (null, '1.9 km from the search area'),
    ]) {
      final group = RecommendationGroup.fromJson({
        'requestGroupId': 'beach',
        'recommendationType': 'attraction',
        'result': {
          if (place != null) 'location': {'displayName': place},
          'topRecommendations': [
            {'id': 'reef', 'name': 'Reef', 'distanceMeters': 1912},
          ],
        },
      });
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(body: RecommendationGroupView(group: group)),
        ),
      );
      expect(find.text(label), findsOneWidget);
    }
  });
}
