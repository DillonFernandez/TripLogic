import 'package:flutter/material.dart';

class AppColors {
  const AppColors._();

  static const Color primary = Color(0xFF1F7A5A);
  static const Color primaryVariant = Color(0xFF14523E);
  static const Color primaryLight = Color(0xFF267C5C);

  static const Color lightSurface = Color(0xFFFFFFFF);
  static const Color lightPanel = Color(0xFFF5F5F5);
  static const Color lightTextPrimary = Color(0xFF172B23);
  static const Color lightTextSecondary = Color(0xFF6F6F6F);
  static const Color lightAccent = Color(0xFF7D4D03);

  static const Color darkPrimary = Color(0xFF69BD9A);
  static const Color darkSurface = Color(0xFF121212);
  static const Color darkPanel = Color(0xFF1E1E1E);
  static const Color darkTextPrimary = Color(0xFFE7F0EB);
  static const Color darkTextSecondary = Color(0xFFB0B0B0);
  static const Color darkAccent = Color(0xFFF6AD55);

  static const Color white = Color(0xFFFFFFFF);
  static const Color black = Color(0xFF000000);
  static const Color transparent = Color(0x00000000);
}

enum AppStatus {
  success(Color(0xFF2E7D32), Color(0xFF81C784)),
  warning(Color(0xFF8A6100), Color(0xFFFFD166)),
  error(Color(0xFFB00020), Color(0xFFFF8A95));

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
  mint(Color(0xFFD5EDE2), Color(0xFF254D3E)),
  sky(Color(0xFFDCEAF9), Color(0xFF284563)),
  sand(Color(0xFFF7E6BD), Color(0xFF624A22)),
  lavender(Color(0xFFE8E0F4), Color(0xFF48395C)),
  rose(Color(0xFFF6DDE2), Color(0xFF613846));

  const ProfileSwatch(this.light, this.dark);

  final Color light;
  final Color dark;

  Color background(Brightness brightness) =>
      brightness == Brightness.dark ? dark : light;
}
