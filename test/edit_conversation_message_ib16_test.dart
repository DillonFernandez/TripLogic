import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:trip_logic/models/conversation_message.dart';
import 'package:trip_logic/models/conversation_turn_request.dart';
import 'package:trip_logic/widgets/edit_conversation_message_dialog.dart';

void main() {
  final messages = [
    for (final (id, sequence, text) in [
      ('original', 0, 'Visit Colombo'),
      ('later', 2, 'Add another temple'),
    ])
      ConversationMessage.travellerText(
        id: id,
        sequence: sequence,
        turnId: 'turn-$id',
        text: text,
        createdAt: DateTime.utc(2026, 12, 7),
      ),
  ];
  final requests = <ConversationTurnRequest>[];

  testWidgets('only a long press on an editable bubble offers Edit message', (
    tester,
  ) async {
    var edits = 0;
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: Column(
            children: [
              TravellerMessageActions(
                onEdit: () => edits++,
                child: const Text('Traveller bubble'),
              ),
              const TravellerMessageActions(child: Text('Assistant bubble')),
            ],
          ),
        ),
      ),
    );
    await tester.tap(find.text('Traveller bubble'));
    await tester.longPress(find.text('Assistant bubble'));
    await tester.pumpAndSettle();
    expect(find.text('Edit message'), findsNothing);
    await tester.longPress(find.text('Traveller bubble'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Edit message'));
    await tester.pumpAndSettle();
    expect(edits, 1);
  });

  Future<void> open(WidgetTester tester, String label) async {
    requests.clear();
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: Builder(
            builder: (context) => Column(
              children: [
                for (final message in messages)
                  TextButton(
                    onPressed: () async {
                      final text = await showEditConversationMessageDialog(
                        context,
                        message,
                      );
                      if (text == null) return;
                      requests.add(
                        ConversationTurnRequest.editMessage(
                          requestId: 'edit-request',
                          chatId: 'saved-chat',
                          travellerMessageId: message.id,
                          turnId: 'fresh-turn',
                          travellerMessageSequence: message.sequence,
                          replacementText: text,
                          expectedContextRevision: 4,
                        ),
                      );
                    },
                    child: Text(message.text),
                  ),
              ],
            ),
          ),
        ),
      ),
    );
    await tester.tap(find.text(label));
    await tester.pumpAndSettle();
  }

  testWidgets('prefills the targeted text and cancel submits no request', (
    tester,
  ) async {
    await open(tester, 'Add another temple');
    final field = tester.widget<TextFormField>(find.byType(TextFormField));
    expect(field.controller!.text, 'Add another temple');
    await tester.enterText(find.byType(TextFormField), 'Unsaved replacement');
    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();
    expect(requests, isEmpty);
    expect(find.text('Add another temple'), findsOneWidget);
  });

  testWidgets('rejects unchanged, blank and oversize text before submit', (
    tester,
  ) async {
    await open(tester, 'Visit Colombo');
    Future<void> save() async {
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();
    }

    await save();
    expect(find.text('Change the message before saving.'), findsOneWidget);
    await tester.enterText(find.byType(TextFormField), '   ');
    await save();
    expect(find.text('Enter a message.'), findsOneWidget);
    await tester.enterText(find.byType(TextFormField), 'x' * 4001);
    await save();
    expect(find.text('Use 4,000 characters or fewer.'), findsOneWidget);
    expect(requests, isEmpty);
  });

  testWidgets(
    'submits trimmed replacement against the original stable message ID',
    (tester) async {
      await open(tester, 'Visit Colombo');
      await tester.enterText(
        find.byType(TextFormField),
        '  Visit Kandy instead  ',
      );
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();
      final request = requests.single;
      expect(request.isEdit, isTrue);
      expect(request.chatId, 'saved-chat');
      expect(request.travellerMessageId, 'original');
      expect(request.travellerMessageSequence, 0);
      expect(request.expectedContextRevision, 4);
      expect(request.text, 'Visit Kandy instead');
    },
  );
}
