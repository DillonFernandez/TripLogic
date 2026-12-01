import 'package:flutter_test/flutter_test.dart';
import 'package:trip_logic/models/conversation_message.dart';
import 'package:trip_logic/pages/main/home.dart';

void main() {
  final groups = <String, dynamic>{
    'recommendationGroups': [
      {
        'requestGroupId': 'attractions',
        'recommendationType': 'attraction',
        'result': {
          'count': 1,
          'topRecommendations': [
            {'id': 'place-1', 'name': 'Test attraction'},
          ],
        },
      },
    ],
  };

  ConversationMessage message(
    ConversationMessageType type, {
    bool withGroups = true,
  }) => ConversationMessage.assistant(
    id: 'assistant-1',
    turnId: 'turn-1',
    sequence: 1,
    type: type,
    text: '09:00 Visit Test attraction\n10:00 Return to base',
    data: withGroups ? groups : const {},
  );

  test('itinerary text remains visible alongside recommendation groups', () {
    final itinerary = message(ConversationMessageType.itinerary);
    expect(itinerary.hasRecommendationGroups, isTrue);
    expect(shouldRenderConversationMessageText(itinerary), isTrue);
    expect(itinerary.recommendationGroups.single.result.count, 1);
  });

  test('recommendation-only filler and confirmation text stay suppressed', () {
    for (final type in [
      ConversationMessageType.text,
      ConversationMessageType.confirmation,
      ConversationMessageType.recommendationGroup,
    ]) {
      expect(shouldRenderConversationMessageText(message(type)), isFalse);
    }
  });

  test('ordinary messages and standalone itineraries remain visible', () {
    for (final type in ConversationMessageType.values) {
      expect(
        shouldRenderConversationMessageText(message(type, withGroups: false)),
        isTrue,
      );
    }
  });

  test('Firestore-restored itinerary preserves text, type and cards', () {
    final original = message(ConversationMessageType.itinerary);
    final restored = ConversationMessage.fromFirestore(
      id: original.id,
      data: {
        'turnId': original.turnId,
        'sequence': original.sequence,
        'author': 'assistant',
        'type': 'itinerary',
        'origin': 'backend',
        'text': original.text,
        'createdAt': original.createdAt.toUtc().toIso8601String(),
        'data': original.data,
      },
    );
    expect(restored.text, original.text);
    expect(restored.type, ConversationMessageType.itinerary);
    expect(restored.hasRecommendationGroups, isTrue);
    expect(shouldRenderConversationMessageText(restored), isTrue);
  });
}
