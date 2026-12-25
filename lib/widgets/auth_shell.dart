// Provides the shared layout and controls for the sign-in screens.

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_svg/flutter_svg.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/widgets/startup_background.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

/// Uses light icons over the photo at the top and matches the navigation bar to
/// the panel below.
SystemUiOverlayStyle startupOverlayStyle(ColorScheme colors) =>
    SystemUiOverlayStyle(
      statusBarColor: AppColors.transparent,
      statusBarBrightness: Brightness.dark,
      statusBarIconBrightness: Brightness.light,
      systemNavigationBarColor: AppTheme.card(colors),
      systemNavigationBarIconBrightness: colors.brightness == Brightness.dark
          ? Brightness.light
          : Brightness.dark,
      systemNavigationBarDividerColor: AppColors.transparent,
      systemStatusBarContrastEnforced: false,
      systemNavigationBarContrastEnforced: false,
    );

final emailPattern = RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$');

/// Opens a page without a transition, so the shared photo does not
/// seem to move.
PageRouteBuilder<T> noTransitionRoute<T>(Widget page) => PageRouteBuilder<T>(
  pageBuilder: (_, _, _) => page,
  transitionDuration: Duration.zero,
  reverseTransitionDuration: Duration.zero,
);

class AuthFormLayout extends StatelessWidget {
  const AuthFormLayout({
    super.key,
    required this.heroBuilder,
    required this.panel,
  });

  final Widget Function(bool compact) heroBuilder;
  final Widget panel;

  /// Places the form panel over the photo header, which shrinks while the
  /// keyboard is open to leave room for the fields.
  @override
  Widget build(BuildContext context) {
    final colorScheme = Theme.of(context).colorScheme;

    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: startupOverlayStyle(colorScheme),
      child: Builder(
        builder: (keyboardContext) {
          final keyboardVisible =
              MediaQuery.viewInsetsOf(keyboardContext).bottom > 0;
          final topPadding = MediaQuery.paddingOf(keyboardContext).top;

          return Scaffold(
            backgroundColor: AppTheme.card(colorScheme),
            body: LayoutBuilder(
              builder: (_, constraints) {
                final screenHeight = constraints.maxHeight;
                final preferredHeroHeight = keyboardVisible
                    ? topPadding + 102
                    : (screenHeight * 0.38).clamp(250.0, 310.0).toDouble();
                final heroHeight = preferredHeroHeight
                    .clamp(0.0, screenHeight)
                    .toDouble();
                final panelTop = (heroHeight - 34).clamp(0.0, screenHeight);

                return Stack(
                  children: [
                    Positioned(
                      top: 0,
                      left: 0,
                      right: 0,
                      height: heroHeight,
                      child: heroBuilder(keyboardVisible),
                    ),
                    Positioned.fill(top: panelTop, child: panel),
                  ],
                );
              },
            ),
          );
        },
      ),
    );
  }
}

class AuthHero extends StatelessWidget {
  const AuthHero({
    super.key,
    required this.compact,
    required this.onBack,
    required this.badgeLabel,
    required this.badgeIcon,
    required this.badgeSemanticsLabel,
    required this.titleLead,
    required this.titleAccent,
    required this.subtitle,
  });

  final bool compact;
  final VoidCallback onBack;
  final String badgeLabel;
  final IconData badgeIcon;
  final String badgeSemanticsLabel;
  final String titleLead;
  final String titleAccent;
  final String subtitle;

