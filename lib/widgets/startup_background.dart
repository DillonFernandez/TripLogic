import 'package:flutter/material.dart';
import 'package:trip_logic/theme/app_colors.dart';

/// Travel photograph with a forest-tinted overlay, shared by the start-up
/// screens so that the splash, sign-in, registration and legal pages read as
/// one continuous story.
class StartupBackground extends StatelessWidget {
  const StartupBackground({
    super.key,
    this.alignment = const Alignment(0, 0.18),
    this.overlayStrength = 1,
  });

  static const String photoAsset =
      'lib/assets/images/startup/splash_screen_bg.webp';

  final Alignment alignment;

  /// Scales the darkening overlay; 1 suits text placed on the photo.
  final double overlayStrength;

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final top = (isDark ? .55 : .40) * overlayStrength;
    final bottom = (isDark ? .92 : .80) * overlayStrength;

    return Stack(
      fit: StackFit.expand,
      children: [
        Image.asset(
          photoAsset,
          fit: BoxFit.cover,
          alignment: alignment,
          filterQuality: FilterQuality.high,
          excludeFromSemantics: true,
        ),
        DecoratedBox(
          decoration: BoxDecoration(
            gradient: LinearGradient(
              begin: Alignment.topCenter,
              end: Alignment.bottomCenter,
              stops: const [0, .42, 1],
              colors: [
                AppColors.black.withValues(alpha: top.clamp(0.0, 1.0)),
                AppColors.forestInk.withValues(
                  alpha: (top * .35).clamp(0.0, 1.0),
                ),
                AppColors.forestInk.withValues(
                  alpha: bottom.clamp(0.0, 1.0),
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}
