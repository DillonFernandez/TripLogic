// Defines the light and dark themes and their shared styles.

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:trip_logic/theme/app_colors.dart';

final ValueNotifier<ThemeMode> appThemeModeNotifier = ValueNotifier(
  ThemeMode.system,
);

/// Reads the saved theme and follows the phone's setting when none was chosen.
Future<ThemeMode> loadThemeModePreference() async {
  final prefs = await SharedPreferences.getInstance();
  final savedValue = prefs.getString('app_theme_mode');

  switch (savedValue) {
    case 'light':
      return ThemeMode.light;
    case 'dark':
      return ThemeMode.dark;
    case 'system':
    default:
      return ThemeMode.system;
  }
}

/// Saves the theme choice for the next start.
Future<void> saveThemeModePreference(ThemeMode mode) async {
  final prefs = await SharedPreferences.getInstance();

  switch (mode) {
    case ThemeMode.light:
      await prefs.setString('app_theme_mode', 'light');
      break;
    case ThemeMode.dark:
      await prefs.setString('app_theme_mode', 'dark');
      break;
    case ThemeMode.system:
      await prefs.setString('app_theme_mode', 'system');
      break;
  }
}

class AppRadii {
  const AppRadii._();

  static const BorderRadius thumbAll = BorderRadius.all(Radius.circular(14));
  static const BorderRadius fieldAll = BorderRadius.all(Radius.circular(16));
  static const BorderRadius cardAll = BorderRadius.all(Radius.circular(22));
  static const BorderRadius photoAll = BorderRadius.all(Radius.circular(24));
  static const BorderRadius popupAll = BorderRadius.all(Radius.circular(28));
  static const BorderRadius pillAll = BorderRadius.all(Radius.circular(999));
}

class AppTheme {
  const AppTheme._();

  static const String font = 'Inter';

  /// The soft shadow of parts that float above the page.
  static List<BoxShadow> floatShadow(BuildContext context) => [
    BoxShadow(
      color: AppColors.black.withValues(
        alpha: Theme.of(context).brightness == Brightness.dark ? .32 : .10,
      ),
      blurRadius: 24,
      offset: const Offset(0, 8),
    ),
  ];

  static final ThemeData lightTheme = _build(
    Brightness.light,
    TripColors.light,
  );
  static final ThemeData darkTheme = _build(Brightness.dark, TripColors.dark);

  /// Matches the phone's bars to the page. Light icons are used on dark photos.
  static SystemUiOverlayStyle overlayStyle(
    BuildContext context, {
    bool? lightStatusIcons,
  }) {
    final dark = Theme.of(context).brightness == Brightness.dark;
    final lightIcons = lightStatusIcons ?? dark;
    return SystemUiOverlayStyle(
      statusBarColor: AppColors.transparent,
      statusBarBrightness: lightIcons ? Brightness.dark : Brightness.light,
      statusBarIconBrightness: lightIcons ? Brightness.light : Brightness.dark,
      systemNavigationBarColor: AppColors.transparent,
      systemNavigationBarIconBrightness: dark
          ? Brightness.light
          : Brightness.dark,
      systemNavigationBarDividerColor: AppColors.transparent,
      systemStatusBarContrastEnforced: false,
      systemNavigationBarContrastEnforced: false,
    );
  }

