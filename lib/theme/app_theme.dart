// Defines the light and dark themes and their shared styles.

import 'package:flutter/material.dart';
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

  static const double small = 14;
  static const double medium = 18;
  static const double large = 24;
  static const double extraLarge = 32;
  static const double pill = 999;

  static const BorderRadius smallAll = BorderRadius.all(Radius.circular(small));
  static const BorderRadius mediumAll = BorderRadius.all(
    Radius.circular(medium),
  );
  static const BorderRadius largeAll = BorderRadius.all(Radius.circular(large));
  static const BorderRadius extraLargeAll = BorderRadius.all(
    Radius.circular(extraLarge),
  );
  static const BorderRadius pillAll = BorderRadius.all(Radius.circular(pill));
}

class AppTheme {
  const AppTheme._();

  static const String displayFont = 'Outfit';

  static const String bodyFont = 'PlusJakartaSans';

  /// A slightly darker or lighter surface for small controls.
  static Color controlSurface(ColorScheme colors) =>
      Color.alphaBlend(colors.onSurface.withValues(alpha: .08), colors.surface);

  /// The surface behind icons, a little stronger in the light theme.
  static Color iconSurface(ColorScheme colors) => Color.alphaBlend(
    colors.onSurface.withValues(
      alpha: colors.brightness == Brightness.dark ? .12 : .13,
    ),
    colors.surface,
  );

  /// The fill of a text field, which changes with focus and errors. Fields have
  /// no border, so the fill is what shows their state.
  static Color inputFill(ColorScheme colors) =>
      WidgetStateColor.resolveWith((states) {
        final focused = states.contains(WidgetState.focused);
        final dark = colors.brightness == Brightness.dark;
        if (states.contains(WidgetState.error)) {
          return Color.alphaBlend(
            colors.error.withValues(alpha: focused ? .14 : .08),
            colors.surface,
          );
        }
        return Color.alphaBlend(
          colors.onSurface.withValues(
            alpha: dark ? (focused ? .20 : .16) : (focused ? .03 : .06),
          ),
          colors.surface,
        );
      });

  /// The fill of a resting text field, for parts that should match it but
  /// are not fields.
  static Color fieldFill(ColorScheme colors) =>
      WidgetStateProperty.resolveAs(inputFill(colors), const <WidgetState>{});

  /// The background of cards.
  static Color card(ColorScheme colors) => colors.surfaceContainerLowest;

  static const Color accent = AppColors.primary;
  static const Color onAccent = AppColors.white;

  /// A soft brand surface for icons and tags.
  static Color accentSoft(ColorScheme colors) =>
      colors.brightness == Brightness.dark
      ? AppColors.darkPrimaryContainer
      : colors.surfaceContainerHigh;

  /// The text colour on [accentSoft].
  static Color onAccentSoft(ColorScheme colors) =>
      colors.brightness == Brightness.dark
      ? AppColors.onDarkPrimaryContainer
      : AppColors.primaryVariant;

  /// The bubble colour of the traveller's own messages.
  static Color travellerBubble(ColorScheme colors) => colors.primary;

  /// The text colour inside the traveller's bubbles.
  static Color onTravellerBubble(ColorScheme colors) => colors.onPrimary;

  /// The brand colour for text. The dark theme uses a lighter tint, because the
  /// brand green is too dark to read there.
  static Color brandText(ColorScheme colors) =>
      colors.brightness == Brightness.dark ? colors.secondary : colors.primary;

  /// The background of the message box, which stands out more in
  /// the dark theme.
  static Color fieldSurface(ColorScheme colors) =>
      colors.brightness == Brightness.dark
      ? Color.alphaBlend(colors.onSurface.withValues(alpha: .14), colors.surface)
      : card(colors);

  /// A thin border that hardly shows, for cards and buttons.
  static Color subtleBorder(ColorScheme colors) => colors.outlineVariant
      .withValues(alpha: colors.brightness == Brightness.dark ? .45 : .55);

  /// A soft shadow below raised parts. The strength adjusts it
  /// for smaller elements.
  static List<BoxShadow> softShadow(ColorScheme colors, {double strength = 1}) {
    final dark = colors.brightness == Brightness.dark;
    return [
      BoxShadow(
        color: AppColors.black.withValues(alpha: (dark ? .34 : .07) * strength),
        blurRadius: 28,
        spreadRadius: -6,
        offset: const Offset(0, 12),
      ),
    ];
  }

