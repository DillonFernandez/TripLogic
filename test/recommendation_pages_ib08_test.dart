import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:trip_logic/models/conversation_message.dart';
import 'package:trip_logic/models/recommendation_group.dart';
import 'package:trip_logic/pages/main/home.dart';
import 'package:trip_logic/widgets/recommendation_group_view.dart';

Map<String, dynamic> group(String name, {bool? paged, bool next = false}) {
  Map<String, dynamic> place(int rank) => {
    'id': '$name-$rank',
    'name': '$name $rank',
    'rank': rank,
  };
  return {
    'requestGroupId': name,
    'recommendationType': name == 'Seafood' ? 'restaurant' : 'attraction',
    'travellerQuery': name,
    'paged': ?paged,
    'result': {
      'count': next ? 2 : 5,
      'topRecommendations': next
          ? [place(4), place(5)]
          : [place(1), place(2), place(3)],
      'moreRecommendations': next ? [] : [place(4), place(5)],
    },
  };
}

ConversationMessage stored(
  String id,
  List<Map<String, dynamic>> groups, {
  bool notice = false,
}) => ConversationMessage.fromFirestore(
  id: id,
  data: {
    'turnId': 'turn-$id',
    'sequence': id == 'initial' ? 1 : 3,
    'text': 'These are the last saved recommendations for this group.',
    'author': 'assistant',
    'type': 'text',
    'origin': 'backend',
    'deliveryStatus': 'delivered',
    'createdAt': DateTime.utc(2026, 11, 29),
    'data': {
      'recommendationGroups': groups,
      'showRecommendationNotice': notice,
    },
  },
);

void main() {
  testWidgets('place credits are accessible without a repeated footer', (
    tester,
  ) async {
    for (final source in ['ov:', 'osm:']) {
      final message = stored('initial', [group('${source}Place', paged: true)]);
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: RecommendationGroupView(
                group: message.recommendationGroups.single,
              ),
            ),
          ),
        ),
      );
      expect(find.textContaining('OpenStreetMap'), findsNothing);
      await tester.tap(find.byTooltip('Place data and licences'));
      await tester.pumpAndSettle();
      final credit = tester.widget<SelectableText>(find.byType(SelectableText));
      expect(credit.data, contains('Overture Maps Foundation'));
      expect(credit.data, contains('© OpenStreetMap contributors'));
      expect(credit.data, contains('https://www.openstreetmap.org/copyright'));
      await tester.tap(find.text('Close'));
      await tester.pumpAndSettle();
      expect(find.byType(AlertDialog), findsNothing);
    }
  });

  testWidgets('three visible cards per group; saved earlier cards remain', (
    tester,
  ) async {
    final initial = stored('initial', [
      group('Temples', paged: true),
      group('Seafood', paged: true),
      group('Nature', paged: true),
    ]);
    final next = stored('page', [
      group('Nature', paged: true, next: true),
    ], notice: true);
    Future<void> render(List<ConversationMessage> messages) =>
        tester.pumpWidget(
          MaterialApp(
            home: Scaffold(
              body: SingleChildScrollView(
                child: Column(
                  children: [
                    for (final message in messages)
                      for (final group in message.recommendationGroups)
                        RecommendationGroupView(group: group),
                  ],
                ),
              ),
            ),
          ),
        );
    await render([initial]);
    for (final name in ['Temples', 'Seafood', 'Nature']) {
      for (var rank = 1; rank <= 3; rank++) {
        expect(find.text('$name $rank'), findsOneWidget);
      }
      expect(find.text('$name 4'), findsNothing);
    }
    expect(shouldRenderConversationMessageText(initial), isFalse);

    await render([initial, next]);
    expect(find.text('Nature 1'), findsOneWidget);
    expect(find.text('Nature 4'), findsOneWidget);
    expect(find.text('Nature 5'), findsOneWidget);
    expect(find.text('Temples 4'), findsNothing);
    expect(find.text('Seafood 4'), findsNothing);
    expect(shouldRenderConversationMessageText(next), isTrue);
  });

  test('legacy messages keep previously visible cards', () {
    final legacy = RecommendationGroup.fromJson(group('Temples'));
    expect(legacy.visibleRecommendations.map((place) => place.rank), [
      1,
      2,
      3,
      4,
      5,
    ]);
  });
}
