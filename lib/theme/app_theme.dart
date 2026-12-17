import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:trip_logic/theme/app_colors.dart';

final ValueNotifier<ThemeMode> appThemeModeNotifier = ValueNotifier(
  ThemeMode.system,
);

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

class AppTheme {
  const AppTheme._();

  static Color controlSurface(ColorScheme colors) =>
      Color.alphaBlend(colors.onSurface.withValues(alpha: .10), colors.surface);

  static Color iconSurface(ColorScheme colors) =>
      colors.brightness == Brightness.dark
      ? colors.surfaceContainerHighest
      : Color.alphaBlend(
          colors.onSurface.withValues(alpha: .16),
          colors.surface,
        );

  static Color inputFill(ColorScheme colors) =>
      WidgetStateColor.resolveWith((states) {
        final focused = states.contains(WidgetState.focused);
        if (states.contains(WidgetState.error)) {
          return Color.alphaBlend(
            colors.error.withValues(alpha: focused ? .16 : .08),
            colors.surface,
          );
        }
        return Color.alphaBlend(
          colors.onSurface.withValues(alpha: focused ? .22 : .10),
          colors.surface,
        );
      });

  static ThemeData get lightTheme {
    final colorScheme = ColorScheme.fromSeed(
      seedColor: AppColors.primary,
      dynamicSchemeVariant: DynamicSchemeVariant.neutral,
      brightness: Brightness.light,
      primary: AppColors.primary,
      onPrimary: AppColors.white,
      surface: AppColors.lightSurface,
      onSurface: AppColors.lightTextPrimary,
      onSurfaceVariant: AppColors.lightTextSecondary,
      secondary: AppColors.lightAccent,
      onSecondary: AppColors.white,
      error: AppStatus.error.light,
      onError: AppStatus.foreground(Brightness.light),
      surfaceContainerLow: AppColors.lightPanel,
      surfaceContainer: AppColors.lightPanel,
      surfaceContainerHigh: Color.lerp(
        AppColors.lightPanel,
        AppColors.black,
        .004,
      ),
      surfaceContainerHighest: Color.lerp(
        AppColors.lightPanel,
        AppColors.black,
        .008,
      ),
      outline: AppColors.lightTextSecondary,
      outlineVariant: AppColors.lightTextSecondary.withValues(alpha: 0.32),
      inverseSurface: AppColors.lightTextPrimary,
      onInverseSurface: AppColors.lightSurface,
    );

    final baseTextTheme = Typography.material2021().black.apply(
      bodyColor: colorScheme.onSurface,
      displayColor: colorScheme.onSurface,
    );

    return ThemeData(
      useMaterial3: true,
      brightness: Brightness.light,
      colorScheme: colorScheme,
      appBarTheme: AppBarTheme(
        backgroundColor: colorScheme.surface,
        foregroundColor: colorScheme.onSurface,
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          foregroundColor: colorScheme.onSurface,
          backgroundColor: colorScheme.surfaceContainerHighest,
          side: BorderSide.none,
        ),
      ),
      chipTheme: const ChipThemeData(side: BorderSide.none),
      switchTheme: const SwitchThemeData(
        trackOutlineColor: WidgetStatePropertyAll(AppColors.transparent),
        trackOutlineWidth: WidgetStatePropertyAll(0),
      ),
      inputDecorationTheme: InputDecorationThemeData(
        filled: true,
        fillColor: inputFill(colorScheme),
        border: const UnderlineInputBorder(borderSide: BorderSide.none),
        hintStyle: TextStyle(color: colorScheme.onSurface),
        labelStyle: TextStyle(color: colorScheme.onSurface),
      ),
      textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(foregroundColor: colorScheme.onSurface),
      ),
      scaffoldBackgroundColor: AppColors.lightSurface,
      textTheme: baseTextTheme.copyWith(
        headlineMedium: baseTextTheme.headlineMedium?.copyWith(
          color: AppColors.lightTextPrimary,
          fontSize: 26,
          fontWeight: FontWeight.w700,
          height: 1.04,
        ),
        bodySmall: baseTextTheme.bodySmall?.copyWith(
          color: AppColors.lightTextSecondary,
          fontSize: 12,
          height: 1.35,
          fontWeight: FontWeight.w400,
        ),
      ),
    );
  }

  static ThemeData get darkTheme {
    final colorScheme = ColorScheme.fromSeed(
      seedColor: AppColors.darkPrimary,
      dynamicSchemeVariant: DynamicSchemeVariant.neutral,
      brightness: Brightness.dark,
      primary: AppColors.darkPrimary,
      onPrimary: AppColors.darkSurface,
      surface: AppColors.darkSurface,
      onSurface: AppColors.darkTextPrimary,
      onSurfaceVariant: AppColors.darkTextSecondary,
      secondary: AppColors.darkAccent,
      onSecondary: AppColors.darkSurface,
      error: AppStatus.error.dark,
      onError: AppStatus.foreground(Brightness.dark),
      surfaceContainerLow: AppColors.darkPanel,
      surfaceContainer: AppColors.darkPanel,
      surfaceContainerHigh: Color.lerp(
        AppColors.darkPanel,
        AppColors.darkTextPrimary,
        .04,
      ),
      surfaceContainerHighest: Color.lerp(
        AppColors.darkPanel,
        AppColors.darkTextPrimary,
        .08,
      ),
      outline: AppColors.darkTextSecondary,
      outlineVariant: AppColors.darkTextSecondary.withValues(alpha: 0.32),
      inverseSurface: AppColors.darkTextPrimary,
      onInverseSurface: AppColors.darkSurface,
    );

    final baseTextTheme = Typography.material2021().white.apply(
      bodyColor: colorScheme.onSurface,
      displayColor: colorScheme.onSurface,
    );

    return ThemeData(
      useMaterial3: true,
      brightness: Brightness.dark,
      colorScheme: colorScheme,
      appBarTheme: AppBarTheme(
        backgroundColor: colorScheme.surface,
        foregroundColor: colorScheme.onSurface,
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          foregroundColor: colorScheme.onSurface,
          backgroundColor: colorScheme.surfaceContainerHighest,
          side: BorderSide.none,
        ),
      ),
      chipTheme: const ChipThemeData(side: BorderSide.none),
      switchTheme: const SwitchThemeData(
        trackOutlineColor: WidgetStatePropertyAll(AppColors.transparent),
        trackOutlineWidth: WidgetStatePropertyAll(0),
      ),
      inputDecorationTheme: InputDecorationThemeData(
        filled: true,
        fillColor: inputFill(colorScheme),
        border: const UnderlineInputBorder(borderSide: BorderSide.none),
        hintStyle: TextStyle(color: colorScheme.onSurface),
        labelStyle: TextStyle(color: colorScheme.onSurface),
      ),
      textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(foregroundColor: colorScheme.onSurface),
      ),
      scaffoldBackgroundColor: AppColors.darkSurface,
      textTheme: baseTextTheme.copyWith(
        headlineMedium: baseTextTheme.headlineMedium?.copyWith(
          color: AppColors.darkTextPrimary,
          fontSize: 26,
          fontWeight: FontWeight.w700,
          height: 1.04,
        ),
        bodySmall: baseTextTheme.bodySmall?.copyWith(
          color: AppColors.darkTextSecondary,
          fontSize: 12,
          height: 1.35,
          fontWeight: FontWeight.w400,
        ),
      ),
    );
  }
}
