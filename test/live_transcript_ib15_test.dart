import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:trip_logic/models/conversation_message.dart';
import 'package:trip_logic/services/conversation_store_service.dart';
import 'package:trip_logic/services/open_conversation_transcript.dart';

final now = DateTime.utc(2026, 12, 7);

ConversationTranscriptSnapshot snapshot(
  List<ConversationMessage> messages, {
  bool cached = false,
}) => ConversationTranscriptSnapshot(messages: messages, isFromCache: cached);

ConversationMessage message(String id, int sequence, {String text = 'Saved'}) =>
    ConversationMessage(
      id: id,
      turnId: 'turn',
      sequence: sequence,
      author: ConversationMessageAuthor.assistant,
      type: ConversationMessageType.text,
      origin: ConversationMessageOrigin.backend,
      text: text,
      createdAt: now,
      data: const {
        'itinerary': {'durationMinutes': 60},
      },
    );

void main() {
  test(
    'snapshots have stable order and reflect modifications and deletions',
    () {
      final result = message('result', 1);
      final warning = message('warning', 1);
      final loading = ConversationMessage.loading(
        id: 'loading',
        turnId: 'turn',
        sequence: 1,
        createdAt: now,
      );
      final messages = snapshot([
        warning,
        result,
        loading,
        result,
      ]).orderedMessages;
      expect(messages.map((item) => item.id), ['result', 'warning']);
      expect(messages.first.data['itinerary'], {'durationMinutes': 60});
      final updated = snapshot([
        message('result', 1, text: 'Modified'),
      ]).orderedMessages;
      expect(updated.single.id, 'result');
      expect(updated.single.text, 'Modified');
      expect(snapshot([]).orderedMessages, isEmpty);
    },
  );

  test(
    'only one chat listener and queued events cannot cross chat or user',
    () async {
      final open = OpenConversationTranscript();
      final first = StreamController<ConversationTranscriptSnapshot>();
      final second = StreamController<ConversationTranscriptSnapshot>();
      final newSession = StreamController<ConversationTranscriptSnapshot>();
      addTearDown(() async {
        open.stop();
        await Future.wait([first.close(), second.close(), newSession.close()]);
      });
      final seen = <String>[];
      void watch(
        String uid,
        String chat,
        StreamController<ConversationTranscriptSnapshot> source,
      ) {
        open.watch(
          uid: uid,
          chatId: chat,
          snapshots: () => source.stream,
          onSnapshot: (value) => seen.add(value.messages.single.id),
          onError: () => fail('Unexpected listener error'),
        );
      }

      watch('owner', 'first', first);
      watch('owner', 'first', first);
      first.add(snapshot([message('before-switch', 0)]));
      await Future<void>.delayed(Duration.zero);
      first.add(snapshot([message('stale-chat', 1)]));
      watch('owner', 'second', second);
      second.add(snapshot([message('after-switch', 1)]));
      await Future<void>.delayed(Duration.zero);
      second.add(snapshot([message('stale-owner', 2)]));
      watch('another-owner', 'second', newSession);
      newSession.add(snapshot([message('another-owner', 0)]));
      await Future<void>.delayed(Duration.zero);
      newSession.add(snapshot([message('after-logout', 1)]));
      open.stop();
      await Future<void>.delayed(Duration.zero);
      expect(seen, ['before-switch', 'after-switch', 'another-owner']);
    },
  );

  test(
    'errors release the subscription and allow reopening the same chat',
    () async {
      final open = OpenConversationTranscript();
      final first = StreamController<ConversationTranscriptSnapshot>();
      final second = StreamController<ConversationTranscriptSnapshot>();
      addTearDown(() async {
        open.stop();
        await Future.wait([first.close(), second.close()]);
      });
      var errors = 0;
      final received = <ConversationTranscriptSnapshot>[];
      void watch(StreamController<ConversationTranscriptSnapshot> source) {
        open.watch(
          uid: 'owner',
          chatId: 'same',
          snapshots: () => source.stream,
          onSnapshot: received.add,
          onError: () => errors++,
        );
      }

      watch(first);
      first.addError(StateError('Disconnected'));
      await Future<void>.delayed(Duration.zero);
      watch(second);
      second.add(snapshot([message('cached', 0)], cached: true));
      second.add(snapshot([message('current', 1)]));
      await Future<void>.delayed(Duration.zero);
      expect(errors, 1);
      expect(received.map((value) => value.isFromCache), [true, false]);
      expect(received.last.messages.single.id, 'current');
    },
  );
}
