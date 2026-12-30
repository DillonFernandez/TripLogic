// Draws the coloured background behind the profile avatar.

import 'package:flutter/material.dart';
import 'package:trip_logic/theme/app_colors.dart';

/// One or two letters for the avatar, taken from the name or else from the
/// email address.
String profileInitials(String? name, String? email) {
  final parts = (name ?? '')
      .trim()
      .split(RegExp(r'\s+'))
      .where((part) => part.isNotEmpty);
  if (parts.length >= 2) {
    return '${parts.first[0]}${parts.last[0]}'.toUpperCase();
  }
  if (parts.isNotEmpty) return parts.first[0].toUpperCase();

  final address = email?.trim() ?? '';
  return address.isEmpty ? 'U' : address[0].toUpperCase();
}

class ProfileAvatarBackground extends StatelessWidget {
  const ProfileAvatarBackground({
    super.key,
    required this.uid,
    required this.child,
  });

  final String? uid;
  final Widget child;

  /// Colours the background for the account, or neutrally when nobody is
  /// signed in.
  @override
  Widget build(BuildContext context) {
    final uid = this.uid;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: uid == null
            ? Theme.of(context).colorScheme.surfaceContainerHighest
            : ProfileSwatch.of(uid).color,
        shape: BoxShape.circle,
      ),
      child: child,
    );
  }
}
