// Defines every colour used in the app, chosen so that text and buttons keep
// enough contrast in both themes.

import 'package:flutter/material.dart';

class AppColors {
  const AppColors._();

  static const Color primary = Color(0xFF356DF3);
  static const Color secondary = Color(0xFF87B8E9);
  static const Color error = Color(0xFFDC2626);
  static const Color warning = Color(0xFFF59E0B);
  static const Color success = Color(0xFF16A34A);

  static const Color ink = Color(0xFF1D1D1F);
  static const Color white = Color(0xFFFFFFFF);
  static const Color black = Color(0xFF000000);
  static const Color transparent = Color(0x00000000);
}

/// The neutral colours that differ between the light and the dark theme.
@immutable
class TripColors extends ThemeExtension<TripColors> {
  const TripColors({
    required this.background,
    required this.text,
    required this.secondaryText,
    required this.link,
    required this.messageTint,
    required this.surface1,
    required this.surface2,
    required this.surface3,
    required this.selectedTab,
    required this.popup,
    required this.popupField,
    required this.notice,
    required this.separator,
    required this.outline,
    required this.errorTint,
    required this.warningTint,
    required this.glass,
    required this.glassBorder,
    required this.photoShade,
  });

  static const light = TripColors(
    background: Color(0xFFFFFFFF),
    text: AppColors.ink,
    secondaryText: Color(0xFF5F5F67),
    link: AppColors.primary,
    messageTint: Color(0xFFE6EFFA),
    surface1: Color(0xFFF5F5F7),
    surface2: Color(0xFFEAEAEE),
    surface3: Color(0xFFD5D5DC),
    selectedTab: Color(0xFFFFFFFF),
    popup: Color(0xFFFFFFFF),
    popupField: Color(0xFFF3F3F6),
    notice: Color(0xFFFFFFFF),
    separator: Color(0xFFE3E3E8),
    outline: Color(0xFF85858E),
    errorTint: Color(0xFFFCEBEB),
    warningTint: Color(0xFFFEF4E2),
    glass: Color(0xB8FFFFFF),
    glassBorder: Color(0x33FFFFFF),
    photoShade: Color(0x00000000),
  );

  static const dark = TripColors(
    background: Color(0xFF121212),
    text: Color(0xFFF5F5F7),
    secondaryText: Color(0xFFA9A9B2),
    link: AppColors.secondary,
    messageTint: Color(0xFF1F2F45),
    surface1: Color(0xFF1D1D20),
    surface2: Color(0xFF2A2A2E),
    surface3: Color(0xFF424249),
    selectedTab: Color(0xFF4A4A52),
    popup: Color(0xFF1F1F23),
    popupField: Color(0xFF28282C),
    notice: Color(0xFF27272B),
    separator: Color(0xFF2D2D32),
    outline: Color(0xFF7C7C86),
    errorTint: Color(0xFF361C1D),
    warningTint: Color(0xFF33270F),
    glass: Color(0x991D1D20),
    glassBorder: Color(0x24FFFFFF),
    photoShade: Color(0x59000000),
  );

  final Color background;
  final Color text;
  final Color secondaryText;
  final Color link;
  final Color messageTint;
  final Color surface1;
  final Color surface2;
  final Color surface3;
  final Color selectedTab;
  final Color popup;
  final Color popupField;
  final Color notice;
  final Color separator;
  final Color outline;
  final Color errorTint;
  final Color warningTint;
  final Color glass;
  final Color glassBorder;

  /// Darkens photos in the dark theme so they do not glare.
  final Color photoShade;

  /// The colours of the theme around this widget.
  static TripColors of(BuildContext context) =>
      Theme.of(context).extension<TripColors>()!;

  /// The two palettes are fixed, so a copy is always the same.
  @override
  TripColors copyWith() => this;

  /// Switches in the middle of a theme change instead of mixing both palettes.
  @override
  TripColors lerp(TripColors? other, double t) =>
      other == null || t < .5 ? this : other;
}

enum AppStatus {
  success(AppColors.success),
  warning(AppColors.warning),
  error(AppColors.error);

  const AppStatus(this.color);

  final Color color;
}

enum ProfileSwatch {
  mint(Color(0xFFD9E2DD), Color(0xFF254D3E)),
  sky(Color(0xFFD9DFE6), Color(0xFF284563)),
  sand(Color(0xFFE3DED3), Color(0xFF624A22)),
  lavender(Color(0xFFE0DCE4), Color(0xFF48395C)),
  rose(Color(0xFFE4DADB), Color(0xFF613846));

  const ProfileSwatch(this.light, this.dark);

  final Color light;
  final Color dark;

  /// The avatar colour for the light or dark theme. The order of the colours
  /// must stay the same, because each account saves the position of its choice.
  Color background(Brightness brightness) =>
      brightness == Brightness.dark ? dark : light;
}