  /// Builds the photo header. The compact form leaves out the headline while
  /// the keyboard is open.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Stack(
      fit: StackFit.expand,
      children: [
        const StartupBackground(alignment: Alignment(0, -0.1)),
        SafeArea(
          bottom: false,
          child: Padding(
            padding: EdgeInsets.fromLTRB(22, 12, 22, compact ? 22 : 58),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    TripCircleButton(
                      icon: Icons.arrow_back_ios_new_rounded,
                      iconSize: 17,
                      size: 46,
                      tooltip: 'Back',
                      style: TripCircleStyle.glass,
                      onPressed: onBack,
                    ),
                    const Spacer(),
                    TripBrandBadge(
                      label: badgeLabel,
                      icon: badgeIcon,
                      semanticsLabel: badgeSemanticsLabel,
                    ),
                  ],
                ),
                if (!compact) ...[
                  const SizedBox(height: 12),
                  Expanded(
                    child: LayoutBuilder(
                      builder: (_, constraints) => Align(
                        alignment: Alignment.bottomLeft,
                        child: FittedBox(
                          fit: BoxFit.scaleDown,
                          alignment: Alignment.bottomLeft,
                          child: SizedBox(
                            width: constraints.maxWidth,
                            child: Column(
                              mainAxisSize: MainAxisSize.min,
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                TripAccentHeadline(
                                  lead: titleLead,
                                  accent: titleAccent,
                                  style: theme.textTheme.displaySmall?.copyWith(
                                    color: AppColors.white,
                                    fontSize: 38,
                                  ),
                                ),
                                const SizedBox(height: 8),
                                Text(
                                  subtitle,
                                  maxLines: 2,
                                  overflow: TextOverflow.ellipsis,
                                  style: theme.textTheme.bodyMedium?.copyWith(
                                    color: AppColors.white.withValues(
                                      alpha: 0.86,
                                    ),
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      ),
                    ),
                  ),
                ],
              ],
            ),
          ),
        ),
      ],
    );
  }
}

class AuthSheet extends StatelessWidget {
  const AuthSheet({
    super.key,
    required this.child,
    this.maxWidth = 460,
    this.padding = const EdgeInsets.fromLTRB(24, 28, 24, 26),
  });

  final Widget child;
  final double maxWidth;
  final EdgeInsets padding;

  static const radius = BorderRadius.vertical(top: Radius.circular(34));

  /// Builds the rounded panel that holds a form. It scrolls, and dragging it
  /// hides the keyboard.
  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;

