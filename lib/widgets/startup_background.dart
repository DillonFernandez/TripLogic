import 'package:flutter/material.dart';

class StartupBackground extends StatelessWidget {
  const StartupBackground({super.key});

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Image.asset(
      isDark
          ? 'lib/assets/images/startup/bg_dark.webp'
          : 'lib/assets/images/startup/bg_light.webp',
      fit: BoxFit.cover,
      alignment: Alignment.topCenter,
      filterQuality: FilterQuality.high,
      excludeFromSemantics: true,
    );
  }
}
