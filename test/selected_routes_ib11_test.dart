import 'package:flutter_test/flutter_test.dart';
import 'package:trip_logic/models/conversation_message.dart';
import 'package:trip_logic/pages/main/home.dart';

void main() {
  test('a saved route warning restores inline with its timing evidence', () {
    const text =
        'The selected route needs at least 170 min. '
        'The available time is 125 min.';
    final restored = ConversationMessage.fromFirestore(
      id: 'route-warning',
      data: {
        'turnId': 'route-turn',
        'sequence': 9,
        'author': 'assistant',
        'type': 'warning',
        'origin': 'backend',
        'text': text,
        'createdAt': '2026-11-30T08:00:00Z',
        'data': {
          'routeOverrun': {'requiredSeconds': 10200, 'availableSeconds': 7500},
        },
      },
    );
    expect(restored.type, ConversationMessageType.warning);
    expect(restored.sequence, 9);
    expect(restored.text, text);
    expect(restored.data['routeOverrun']['availableSeconds'], 7500);
    expect(shouldRenderConversationMessageText(restored), isTrue);
  });
}
