// Defines every colour used in the app.

import 'package:flutter/material.dart';

class AppColors {
  const AppColors._();

  /// Brand green. Primary fills in both themes, the launcher icon and the
  /// launch screen. White text on it meets WCAG AA (5.3:1).
  static const Color primary = Color(0xFF1F7A5A);

  static const Color primaryVariant = Color(0xFF173D2E);

  static const Color primaryLight = Color(0xFF1D6A4C);

  static const Color forestInk = Color(0xFF0D1F16);

  /// Lighter tint of the brand green for dark surfaces, where the brand green
  /// is too dark to read.
  static const Color brandTint = Color(0xFF55C39D);

  static const Color lightSurface = Color(0xFFF3F6F1);
  static const Color lightCard = Color(0xFFFFFFFF);
  static const Color lightPanel = Color(0xFFEAEFE7);
  static const Color lightPanelMid = Color(0xFFE5EBE2);
  static const Color lightPanelHigh = Color(0xFFDFE6DB);
  static const Color lightPanelHighest = Color(0xFFD8E0D4);
  static const Color lightTextPrimary = forestInk;
  static const Color lightTextSecondary = Color(0xFF4A5A51);
  static const Color lightOutline = Color(0xFF6F7F75);
  static const Color lightOutlineVariant = Color(0xFFC3CDC5);
  static const Color lightAccent = primaryLight;
  static const Color lightSecondaryContainer = Color(0xFFDCEBDF);

  /// Dark theme background. Surfaces step up in small, neutral increments so
  /// the brand green keeps at least 3:1 against every one of them.
  static const Color darkSurface = Color(0xFF121212);
  static const Color darkPanel = Color(0xFF171918);
  static const Color darkPanelMid = Color(0xFF1A1C1B);
  static const Color darkCard = Color(0xFF1D1F1E);
  static const Color darkPanelHigh = Color(0xFF1E201F);
  static const Color darkPanelHighest = Color(0xFF202221);
  static const Color darkTextPrimary = Color(0xFFECEFED);
  static const Color darkTextSecondary = Color(0xFFADB6B0);
  static const Color darkOutline = Color(0xFF7F8A83);
  static const Color darkOutlineVariant = Color(0xFF353A37);

  static const Color darkAccent = brandTint;
  static const Color onDarkAccent = Color(0xFF0B2A1E);

  static const Color darkPrimaryContainer = Color(0xFF1C4A3A);
  static const Color onDarkPrimaryContainer = darkTextPrimary;
  static const Color darkSecondaryContainer = Color(0xFF183428);


  static const Color white = Color(0xFFFFFFFF);
  static const Color black = Color(0xFF000000);
  static const Color transparent = Color(0x00000000);
}

enum AppStatus {
  success(Color(0xFF1E6B30), Color(0xFF86BF94)),
  warning(Color(0xFF7A5200), Color(0xFFD6B25E)),
  error(Color(0xFFB3261E), Color(0xFFE0857B));

  const AppStatus(this.light, this.dark);

  final Color light;
  final Color dark;

  Color background(Brightness brightness) =>
      brightness == Brightness.dark ? dark : light;

  static Color foreground(Brightness brightness) =>
      brightness == Brightness.dark ? AppColors.darkSurface : AppColors.white;
}

// Keep the slot order stable because the chosen index is saved per account.
enum ProfileSwatch {
  mint(Color(0xFFD9E2DD), Color(0xFF254D3E)),
  sky(Color(0xFFD9DFE6), Color(0xFF284563)),
  sand(Color(0xFFE3DED3), Color(0xFF624A22)),
  lavender(Color(0xFFE0DCE4), Color(0xFF48395C)),
  rose(Color(0xFFE4DADB), Color(0xFF613846));

  const ProfileSwatch(this.light, this.dark);

  final Color light;
  final Color dark;

  Color background(Brightness brightness) =>
      brightness == Brightness.dark ? dark : light;
}