    return DecoratedBox(
      decoration: BoxDecoration(
        color: AppTheme.card(colors),
        borderRadius: radius,
        boxShadow: [
          BoxShadow(
            color: AppColors.black.withValues(
              alpha: colors.brightness == Brightness.dark ? .40 : .16,
            ),
            blurRadius: 34,
            spreadRadius: -10,
            offset: const Offset(0, -8),
          ),
        ],
      ),
      child: ClipRRect(
        borderRadius: radius,
        child: SafeArea(
          top: false,
          child: SingleChildScrollView(
            keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
            padding: padding,
            child: Center(
              child: ConstrainedBox(
                constraints: BoxConstraints(maxWidth: maxWidth),
                child: child,
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class AuthSheetHeading extends StatelessWidget {
  const AuthSheetHeading({
    super.key,
    required this.title,
    required this.subtitle,
  });

  final String title;
  final String subtitle;

  /// Builds the title and the short instruction above a form.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(title, style: theme.textTheme.headlineMedium),
        const SizedBox(height: 6),
        Text(
          subtitle,
          style: theme.textTheme.bodyMedium?.copyWith(
            color: theme.colorScheme.onSurfaceVariant,
          ),
        ),
      ],
    );
  }
}

class AuthModeSwitch extends StatelessWidget {
  const AuthModeSwitch({
    super.key,
    required this.loginSelected,
    required this.onSwitch,
  });

  final bool loginSelected;
  final VoidCallback onSwitch;

  /// Builds the switch between signing in and registering. Tapping the current
  /// choice does nothing.
  @override
  Widget build(BuildContext context) {
    return TripSegmentedControl<bool>(
      selected: loginSelected,
      trackColor: Theme.of(context).brightness == Brightness.dark
          ? AppTheme.fieldFill(Theme.of(context).colorScheme)
          : null,
      segments: const [
        TripSegment(value: true, label: 'Login'),
        TripSegment(value: false, label: 'Register'),
      ],
      onSelected: (login) {
        if (login != loginSelected) onSwitch();
      },
    );
  }
}

/// Gives the text fields of the sign-in pages the same icon, padding
/// and hint style.
InputDecoration authInputDecoration(
  BuildContext context, {
  required String hintText,
  required IconData icon,
  Widget? suffixIcon,
}) {
  final colors = Theme.of(context).colorScheme;
  return InputDecoration(
    hintText: hintText,
    prefixIcon: Padding(
      padding: const EdgeInsets.only(left: 6),
      child: Icon(icon, size: 20, color: colors.onSurfaceVariant),
    ),
    suffixIcon: suffixIcon,
    contentPadding: const EdgeInsets.symmetric(horizontal: 18, vertical: 19),
  );
}

class AuthPrimaryButton extends StatelessWidget {
  const AuthPrimaryButton({
    super.key,
    required this.label,
    required this.loading,
    required this.onPressed,
  });

  final String label;
  final bool loading;
  final VoidCallback onPressed;

  /// Builds the main button, which shows progress and cannot be pressed while
  /// a request runs.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final dark = colors.brightness == Brightness.dark;

    return SizedBox(
      width: double.infinity,
      height: 60,
      child: FilledButton(
        onPressed: loading ? null : onPressed,
        style: FilledButton.styleFrom(
          padding: const EdgeInsets.fromLTRB(26, 6, 6, 6),
        ),
        child: loading
            ? SizedBox.square(
                dimension: 24,
                child: CircularProgressIndicator(
                  strokeWidth: 2.5,
                  color: colors.onSurfaceVariant,
                ),
              )
            : Row(
                children: [
                  Expanded(
                    child: Text(
                      label,
                      style: theme.textTheme.titleMedium?.copyWith(
                        color: colors.onPrimary,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                  Container(
                    width: 48,
                    height: 48,
                    decoration: BoxDecoration(
                      color: dark ? AppColors.forestInk : AppColors.white,
                      shape: BoxShape.circle,
                    ),
                    child: Icon(
                      Icons.arrow_forward_rounded,
                      color: dark ? AppColors.brandTint : AppColors.primary,
                    ),
                  ),
                ],
              ),
      ),
    );
  }
}

class AuthDividerLabel extends StatelessWidget {
  const AuthDividerLabel({super.key, required this.label});

  final String label;

  /// Builds a line with a label in the middle that can wrap when the
  /// text is large.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return LayoutBuilder(
      builder: (_, constraints) => Row(
        children: [
          const Expanded(child: Divider()),
          ConstrainedBox(
            constraints: BoxConstraints(maxWidth: constraints.maxWidth * 0.6),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 14),
              child: Text(
                label,
                maxLines: 2,
                textAlign: TextAlign.center,
                style: theme.textTheme.bodySmall,
              ),
            ),
          ),
          const Expanded(child: Divider()),
        ],
      ),
    );
  }
}

class AuthSocialOptions extends StatelessWidget {
  const AuthSocialOptions({super.key});

  /// Builds the Google and Facebook options, one above the other when the
  /// screen is narrow or the text is large.
  @override
  Widget build(BuildContext context) {
    final textScale = MediaQuery.textScalerOf(context).scale(1);
    final google = _SocialOption(
      label: 'Google',
      icon: SvgPicture.asset(
        'lib/assets/images/startup/icons8-google.svg',
        width: 20,
        height: 20,
      ),
    );
    final facebook = _SocialOption(
      label: 'Facebook',
      icon: SvgPicture.asset(
        'lib/assets/images/startup/icons8-facebook.svg',
        width: 20,
        height: 20,
      ),
    );

    return LayoutBuilder(
      builder: (_, constraints) {
        final stackOptions = constraints.maxWidth < 360 || textScale > 1.2;

        if (stackOptions) {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [google, const SizedBox(height: 12), facebook],
          );
        }

        return Row(
          children: [
            Expanded(child: google),
            const SizedBox(width: 12),
            Expanded(child: facebook),
          ],
        );
      },
    );
  }
}

class _SocialOption extends StatelessWidget {
  const _SocialOption({required this.label, required this.icon});

  final String label;
  final Widget icon;

  /// Builds one option, which grows with the text size so its label is
  /// not cut off.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final textScale = MediaQuery.textScalerOf(context).scale(1);
    final extraHeight = ((textScale - 1) * 18).clamp(0.0, 30.0).toDouble();

    return Container(
      height: 56 + extraHeight,
      padding: const EdgeInsets.symmetric(horizontal: 16),
      decoration: BoxDecoration(
        color: AppTheme.card(colors),
        borderRadius: AppRadii.pillAll,
        border: Border.all(color: colors.outlineVariant, width: 1.2),
      ),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          icon,
          const SizedBox(width: 10),
          Flexible(
            child: Text(
              label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: theme.textTheme.titleSmall,
            ),
          ),
        ],
      ),
    );
  }
}
