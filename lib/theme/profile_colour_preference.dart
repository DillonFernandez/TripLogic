// Remembers the chosen avatar colour for each account.

import 'dart:math';

import 'package:shared_preferences/shared_preferences.dart';
import 'package:trip_logic/theme/app_colors.dart';

final _pending = <String, Future<ProfileSwatch?>>{};

/// Returns the avatar colour of an account. Requests made at the same time
/// share one lookup, so a new account cannot end up with two random colours.
Future<ProfileSwatch?> loadProfileSwatch(String uid) => _pending.putIfAbsent(
  uid,
  () => _load(uid).whenComplete(() {
    _pending.remove(uid);
  }),
);

/// Reads the saved colour or picks a random one for a new account. If
/// the phone's storage is unavailable, it returns null and the avatar
/// uses a neutral colour.
Future<ProfileSwatch?> _load(String uid) async {
  try {
    final prefs = await SharedPreferences.getInstance();
    final key = 'profile_colour_index:$uid';
    final saved = prefs.get(key);
    if (saved is int && saved >= 0 && saved < ProfileSwatch.values.length) {
      return ProfileSwatch.values[saved];
    }

    final index = Random().nextInt(ProfileSwatch.values.length);
    return await prefs.setInt(key, index) ? ProfileSwatch.values[index] : null;
  } catch (_) {
    return null;
  }
}