  /// Sets the sizes and weights for all text. Large text uses the display
  /// shapes of Inter with tighter spacing.
  static TextTheme _textTheme(TripColors colors) {
    /// Styles a heading.
    TextStyle heading(double size, double spacing, double height) => TextStyle(
      fontFamily: font,
      fontSize: size,
      fontWeight: FontWeight.w700,
      fontVariations: const [FontVariation('opsz', 32)],
      letterSpacing: spacing,
      height: height,
      color: colors.text,
    );

    /// Styles body text and labels.
    TextStyle text(double size, FontWeight weight, {double height = 1.4}) =>
        TextStyle(
          fontFamily: font,
          fontSize: size,
          fontWeight: weight,
          letterSpacing: size >= 15 ? -.15 : 0,
          height: height,
          color: colors.text,
        );

    return TextTheme(
      displayLarge: heading(44, -1.5, 1.1),
      displayMedium: heading(40, -1.4, 1.12),
      displaySmall: heading(38, -1.3, 1.14),
      headlineLarge: heading(33, -1.0, 1.18),
      headlineMedium: heading(28, -.75, 1.2),
      headlineSmall: heading(22, -.45, 1.25),
      titleLarge: heading(20, -.35, 1.25),
      titleMedium: text(17, FontWeight.w600, height: 1.3),
      titleSmall: text(15.5, FontWeight.w600, height: 1.3),
      bodyLarge: text(16, FontWeight.w400, height: 1.42),
      bodyMedium: text(15, FontWeight.w400, height: 1.42),
      bodySmall: text(
        13.5,
        FontWeight.w400,
        height: 1.4,
      ).copyWith(color: colors.secondaryText),
      labelLarge: text(16, FontWeight.w600, height: 1.2),
      labelMedium: text(14, FontWeight.w500, height: 1.25),
      labelSmall: text(
        12.5,
        FontWeight.w400,
        height: 1.25,
      ).copyWith(color: colors.secondaryText),
    );
  }

