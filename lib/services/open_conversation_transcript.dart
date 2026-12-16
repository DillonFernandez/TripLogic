import 'dart:async';

import 'package:trip_logic/services/conversation_store_service.dart';

/// Owns the single transcript subscription for the selected account and chat.
class OpenConversationTranscript {
  StreamSubscription<ConversationTranscriptSnapshot>? _subscription;
  (String, String)? _scope;
  int _generation = 0;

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

  void stop() {
    _generation++;
    _scope = null;
    unawaited(_subscription?.cancel());
    _subscription = null;
  }
}
