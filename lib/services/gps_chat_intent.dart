// Remembers a chat request that is waiting for the phone's location.

import 'dart:convert';

import 'package:shared_preferences/shared_preferences.dart';
import 'package:trip_logic/services/device_location_service.dart';

final _request = RegExp(
  r'\b(?:use|take|get|retrieve|access|start (?:at|from)|end at|finish at|depart from) '
  r'(?:(?:(?:my|our|the|device) )?(?:current|live|gps|device)(?: (?:gps|device))? location|(?:my |our |the )?gps(?! (?:navigation|signal|technology|tracker)))\b',
);
final _negative = RegExp(
  r"\b(?:not|never|don't|dont|without|avoid|disable|turn off|instead of)\b",
);
final _information = RegExp(
  r'^(?:what|why|where|how|is|was|did|does|do|should|(?:can|could|would) you (?:tell|explain|show))\b',
);

bool requestsCurrentGps(String text) {
  final normalized = text
      .toLowerCase()
      .replaceAll('’', "'")
      .trim()
      .replaceAll(RegExp(r'\s+'), ' ');
  return !_negative.hasMatch(normalized) &&
      !_information.hasMatch(normalized) &&
      _request.hasMatch(normalized);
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
      if (!requestsCurrentGps(text)) return null;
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
