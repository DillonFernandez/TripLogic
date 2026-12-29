// Provides the shared layout and controls for the sign-in screens.

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_svg/flutter_svg.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/theme/trip_photos.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

final emailPattern = RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$');

/// Explains what is wrong with a typed email address, or returns null when it
/// is usable.
String? emailProblem(
  String? value, {
  String empty = 'Enter your email address.',
}) {
  final email = value?.trim() ?? '';

  if (email.isEmpty) return empty;
  return emailPattern.hasMatch(email) ? null : 'Enter a valid email address.';
}

/// Opens a page without a transition, for example between pages that show the
/// same photo.
PageRouteBuilder<T> noTransitionRoute<T>(Widget page) => PageRouteBuilder<T>(
  pageBuilder: (_, _, _) => page,
  transitionDuration: Duration.zero,
  reverseTransitionDuration: Duration.zero,
);

class AuthFormLayout extends StatelessWidget {
  const AuthFormLayout({
    super.key,
    required this.photo,
    this.alignment = Alignment.center,
    this.sky,
    this.horizon = .3,
    required this.title,
    required this.subtitle,
    required this.onBack,
    required this.child,
  });

  final TripPhoto photo;
  final Alignment alignment;

  /// Leaves room for the title by placing the photo below a sky of this
  /// colour.
  final Color? sky;
  final double horizon;
  final String title;
  final String subtitle;
  final VoidCallback onBack;
  final Widget child;

  /// Places the form below a photo that fades into the page. The photo and the
  /// title shrink while the keyboard is open to leave room for the fields.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);

    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: AppTheme.overlayStyle(context),
      child: Scaffold(
        body: LayoutBuilder(
          builder: (context, constraints) {
            final typing = MediaQuery.viewInsetsOf(context).bottom > 0;
            final top = MediaQuery.paddingOf(context).top;
            final full = (MediaQuery.sizeOf(context).height * .39).clamp(
              270.0,
              360.0,
            );
            final photoHeight = typing ? top + 190 : full;

            return TripStatusVeil(
              child: SingleChildScrollView(
                keyboardDismissBehavior:
                    ScrollViewKeyboardDismissBehavior.onDrag,
                child: Stack(
                  children: [
                    AnimatedContainer(
                      duration: const Duration(milliseconds: 220),
                      curve: Curves.easeOutCubic,
                      height: photoHeight,
                      child: Stack(
                        fit: StackFit.expand,
                        children: [
                          Positioned.fill(
                            bottom: 1,
                            child: switch (sky) {
                              final sky? => TripSkyPhoto(
                                photo,
                                sky: sky,
                                horizon: typing ? .1 : horizon,
                                alignment: alignment,
                              ),
                              null => TripPhotoView(
                                photo,
                                alignment: alignment,
                              ),
                            },
                          ),
                          TripPhotoFade(
                            from: typing ? .2 : .6,
                            veil: sky == null ? .42 : 0,
                          ),
                        ],
                      ),
                    ),
                    Center(
                      child: ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 480),
                        child: Padding(
                          padding: EdgeInsets.fromLTRB(
                            20,
                            top + 10,
                            20,
                            24 + MediaQuery.paddingOf(context).bottom,
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [
                              Align(
                                alignment: Alignment.centerLeft,
                                child: Transform.translate(
                                  offset: const Offset(-6, 0),
                                  child: TripCircleButton(
                                    icon: TripIcons.back,
                                    tooltip: 'Back',
                                    style: TripCircleStyle.glass,
                                    onPressed: onBack,
                                  ),
                                ),
                              ),
                              SizedBox(height: typing ? 34 : 20),
                              Semantics(
                                header: true,
                                child: Text(
                                  typing ? title.replaceAll('\n', ' ') : title,
                                  style: typing
                                      ? text.headlineMedium
                                      : text.displaySmall,
                                ),
                              ),
                              if (typing)
                                const SizedBox(height: 6)
                              else
                                AnimatedSize(
                                  duration: const Duration(milliseconds: 220),
                                  child: SizedBox(
                                    height:
                                        (full -
                                                top -
                                                78 -
                                                44.0 * title.split('\n').length)
                                            .clamp(24.0, 300.0),
                                  ),
                                ),
                              Text(
                                subtitle,
                                style: text.bodyLarge?.copyWith(
                                  color: colors.secondaryText,
                                ),
                              ),
                              const SizedBox(height: 18),
                              child,
                            ],
                          ),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            );
          },
        ),
      ),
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
  Widget build(BuildContext context) => TripSegmentedControl<bool>(
    selected: loginSelected,
    segments: const [
      TripSegment(value: true, label: 'Login'),
      TripSegment(value: false, label: 'Register'),
    ],
    onSelected: (login) {
      if (login != loginSelected) onSwitch();
    },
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
  Widget build(BuildContext context) => FilledButton(
    onPressed: loading ? null : onPressed,
    child: loading ? const TripSpinner(size: 22) : Text(label),
  );
}

class AuthSocialOptions extends StatelessWidget {
  const AuthSocialOptions({super.key, required this.label});

  final String label;

  /// Builds the Google and Facebook options, one above the other when the
  /// screen is narrow or the text is large.
  @override
  Widget build(BuildContext context) {
    const google = _SocialOption(label: 'Google', icon: 'google');
    const facebook = _SocialOption(label: 'Facebook', icon: 'facebook');
    final stacked =
        MediaQuery.sizeOf(context).width < 340 ||
        MediaQuery.textScalerOf(context).scale(1) > 1.4;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          label,
          textAlign: TextAlign.center,
          style: Theme.of(context).textTheme.bodySmall,
        ),
        const SizedBox(height: 14),
        if (stacked) ...[
          google,
          const SizedBox(height: 10),
          facebook,
        ] else
          const Row(
            children: [
              Expanded(child: google),
              SizedBox(width: 10),
              Expanded(child: facebook),
            ],
          ),
      ],
    );
  }
}

class _SocialOption extends StatelessWidget {
  const _SocialOption({required this.label, required this.icon});

  final String label;
  final String icon;

  /// Builds one option, which grows with the text size so its label is
  /// not cut off.
  @override
  Widget build(BuildContext context) => Container(
    constraints: const BoxConstraints(minHeight: 48),
    padding: const EdgeInsets.symmetric(horizontal: 16),
    decoration: BoxDecoration(
      color: TripColors.of(context).surface2,
      borderRadius: AppRadii.pillAll,
    ),
    child: Row(
      mainAxisAlignment: MainAxisAlignment.center,
      children: [
        SvgPicture.asset(
          'lib/assets/images/startup/icons8-$icon.svg',
          width: 19,
          height: 19,
        ),
        const SizedBox(width: 10),
        Flexible(
          child: Text(
            label,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: Theme.of(context).textTheme.titleSmall,
          ),
        ),
      ],
    ),
  );
}
