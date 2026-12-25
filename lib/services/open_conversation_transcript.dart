// Keeps a single live connection to the open chat.

import 'dart:async';

import 'package:trip_logic/services/conversation_store_service.dart';

class OpenConversationTranscript {
  StreamSubscription<ConversationTranscriptSnapshot>? _subscription;
  (String, String)? _scope;
  int _generation = 0;

  /// Follows a chat unless it is already being followed. The generation number
  /// drops late updates from the chat that was open before.
  void watch({
    required String uid,
    required String chatId,
    required Stream<ConversationTranscriptSnapshot> Function() snapshots,
    required void Function(ConversationTranscriptSnapshot) onSnapshot,
    required void Function() onError,
  }) {
    final scope = (uid, chatId);
    if (_scope == scope) return;
    stop();
    _scope = scope;
    final generation = _generation;
    _subscription = snapshots().listen(
      (snapshot) {
        if (_generation == generation) onSnapshot(snapshot);
      },
      onError: (Object error, StackTrace stack) {
        if (_generation != generation) return;
        stop();
        onError();
      },
      onDone: () {
        if (_generation != generation) return;
        stop();
        onError();
      },
    );
  }

  /// Ends the live connection and ignores anything that still arrives from it.
  void stop() {
    _generation++;
    _scope = null;
    unawaited(_subscription?.cancel());
    _subscription = null;
  }
}
