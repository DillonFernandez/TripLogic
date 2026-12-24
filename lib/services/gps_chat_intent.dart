// Remembers a chat request that is waiting for the phone's location.

import 'dart:convert';

import 'package:shared_preferences/shared_preferences.dart';
import 'package:trip_logic/services/device_location_service.dart';

const _gps =
    r'(?:(?:(?:my|our|the|device) )?(?:current|live|gps|device)(?: (?:gps|device))? location|(?:my |our |the )?gps(?! (?:navigation|signal|technology|tracker)))';
final _request = RegExp(
  r'\b(?:use|take|get|retrieve|access|start (?:at|from)|end at|finish at|depart from) '
  '$_gps\\b',
);

// Keep the search wording in step with backend/app/conversation_gps.py.
final _nearMe = RegExp(
  r'\b(?:near(?:by|est)?|close(?:st)?|next|around|surrounding)(?: to)? '
  r"(?:me|us|here|where (?:i am|i'm|we are|we're)|(?:my|our) (?:exact |own )?location|"
  '$_gps)\\b',
);
final _bareNearby = RegExp(
  r'\b(?:nearby|close by|around here)(?: (?:please|today|tomorrow|tonight|now|right now))*[.!?]*$',
);
final _namedArea = RegExp(
  r'\b(?:in|at|from|to|around|near|of|visiting)\s+(?!the\b|an?\b|my\b|our\b|here\b|me\b|us\b)\w',
);
final _notASearch = RegExp(
  r'\b(?:weather|forecast|rain\w*|temperature|add|another|one more)\b',
);
final _negative = RegExp(
  r"\b(?:not|never|don't|dont|without|avoid|disable|turn off|instead of)\b",
);
final _information = RegExp(
  r'^(?:what|why|where|how|is|was|did|does|do|should|(?:can|could|would) you (?:tell|explain|show))\b',
);

/// Whether the message needs the phone's location. A plain "nearby" only does
/// when the chat has no area to search yet.
bool requestsCurrentGps(String text, {required bool hasArea}) {
  final normalized = text
      .toLowerCase()
      .replaceAll('’', "'")
      .trim()
      .replaceAll(RegExp(r'\s+'), ' ');
  if (_negative.hasMatch(normalized)) return false;
  if (_request.hasMatch(normalized)) return !_information.hasMatch(normalized);
  return !_notASearch.hasMatch(normalized) &&
      (_nearMe.hasMatch(normalized) ||
          (!hasArea &&
              _bareNearby.hasMatch(normalized) &&
              !_namedArea.hasMatch(normalized)));
}

class PendingGpsRequest {
  const PendingGpsRequest(this.chatId, this.text, {this.failure});

  final String chatId;
  final String text;
  final LocationFailureReason? failure;

  PendingGpsRequest withFailure(LocationFailureReason value) =>
      PendingGpsRequest(chatId, text, failure: value);
}

/// Coordinates are never stored in the local recovery draft.
class GpsChatIntentStore {
  GpsChatIntentStore({SharedPreferencesAsync? preferences})
    : _preferences = preferences ?? SharedPreferencesAsync();

  final SharedPreferencesAsync _preferences;

  String _key(String uid, String chatId) => 'pending-gps/$uid/$chatId';

  Future<PendingGpsRequest?> read(String uid, String chatId) async {
    final json = await _preferences.getString(_key(uid, chatId));
    if (json == null) return null;
    try {
      final data = jsonDecode(json) as Map<String, dynamic>;
      final text = data['text'] as String;
      if (!requestsCurrentGps(text, hasArea: false)) return null;
      return PendingGpsRequest(
        chatId,
        text,
        failure: LocationFailureReason.values.asNameMap()[data['failure']],
      );
    } on FormatException {
      return null;
    } on TypeError {
      return null;
    }
  }

  Future<void> save(String uid, PendingGpsRequest request) =>
      _preferences.setString(
        _key(uid, request.chatId),
        jsonEncode({'text': request.text, 'failure': request.failure?.name}),
      );

  Future<void> clear(String uid, String chatId) =>
      _preferences.remove(_key(uid, chatId));
}
