import 'dart:math';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/profile_colour_preference.dart';
import 'package:trip_logic/widgets/profile_avatar_background.dart';

double _contrast(Color a, Color b) {
  final first = a.computeLuminance();
  final second = b.computeLuminance();
  return (max(first, second) + .05) / (min(first, second) + .05);
}

void main() {
  test('palette text, action, status and avatar pairs meet AA', () {
    for (final theme in [AppTheme.lightTheme, AppTheme.darkTheme]) {
      final colors = theme.colorScheme;
      final surfaces = [
        colors.surface,
        colors.surfaceContainerLow,
        colors.surfaceContainer,
        colors.surfaceContainerHigh,
        colors.surfaceContainerHighest,
      ];

      for (final surface in surfaces) {
        expect(_contrast(colors.onSurface, surface), greaterThanOrEqualTo(7));
        expect(
          _contrast(colors.onSurfaceVariant, surface),
          greaterThanOrEqualTo(4.5),
        );
        expect(_contrast(colors.primary, surface), greaterThanOrEqualTo(4.5));
        expect(_contrast(colors.secondary, surface), greaterThanOrEqualTo(4.5));
        expect(_contrast(colors.outline, surface), greaterThanOrEqualTo(3));
        for (final status in AppStatus.values) {
          expect(
            _contrast(status.background(theme.brightness), surface),
            greaterThanOrEqualTo(4.5),
          );
        }
      }
      expect(
        _contrast(colors.onPrimary, colors.primary),
        greaterThanOrEqualTo(4.5),
      );
      expect(
        _contrast(colors.onInverseSurface, colors.inverseSurface),
        greaterThanOrEqualTo(7),
      );
      expect(
        _contrast(colors.onError, colors.error),
        greaterThanOrEqualTo(4.5),
      );
      final field = AppTheme.inputFill(colors);
      final iconFill = AppTheme.iconSurface(colors);
      expect(
        _contrast(colors.onSurfaceVariant, iconFill),
        greaterThanOrEqualTo(3),
      );
      expect(
        _contrast(iconFill, colors.surfaceContainerLow),
        greaterThanOrEqualTo(1.18),
        reason: 'The decorative icon fill should remain visible on a panel.',
      );
      final focused = WidgetStateProperty.resolveAs(field, {
        WidgetState.focused,
      });
      expect(focused, isNot(AppTheme.controlSurface(colors)));
      for (final states in <Set<WidgetState>>[
        {},
        {WidgetState.focused},
        {WidgetState.error},
        {WidgetState.focused, WidgetState.error},
      ]) {
        final fill = WidgetStateProperty.resolveAs(field, states);
        expect(_contrast(colors.onSurface, fill), greaterThanOrEqualTo(4.5));
      }

      for (final status in AppStatus.values) {
        expect(
          _contrast(
            status.background(theme.brightness),
            AppStatus.foreground(theme.brightness),
          ),
          greaterThanOrEqualTo(4.5),
        );
      }
      for (final swatch in ProfileSwatch.values) {
        expect(
          _contrast(colors.onSurface, swatch.background(theme.brightness)),
          greaterThanOrEqualTo(7),
          reason: '${swatch.name} in ${theme.brightness.name}',
        );
      }
    }
    expect(
      _contrast(AppColors.primaryLight, AppColors.white),
      greaterThanOrEqualTo(4.5),
    );
  });

  test(
    'one valid index is persisted and a corrupt index is repaired',
    () async {
      SharedPreferences.setMockInitialValues({'profile_colour_index:other': 9});
      final choices = await Future.wait([
        loadProfileSwatch('traveller'),
        loadProfileSwatch('traveller'),
      ]);
      final index = (await SharedPreferences.getInstance()).getInt(
        'profile_colour_index:traveller',
      );
      expect(index, inInclusiveRange(0, ProfileSwatch.values.length - 1));
      expect(choices, [
        ProfileSwatch.values[index!],
        ProfileSwatch.values[index],
      ]);
      final repaired = await loadProfileSwatch('other');
      expect(repaired, isNotNull);

      SharedPreferences.setMockInitialValues({
        'profile_colour_index:traveller': index,
        'profile_colour_index:other': repaired!.index,
      });
      expect(await loadProfileSwatch('traveller'), choices.first);
      expect(await loadProfileSwatch('other'), repaired);
    },
  );

  testWidgets('all saved swatches switch with theme and stay account scoped', (
    tester,
  ) async {
    SharedPreferences.setMockInitialValues({
      for (final swatch in ProfileSwatch.values)
        'profile_colour_index:${swatch.name}': swatch.index,
    });
    for (final swatch in ProfileSwatch.values) {
      for (final mode in [ThemeMode.light, ThemeMode.dark]) {
        await tester.pumpWidget(
          MaterialApp(
            theme: AppTheme.lightTheme,
            darkTheme: AppTheme.darkTheme,
            themeMode: mode,
            home: ProfileAvatarBackground(
              uid: swatch.name,
              child: const Text('AB'),
            ),
          ),
        );
        await tester.pumpAndSettle();
        final decoration =
            tester
                    .widget<DecoratedBox>(
                      find.descendant(
                        of: find.byType(ProfileAvatarBackground),
                        matching: find.byType(DecoratedBox),
                      ),
                    )
                    .decoration
                as BoxDecoration;
        expect(
          decoration.color,
          mode == ThemeMode.dark ? swatch.dark : swatch.light,
        );
        expect(decoration.border, isNull);
        expect(decoration.shape, BoxShape.circle);
      }
    }
  });
}