  /// The light theme with the brand green on neutral surfaces.
  static ThemeData get lightTheme {
    final colorScheme = ColorScheme.fromSeed(
      seedColor: AppColors.primary,
      dynamicSchemeVariant: DynamicSchemeVariant.neutral,
      brightness: Brightness.light,
      primary: AppColors.primary,
      onPrimary: AppColors.white,
      primaryContainer: AppColors.lightPanelHigh,
      onPrimaryContainer: AppColors.forestInk,
      secondary: AppColors.lightAccent,
      onSecondary: AppColors.white,
      secondaryContainer: AppColors.lightSecondaryContainer,
      onSecondaryContainer: AppColors.forestInk,
      tertiary: AppColors.primaryVariant,
      onTertiary: AppColors.white,
      tertiaryContainer: AppColors.lightPanelHigh,
      onTertiaryContainer: AppColors.forestInk,
      error: AppStatus.error.light,
      onError: AppStatus.foreground(Brightness.light),
      surface: AppColors.lightSurface,
      onSurface: AppColors.lightTextPrimary,
      onSurfaceVariant: AppColors.lightTextSecondary,
      surfaceContainerLowest: AppColors.lightCard,
      surfaceContainerLow: AppColors.lightPanel,
      surfaceContainer: AppColors.lightPanelMid,
      surfaceContainerHigh: AppColors.lightPanelHigh,
      surfaceContainerHighest: AppColors.lightPanelHighest,
      surfaceTint: AppColors.transparent,
      outline: AppColors.lightOutline,
      outlineVariant: AppColors.lightOutlineVariant,
      inverseSurface: AppColors.forestInk,
      onInverseSurface: AppColors.lightSurface,
      inversePrimary: AppColors.brandTint,
      shadow: AppColors.black,
      scrim: AppColors.black,
    );

    return _buildTheme(
      colorScheme,
      Typography.material2021().black,
      AppColors.lightSurface,
    );
  }

  /// The dark theme. Its surfaces rise in small neutral steps, so the brand
  /// green stays visible on each of them.
  static ThemeData get darkTheme {
    final colorScheme = ColorScheme.fromSeed(
      seedColor: AppColors.primary,
      dynamicSchemeVariant: DynamicSchemeVariant.neutral,
      brightness: Brightness.dark,
      primary: AppColors.primary,
      onPrimary: AppColors.white,
      primaryContainer: AppColors.darkPrimaryContainer,
      onPrimaryContainer: AppColors.onDarkPrimaryContainer,
      secondary: AppColors.darkAccent,
      onSecondary: AppColors.onDarkAccent,
      secondaryContainer: AppColors.darkSecondaryContainer,
      onSecondaryContainer: AppColors.darkTextPrimary,
      tertiary: AppColors.brandTint,
      onTertiary: AppColors.onDarkAccent,
      tertiaryContainer: AppColors.darkPrimaryContainer,
      onTertiaryContainer: AppColors.darkTextPrimary,
      error: AppStatus.error.dark,
      onError: AppStatus.foreground(Brightness.dark),
      surface: AppColors.darkSurface,
      onSurface: AppColors.darkTextPrimary,
      onSurfaceVariant: AppColors.darkTextSecondary,
      surfaceContainerLowest: AppColors.darkCard,
      surfaceContainerLow: AppColors.darkPanel,
      surfaceContainer: AppColors.darkPanelMid,
      surfaceContainerHigh: AppColors.darkPanelHigh,
      surfaceContainerHighest: AppColors.darkPanelHighest,
      surfaceTint: AppColors.transparent,
      outline: AppColors.darkOutline,
      outlineVariant: AppColors.darkOutlineVariant,
      inverseSurface: AppColors.darkTextPrimary,
      onInverseSurface: AppColors.darkSurface,
      inversePrimary: AppColors.primaryVariant,
      shadow: AppColors.black,
      scrim: AppColors.black,
    );

    return _buildTheme(
      colorScheme,
      Typography.material2021().white,
      AppColors.darkSurface,
    );
  }