  /// Builds the complete theme from its colours, so both themes share the same
  /// shapes and spacing.
  static ThemeData _build(Brightness brightness, TripColors colors) {
    final textTheme = _textTheme(colors);
    final scheme = ColorScheme(
      brightness: brightness,
      primary: AppColors.primary,
      onPrimary: AppColors.white,
      primaryContainer: colors.messageTint,
      onPrimaryContainer: colors.text,
      secondary: AppColors.secondary,
      onSecondary: AppColors.ink,
      secondaryContainer: colors.surface2,
      onSecondaryContainer: colors.text,
      error: AppColors.error,
      onError: AppColors.white,
      errorContainer: colors.errorTint,
      onErrorContainer: colors.text,
      surface: colors.background,
      onSurface: colors.text,
      onSurfaceVariant: colors.secondaryText,
      surfaceContainerLowest: colors.background,
      surfaceContainerLow: colors.surface1,
      surfaceContainer: colors.surface1,
      surfaceContainerHigh: colors.surface2,
      surfaceContainerHighest: colors.surface3,
      surfaceTint: AppColors.transparent,
      outline: colors.outline,
      outlineVariant: colors.separator,
      inverseSurface: colors.text,
      onInverseSurface: colors.background,
      inversePrimary: AppColors.secondary,
      shadow: AppColors.black,
      scrim: AppColors.black,
    );
    const shape = StadiumBorder();
    const padding = EdgeInsets.symmetric(horizontal: 20, vertical: 12);

    return ThemeData(
      useMaterial3: true,
      brightness: brightness,
      colorScheme: scheme,
      extensions: [colors],
      fontFamily: font,
      textTheme: textTheme,
      scaffoldBackgroundColor: colors.background,
      canvasColor: colors.background,
      splashFactory: InkSparkle.splashFactory,
      iconTheme: IconThemeData(color: colors.text, size: 22),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          backgroundColor: AppColors.primary,
          foregroundColor: AppColors.white,
          disabledBackgroundColor: colors.surface2,
          disabledForegroundColor: colors.secondaryText,
          minimumSize: const Size(64, 54),
          padding: padding,
          shape: shape,
          textStyle: textTheme.labelLarge,
          iconSize: 20,
        ),
      ),
      textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(
          foregroundColor: colors.link,
          minimumSize: const Size(48, 44),
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
          shape: shape,
          textStyle: textTheme.titleSmall,
        ),
      ),
      iconButtonTheme: IconButtonThemeData(
        style: IconButton.styleFrom(foregroundColor: colors.secondaryText),
      ),
      inputDecorationTheme: InputDecorationThemeData(
        filled: false,
        isDense: true,
        border: InputBorder.none,
        enabledBorder: InputBorder.none,
        disabledBorder: InputBorder.none,
        focusedBorder: InputBorder.none,
        errorBorder: InputBorder.none,
        focusedErrorBorder: InputBorder.none,
        hintStyle: textTheme.bodyLarge?.copyWith(color: colors.secondaryText),
        labelStyle: textTheme.bodyLarge?.copyWith(color: colors.secondaryText),
        floatingLabelStyle: textTheme.bodyLarge?.copyWith(
          color: colors.secondaryText,
        ),
      ),
      dialogTheme: DialogThemeData(
        backgroundColor: colors.popup,
        surfaceTintColor: AppColors.transparent,
        elevation: 0,
        barrierColor: AppColors.black.withValues(alpha: .58),
        shape: const RoundedRectangleBorder(borderRadius: AppRadii.popupAll),
      ),
      bottomSheetTheme: BottomSheetThemeData(
        backgroundColor: colors.popup,
        modalBackgroundColor: colors.popup,
        modalBarrierColor: AppColors.black.withValues(alpha: .58),
        surfaceTintColor: AppColors.transparent,
        elevation: 0,
        modalElevation: 0,
        shape: const RoundedRectangleBorder(
          borderRadius: BorderRadius.vertical(top: Radius.circular(28)),
        ),
      ),
      snackBarTheme: SnackBarThemeData(
        behavior: SnackBarBehavior.floating,
        backgroundColor: colors.notice,
        actionTextColor: colors.link,
        elevation: 6,
        insetPadding: const EdgeInsets.fromLTRB(16, 8, 16, 16),
        shape: RoundedRectangleBorder(
          borderRadius: const BorderRadius.all(Radius.circular(18)),
          side: BorderSide(color: colors.separator),
        ),
        contentTextStyle: textTheme.labelMedium,
      ),
      drawerTheme: DrawerThemeData(
        backgroundColor: colors.background,
        surfaceTintColor: AppColors.transparent,
        elevation: 0,
        scrimColor: AppColors.black.withValues(alpha: .5),
      ),
      listTileTheme: ListTileThemeData(
        iconColor: colors.text,
        textColor: colors.text,
        titleTextStyle: textTheme.titleSmall,
        subtitleTextStyle: textTheme.bodySmall,
      ),
      dividerTheme: DividerThemeData(
        color: colors.separator,
        thickness: 1,
        space: 1,
      ),
      switchTheme: SwitchThemeData(
        trackOutlineColor: const WidgetStatePropertyAll(AppColors.transparent),
        trackOutlineWidth: const WidgetStatePropertyAll(0),
        thumbColor: const WidgetStatePropertyAll(AppColors.white),
        trackColor: WidgetStateProperty.resolveWith(
          (states) => states.contains(WidgetState.selected)
              ? AppColors.primary
              : colors.surface3,
        ),
      ),
      checkboxTheme: CheckboxThemeData(
        shape: const CircleBorder(),
        side: BorderSide(color: colors.outline, width: 1.5),
        fillColor: WidgetStateProperty.resolveWith(
          (states) => states.contains(WidgetState.selected)
              ? AppColors.primary
              : AppColors.transparent,
        ),
        checkColor: const WidgetStatePropertyAll(AppColors.white),
      ),
      progressIndicatorTheme: ProgressIndicatorThemeData(
        color: AppColors.primary,
        circularTrackColor: colors.surface3,
        linearTrackColor: colors.surface3,
      ),
      tooltipTheme: TooltipThemeData(
        decoration: BoxDecoration(
          color: colors.text,
          borderRadius: const BorderRadius.all(Radius.circular(10)),
        ),
        textStyle: textTheme.labelMedium?.copyWith(color: colors.background),
      ),
      textSelectionTheme: TextSelectionThemeData(
        cursorColor: colors.link,
        selectionColor: AppColors.primary.withValues(alpha: .3),
        selectionHandleColor: AppColors.primary,
      ),
    );
  }
}
