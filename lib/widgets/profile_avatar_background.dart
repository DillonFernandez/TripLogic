// Draws the coloured background behind the profile avatar.

import 'package:flutter/material.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/profile_colour_preference.dart';

class ProfileAvatarBackground extends StatefulWidget {
  const ProfileAvatarBackground({
    super.key,
    required this.uid,
    required this.child,
  });

  final String? uid;
  final Widget child;

  /// Creates the state that holds the loaded colour.
  @override
  State<ProfileAvatarBackground> createState() =>
      _ProfileAvatarBackgroundState();
}

class _ProfileAvatarBackgroundState extends State<ProfileAvatarBackground> {
  late Future<ProfileSwatch?>? _swatch = _load();

  /// Loads the colour of the account, if someone is signed in.
  Future<ProfileSwatch?>? _load() {
    final uid = widget.uid;
    return uid == null ? null : loadProfileSwatch(uid);
  }

  /// Loads the colour again when another account signs in.
  @override
  void didUpdateWidget(ProfileAvatarBackground oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.uid != oldWidget.uid) _swatch = _load();
  }

  /// Colours the background, using a neutral one until the saved
  /// colour is known.
  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return FutureBuilder<ProfileSwatch?>(
      key: ValueKey(widget.uid),
      future: _swatch,
      builder: (context, snapshot) => DecoratedBox(
        decoration: BoxDecoration(
          color:
              snapshot.data?.background(colors.brightness) ??
              colors.surfaceContainerHighest,
          shape: BoxShape.circle,
        ),
        child: widget.child,
      ),
    );
  }
}