  /// Sets the sizes and weights for all text, with Outfit for headings and Plus
  /// Jakarta Sans for the rest.
  static TextTheme _textTheme(TextTheme base, ColorScheme colors) {
    final body = base.apply(
      fontFamily: bodyFont,
      bodyColor: colors.onSurface,
      displayColor: colors.onSurface,
    );

    /// Styles a heading with tight spacing.
    TextStyle? display(
      TextStyle? style,
      double size, {
      double letterSpacing = -0.4,
      double height = 1.08,
    }) => style?.copyWith(
      fontFamily: displayFont,
      fontSize: size,
      fontWeight: FontWeight.w700,
      letterSpacing: letterSpacing,
      height: height,
      color: colors.onSurface,
    );

    /// Styles body text and labels.
    TextStyle? text(
      TextStyle? style,
      double size,
      FontWeight weight, {
      double height = 1.45,
      double letterSpacing = 0,
      Color? color,
    }) => style?.copyWith(
      fontFamily: bodyFont,
      fontSize: size,
      fontWeight: weight,
      height: height,
      letterSpacing: letterSpacing,
      color: color ?? colors.onSurface,
    );

    return body.copyWith(
      displayLarge: display(
        body.displayLarge,
        52,
        letterSpacing: -1.6,
        height: 1.0,
      ),
      displayMedium: display(
        body.displayMedium,
        44,
        letterSpacing: -1.3,
        height: 1.0,
      ),
      displaySmall: display(
        body.displaySmall,
        36,
        letterSpacing: -1.0,
        height: 1.04,
      ),
      headlineLarge: display(
        body.headlineLarge,
        32,
        letterSpacing: -0.9,
        height: 1.06,
      ),
      headlineMedium: display(
        body.headlineMedium,
        27,
        letterSpacing: -0.6,
        height: 1.08,
      ),
      headlineSmall: display(body.headlineSmall, 23, letterSpacing: -0.4),
      titleLarge: display(
        body.titleLarge,
        20,
        letterSpacing: -0.2,
        height: 1.2,
      ),
      titleMedium: text(body.titleMedium, 16, FontWeight.w700, height: 1.3),
      titleSmall: text(body.titleSmall, 14, FontWeight.w700, height: 1.3),
      bodyLarge: text(body.bodyLarge, 15.5, FontWeight.w500),
      bodyMedium: text(body.bodyMedium, 14.5, FontWeight.w500),
      bodySmall: text(
        body.bodySmall,
        12.5,
        FontWeight.w500,
        height: 1.4,
        color: colors.onSurfaceVariant,
      ),
      labelLarge: text(
        body.labelLarge,
        14,
        FontWeight.w700,
        height: 1.2,
        letterSpacing: 0.1,
      ),
      labelMedium: text(
        body.labelMedium,
        12.5,
        FontWeight.w700,
        height: 1.25,
        letterSpacing: 0.1,
      ),
      labelSmall: text(
        body.labelSmall,
        11,
        FontWeight.w700,
        height: 1.25,
        letterSpacing: 0.6,
      ),
    );
  }

  /// Builds the complete theme from its colours, so both themes share the same
  /// shapes and spacing.
  static ThemeData _buildTheme(
    ColorScheme colors,
    TextTheme baseTextTheme,
    Color scaffold,
  ) {
    final dark = colors.brightness == Brightness.dark;
    final textTheme = _textTheme(baseTextTheme, colors);
    final buttonText = textTheme.labelLarge?.copyWith(fontSize: 15);
    const buttonShape = StadiumBorder();
    const fieldBorder = OutlineInputBorder(
      borderRadius: AppRadii.mediumAll,
      borderSide: BorderSide.none,
    );

    return ThemeData(
      useMaterial3: true,
      brightness: colors.brightness,
      colorScheme: colors,
      textTheme: textTheme,
      scaffoldBackgroundColor: scaffold,
      canvasColor: scaffold,
      visualDensity: VisualDensity.standard,
      appBarTheme: AppBarTheme(
        backgroundColor: colors.surface,
        foregroundColor: colors.onSurface,
        surfaceTintColor: AppColors.transparent,
        elevation: 0,
        scrolledUnderElevation: 0,
        centerTitle: false,
        titleSpacing: 20,
        titleTextStyle: textTheme.titleLarge,
      ),
      cardTheme: CardThemeData(
        color: card(colors),
        surfaceTintColor: AppColors.transparent,
        elevation: 0,
        margin: EdgeInsets.zero,
        shape: const RoundedRectangleBorder(borderRadius: AppRadii.largeAll),
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          backgroundColor: colors.primary,
          foregroundColor: colors.onPrimary,
          disabledBackgroundColor: colors.surfaceContainerHighest,
          disabledForegroundColor: colors.onSurfaceVariant,
          minimumSize: const Size(64, 52),
          padding: const EdgeInsets.symmetric(horizontal: 22, vertical: 14),
          shape: buttonShape,
          textStyle: buttonText,
        ),
      ),
      elevatedButtonTheme: ElevatedButtonThemeData(
        style: ElevatedButton.styleFrom(
          backgroundColor: colors.primary,
          foregroundColor: colors.onPrimary,
          elevation: 0,
          minimumSize: const Size(64, 52),
          shape: buttonShape,
          textStyle: buttonText,
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          foregroundColor: colors.onSurface,
          backgroundColor: AppColors.transparent,
          side: BorderSide(color: colors.outlineVariant, width: 1.2),
          minimumSize: const Size(64, 52),
          padding: const EdgeInsets.symmetric(horizontal: 22, vertical: 14),
          shape: buttonShape,
          textStyle: buttonText,
        ),
      ),
      textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(
          foregroundColor: colors.secondary,
          minimumSize: const Size(48, 44),
          shape: buttonShape,
          textStyle: textTheme.labelLarge,
        ),
      ),
      iconButtonTheme: IconButtonThemeData(
        style: IconButton.styleFrom(foregroundColor: colors.onSurfaceVariant),
      ),
      chipTheme: ChipThemeData(
        side: BorderSide.none,
        shape: const StadiumBorder(),
        backgroundColor: colors.surfaceContainerHigh,
        labelStyle: textTheme.labelMedium?.copyWith(
          color: colors.onSurface,
          fontWeight: FontWeight.w600,
        ),
        padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 0),
      ),
      inputDecorationTheme: InputDecorationThemeData(
        filled: true,
        fillColor: inputFill(colors),
        border: fieldBorder,
        enabledBorder: fieldBorder,
        disabledBorder: fieldBorder,
        focusedBorder: OutlineInputBorder(
          borderRadius: AppRadii.mediumAll,
          borderSide: BorderSide(color: brandText(colors), width: 1.4),
        ),
        errorBorder: OutlineInputBorder(
          borderRadius: AppRadii.mediumAll,
          borderSide: BorderSide(color: colors.error, width: 1.2),
        ),
        focusedErrorBorder: OutlineInputBorder(
          borderRadius: AppRadii.mediumAll,
          borderSide: BorderSide(color: colors.error, width: 1.6),
        ),
        contentPadding: const EdgeInsets.symmetric(
          horizontal: 18,
          vertical: 17,
        ),
        prefixIconColor: colors.onSurfaceVariant,
        suffixIconColor: colors.onSurfaceVariant,
        hintStyle: textTheme.bodyMedium?.copyWith(
          color: colors.onSurfaceVariant,
        ),
        labelStyle: textTheme.bodyMedium?.copyWith(
          color: colors.onSurfaceVariant,
        ),
        floatingLabelStyle: textTheme.labelLarge?.copyWith(
          color: colors.onSurface,
        ),
        errorStyle: textTheme.bodySmall?.copyWith(
          color: colors.error,
          fontWeight: FontWeight.w600,
        ),
      ),
      dialogTheme: DialogThemeData(
        backgroundColor: card(colors),
        surfaceTintColor: AppColors.transparent,
        elevation: 0,
        shape: const RoundedRectangleBorder(
          borderRadius: AppRadii.extraLargeAll,
        ),
        titleTextStyle: textTheme.headlineSmall,
        contentTextStyle: textTheme.bodyMedium?.copyWith(
          color: colors.onSurfaceVariant,
        ),
      ),
      bottomSheetTheme: BottomSheetThemeData(
        backgroundColor: card(colors),
        surfaceTintColor: AppColors.transparent,
        modalBackgroundColor: card(colors),
        elevation: 0,
        modalElevation: 0,
        showDragHandle: true,
        dragHandleColor: colors.outlineVariant,
        shape: const RoundedRectangleBorder(
          borderRadius: BorderRadius.vertical(
            top: Radius.circular(AppRadii.extraLarge),
          ),
        ),
      ),
      snackBarTheme: SnackBarThemeData(
        behavior: SnackBarBehavior.floating,
        backgroundColor: colors.inverseSurface,
        actionTextColor: dark ? AppColors.primaryVariant : AppColors.brandTint,
        elevation: 0,
        insetPadding: const EdgeInsets.fromLTRB(16, 8, 16, 16),
        shape: const RoundedRectangleBorder(borderRadius: AppRadii.mediumAll),
        contentTextStyle: textTheme.bodyMedium?.copyWith(
          color: colors.onInverseSurface,
          fontWeight: FontWeight.w600,
        ),
      ),
      drawerTheme: DrawerThemeData(
        backgroundColor: colors.surface,
        surfaceTintColor: AppColors.transparent,
        elevation: 0,
        scrimColor: AppColors.black.withValues(alpha: dark ? .55 : .32),
      ),
      listTileTheme: ListTileThemeData(
        iconColor: colors.onSurfaceVariant,
        textColor: colors.onSurface,
        titleTextStyle: textTheme.titleSmall,
        subtitleTextStyle: textTheme.bodySmall,
        shape: const RoundedRectangleBorder(borderRadius: AppRadii.mediumAll),
      ),
      dividerTheme: DividerThemeData(
        color: subtleBorder(colors),
        thickness: 1,
        space: 1,
      ),
      expansionTileTheme: ExpansionTileThemeData(
        iconColor: colors.onSurface,
        collapsedIconColor: colors.onSurfaceVariant,
        shape: const RoundedRectangleBorder(side: BorderSide.none),
        collapsedShape: const RoundedRectangleBorder(side: BorderSide.none),
      ),
      switchTheme: SwitchThemeData(
        trackOutlineColor: const WidgetStatePropertyAll(AppColors.transparent),
        trackOutlineWidth: const WidgetStatePropertyAll(0),
        thumbColor: WidgetStateProperty.resolveWith(
          (states) => states.contains(WidgetState.selected)
              ? AppColors.white
              : colors.outline,
        ),
        trackColor: WidgetStateProperty.resolveWith(
          (states) => states.contains(WidgetState.selected)
              ? colors.primary
              : colors.surfaceContainerHighest,
        ),
      ),
      checkboxTheme: CheckboxThemeData(
        shape: const RoundedRectangleBorder(
          borderRadius: BorderRadius.all(Radius.circular(7)),
        ),
        side: BorderSide(color: colors.outline, width: 1.6),
        fillColor: WidgetStateProperty.resolveWith(
          (states) => states.contains(WidgetState.selected)
              ? colors.primary
              : AppColors.transparent,
        ),
        checkColor: WidgetStatePropertyAll(colors.onPrimary),
      ),
      progressIndicatorTheme: ProgressIndicatorThemeData(
        color: colors.primary,
        linearTrackColor: colors.surfaceContainerHighest,
        circularTrackColor: AppColors.transparent,
      ),
      tooltipTheme: TooltipThemeData(
        decoration: BoxDecoration(
          color: colors.inverseSurface,
          borderRadius: AppRadii.smallAll,
        ),
        textStyle: textTheme.labelMedium?.copyWith(
          color: colors.onInverseSurface,
        ),
      ),
      popupMenuTheme: PopupMenuThemeData(
        color: card(colors),
        surfaceTintColor: AppColors.transparent,
        shape: const RoundedRectangleBorder(borderRadius: AppRadii.mediumAll),
      ),
      datePickerTheme: DatePickerThemeData(
        backgroundColor: card(colors),
        surfaceTintColor: AppColors.transparent,
        headerBackgroundColor: dark ? colors.surfaceContainerHigh : colors.primary,
        headerForegroundColor: dark ? colors.onSurface : colors.onPrimary,
        todayBorder: BorderSide.none,
        shape: const RoundedRectangleBorder(
          borderRadius: AppRadii.extraLargeAll,
        ),
      ),
      textSelectionTheme: TextSelectionThemeData(
        cursorColor: colors.secondary,
        selectionColor: AppColors.primary.withValues(alpha: dark ? .5 : .28),
        selectionHandleColor: colors.secondary,
      ),
    );
  }
}
