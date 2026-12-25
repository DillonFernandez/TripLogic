// Shows the welcome screen for signed-out travellers.

import 'dart:async';
import 'dart:ui' show ImageFilter;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:trip_logic/pages/start/login.dart';
import 'package:trip_logic/pages/start/terms_privacy.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/widgets/startup_background.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

/// Opens a page without a transition, because both pages show the same photo.
PageRoute<T> _fadeRoute<T>(Widget page) => PageRouteBuilder<T>(
  pageBuilder: (_, _, _) => page,
  transitionDuration: Duration.zero,
  reverseTransitionDuration: Duration.zero,
);

class SplashIntroPage extends StatefulWidget {
  const SplashIntroPage({super.key});

  /// Creates the state that remembers whether the terms were accepted.
  @override
  State<SplashIntroPage> createState() => _SplashIntroPageState();
}

class _SplashIntroPageState extends State<SplashIntroPage> {
  final _hasAcceptedLegal = ValueNotifier(false);

  /// Opens the terms or the privacy policy and keeps the traveller's answer.
  Future<void> _openLegalPage({required String initialDocument}) async {
    final accepted = await Navigator.push<bool>(
      context,
      _fadeRoute<bool>(
        TermsPrivacyPage(
          initialDocument: initialDocument,
          onAgree: () => Navigator.pop(context, true),
          onDecline: () => Navigator.pop(context, false),
        ),
      ),
    );

    if (mounted) {
      _hasAcceptedLegal.value = accepted == true;
    }
  }

  /// Explains that the terms must be accepted first and offers to open them.
  void _showTermsRequiredDialog() {
    unawaited(
      showDialog<void>(
        context: context,
        builder: (dialogContext) {
          final theme = Theme.of(dialogContext);

          return AlertDialog(
            titlePadding: const EdgeInsets.fromLTRB(24, 24, 24, 0),
            contentPadding: const EdgeInsets.fromLTRB(24, 16, 24, 8),
            actionsPadding: const EdgeInsets.fromLTRB(18, 8, 18, 18),
            title: const TripDialogHeader(
              icon: Icons.gpp_good_outlined,
              title: 'Accept Terms & Privacy first',
            ),
            content: Text(
              'Please review and accept the Terms & Privacy information before continuing.',
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(dialogContext),
                child: const Text('Cancel'),
              ),
              FilledButton(
                onPressed: () {
                  Navigator.pop(dialogContext);
                  unawaited(_openLegalPage(initialDocument: 'terms'));
                },
                child: const Text('Review now'),
              ),
            ],
          );
        },
      ),
    );
  }

  /// Continues to the sign-in page, but only after the terms were accepted.
  void _handleExplore() {
    if (!_hasAcceptedLegal.value) {
      _showTermsRequiredDialog();
      return;
    }

    unawaited(
      Navigator.push<void>(context, _fadeRoute<void>(const LoginPage())),
    );
  }

  /// Releases the notifier.
  @override
  void dispose() {
    _hasAcceptedLegal.dispose();
    super.dispose();
  }

  /// Builds the welcome screen over the photo. It scrolls when the text is too
  /// large for the screen.
  @override
  Widget build(BuildContext context) {
    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: const SystemUiOverlayStyle(
        statusBarColor: AppColors.transparent,
        statusBarBrightness: Brightness.dark,
        statusBarIconBrightness: Brightness.light,
        systemNavigationBarColor: AppColors.forestInk,
        systemNavigationBarIconBrightness: Brightness.light,
        systemNavigationBarDividerColor: AppColors.transparent,
        systemStatusBarContrastEnforced: false,
        systemNavigationBarContrastEnforced: false,
      ),
      child: Scaffold(
        backgroundColor: AppColors.forestInk,
        body: Stack(
          fit: StackFit.expand,
          children: [
            const StartupBackground(
              alignment: Alignment(0, 0.1),
              overlayStrength: 1.05,
            ),
            SafeArea(
              child: LayoutBuilder(
                builder: (_, constraints) => SingleChildScrollView(
                  padding: const EdgeInsets.fromLTRB(22, 14, 22, 18),
                  child: ConstrainedBox(
                    constraints: BoxConstraints(
                      minHeight: (constraints.maxHeight - 32).clamp(
                        0.0,
                        double.infinity,
                      ),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        const Align(
                          alignment: Alignment.centerLeft,
                          child: TripBrandBadge(
                            label: 'TRIP LOGIC',
                            semanticsLabel: 'Trip Logic',
                          ),
                        ),
                        Padding(
                          padding: const EdgeInsets.only(top: 40),
                          child: Center(
                            child: ConstrainedBox(
                              constraints: const BoxConstraints(maxWidth: 460),
                              child: _SplashContent(
                                acceptedLegal: _hasAcceptedLegal,
                                onExplore: _handleExplore,
                                onOpenTerms: () =>
                                    _openLegalPage(initialDocument: 'terms'),
                                onOpenPrivacy: () =>
                                    _openLegalPage(initialDocument: 'privacy'),
                              ),
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _SplashContent extends StatelessWidget {
  const _SplashContent({
    required this.acceptedLegal,
    required this.onExplore,
    required this.onOpenTerms,
    required this.onOpenPrivacy,
  });

  final ValueNotifier<bool> acceptedLegal;
  final VoidCallback onExplore;
  final VoidCallback onOpenTerms;
  final VoidCallback onOpenPrivacy;

  /// Builds the headline, the slider and the note about the terms.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        TripGlassPill(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Icon(
                Icons.near_me_rounded,
                size: 15,
                color: AppColors.brandTint,
              ),
              const SizedBox(width: 7),
              Text(
                'PERSONALIZED TRAVEL',
                style: theme.textTheme.labelSmall?.copyWith(
                  color: AppColors.white,
                  fontWeight: FontWeight.w800,
                  letterSpacing: 0.9,
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: 18),
        TripAccentHeadline(
          lead: 'Trips built\n',
          accent: 'around you.',
          maxLines: 2,
          style: theme.textTheme.displayMedium?.copyWith(
            color: AppColors.white,
            fontSize: 46,
          ),
        ),
        const SizedBox(height: 16),
        Text(
          'Explore more. Plan less.',
          style: theme.textTheme.headlineSmall?.copyWith(
            color: AppColors.white,
          ),
        ),
        const SizedBox(height: 8),
        Text(
          'Personalized places, routes and plans, made for the way you travel.',
          style: theme.textTheme.bodyMedium?.copyWith(
            color: AppColors.white.withValues(alpha: .84),
          ),
        ),
        const SizedBox(height: 30),
        ValueListenableBuilder<bool>(
          valueListenable: acceptedLegal,
          builder: (_, hasAcceptedLegal, _) => Column(
            children: [
              _SlideToExplore(
                onCompleted: onExplore,
                resetSignal: hasAcceptedLegal,
              ),
              const SizedBox(height: 16),
              _LegalNotice(
                hasAcceptedLegal: hasAcceptedLegal,
                onOpenTerms: onOpenTerms,
                onOpenPrivacy: onOpenPrivacy,
              ),
            ],
          ),
        ),
      ],
    );
  }
}

class _LegalNotice extends StatelessWidget {
  const _LegalNotice({
    required this.hasAcceptedLegal,
    required this.onOpenTerms,
    required this.onOpenPrivacy,
  });

  final bool hasAcceptedLegal;
  final VoidCallback onOpenTerms;
  final VoidCallback onOpenPrivacy;

  /// Builds the note about the terms, which changes once they are accepted.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    final linkStyle = theme.textTheme.bodySmall?.copyWith(
      color: AppColors.brandTint,
      decoration: TextDecoration.underline,
      decorationColor: AppColors.brandTint,
      fontWeight: FontWeight.w700,
      height: 1.45,
    );

    /// Builds a link inside the note that screen readers announce as a link.
    Widget link(String label, VoidCallback onTap) => Semantics(
      link: true,
      button: true,
      child: GestureDetector(
        onTap: onTap,
        child: Text(label, style: linkStyle),
      ),
    );

    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(
          padding: const EdgeInsets.only(top: 1),
          child: Icon(
            hasAcceptedLegal ? Icons.verified_rounded : Icons.shield_outlined,
            size: 18,
            color: AppColors.brandTint,
          ),
        ),
        const SizedBox(width: 9),
        Expanded(
          child: Text.rich(
            TextSpan(
              style: theme.textTheme.bodySmall?.copyWith(
                color: AppColors.white.withValues(alpha: .82),
                fontSize: 12,
                height: 1.45,
              ),
              children: [
                TextSpan(
                  text: hasAcceptedLegal
                      ? 'Accepted. You can review the '
                      : 'Please read the ',
                ),
                WidgetSpan(
                  alignment: PlaceholderAlignment.middle,
                  child: link('Terms & Conditions', onOpenTerms),
                ),
                const TextSpan(text: ' and '),
                WidgetSpan(
                  alignment: PlaceholderAlignment.middle,
                  child: link('Privacy Policy', onOpenPrivacy),
                ),
                TextSpan(
                  text: hasAcceptedLegal
                      ? ' at any time.'
                      : ' before continuing.',
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}

class _SlideToExplore extends StatefulWidget {
  const _SlideToExplore({required this.onCompleted, this.resetSignal = false});

  final VoidCallback onCompleted;
  final bool resetSignal;

  /// Creates the state that holds the position of the slider.
  @override
  State<_SlideToExplore> createState() => _SlideToExploreState();
}

class _SlideToExploreState extends State<_SlideToExplore> {
  static const _height = 64.0;
  static const _thumbSize = 54.0;
  static const _padding = 5.0;
  static const _borderRadius = BorderRadius.all(Radius.circular(32));

  double _dragPosition = 0;
  bool _isDragging = false;
  bool _isCompleted = false;

  /// Moves the handle back to the start once the terms are accepted, so the
  /// traveller can slide again.
  @override
  void didUpdateWidget(covariant _SlideToExplore oldWidget) {
    super.didUpdateWidget(oldWidget);

    if (widget.resetSignal && !oldWidget.resetSignal) {
      _dragPosition = 0;
      _isDragging = false;
      _isCompleted = false;
    }
  }

  /// Starts the drag with a light vibration.
  void _startDragging(DragStartDetails _) {
    if (_isCompleted) {
      return;
    }

    setState(() => _isDragging = true);
    unawaited(HapticFeedback.selectionClick());
  }

  /// Moves the handle with the finger and keeps it inside the track.
  void _updateDragging(DragUpdateDetails details, double maxDrag) {
    if (_isCompleted) {
      return;
    }

    final dragPosition = (_dragPosition + details.delta.dx)
        .clamp(0.0, maxDrag)
        .toDouble();

    if (dragPosition != _dragPosition) {
      setState(() => _dragPosition = dragPosition);
    }
  }

  /// Accepts the slide after 72% of the track, so it need not reach the very
  /// end. The handle stays there only when the terms are accepted, and a short
  /// pause lets the animation finish first.
  void _finishDragging(double maxDrag) {
    if (_isCompleted) {
      return;
    }

    final completed = _dragPosition >= maxDrag * 0.72;
    final shouldStayCompleted = completed && widget.resetSignal;

    setState(() {
      _isDragging = false;
      _dragPosition = shouldStayCompleted ? maxDrag : 0;
      _isCompleted = shouldStayCompleted;
    });

    if (!completed) {
      unawaited(HapticFeedback.selectionClick());
      return;
    }

    unawaited(HapticFeedback.mediumImpact());
    unawaited(
      Future<void>.delayed(const Duration(milliseconds: 280), () {
        if (mounted) {
          widget.onCompleted();
        }
      }),
    );
  }

  /// Builds the slider, whose text fades as the handle passes over it.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final label = Transform.translate(
      offset: const Offset(9, 0),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(
            'Slide to explore',
            style: theme.textTheme.titleMedium?.copyWith(
              color: AppColors.white,
              letterSpacing: 0.15,
            ),
          ),
          const SizedBox(width: 8),
          Icon(
            Icons.keyboard_double_arrow_right_rounded,
            size: 20,
            color: AppColors.white.withValues(alpha: .6),
          ),
        ],
      ),
    );

    return Semantics(
      label: 'Slide to explore',
      hint: 'Drag the circular handle to the right',
      value: _isCompleted ? 'Completed' : 'Not completed',
      child: LayoutBuilder(
        builder: (_, constraints) {
          final maxDrag = (constraints.maxWidth - _thumbSize - (_padding * 2))
              .clamp(0.0, double.infinity)
              .toDouble();

          return RepaintBoundary(
            child: SizedBox(
              height: _height,
              child: ClipRRect(
                borderRadius: _borderRadius,
                child: BackdropFilter(
                  filter: ImageFilter.blur(sigmaX: 16, sigmaY: 16),
                  child: DecoratedBox(
                    decoration: BoxDecoration(
                      color: AppColors.white.withValues(alpha: .14),
                      borderRadius: _borderRadius,
                      border: Border.all(
                        color: AppColors.white.withValues(alpha: .24),
                      ),
                    ),
                    child: TweenAnimationBuilder<double>(
                      tween: Tween<double>(end: _dragPosition),
                      duration: _isDragging
                          ? Duration.zero
                          : const Duration(milliseconds: 300),
                      curve: Curves.easeOutCubic,
                      child: GestureDetector(
                        behavior: HitTestBehavior.opaque,
                        onHorizontalDragStart: _startDragging,
                        onHorizontalDragUpdate: (details) =>
                            _updateDragging(details, maxDrag),
                        onHorizontalDragEnd: (_) => _finishDragging(maxDrag),
                        onHorizontalDragCancel: () => _finishDragging(maxDrag),
                        child: Container(
                          width: _thumbSize,
                          height: _thumbSize,
                          decoration: BoxDecoration(
                            shape: BoxShape.circle,
                            color: _isDragging
                                ? AppColors.primaryVariant
                                : AppTheme.accent,
                            boxShadow: [
                              BoxShadow(
                                color: AppColors.brandTint.withValues(alpha: 0.35),
                                blurRadius: 18,
                                offset: const Offset(0, 6),
                              ),
                            ],
                          ),
                          child: Icon(
                            _isCompleted
                                ? Icons.check_rounded
                                : Icons.arrow_forward_rounded,
                            size: 24,
                            color: AppTheme.onAccent,
                          ),
                        ),
                      ),
                      builder: (_, animatedDrag, thumb) {
                        final progress = maxDrag == 0
                            ? 0.0
                            : (animatedDrag / maxDrag)
                                  .clamp(0.0, 1.0)
                                  .toDouble();
                        final thumbCenter =
                            _padding + animatedDrag + (_thumbSize / 2);
                        final textOpacity = progress <= 0.16
                            ? 1.0
                            : (1 - ((progress - 0.16) / 0.14))
                                  .clamp(0.0, 1.0)
                                  .toDouble();

                        return Stack(
                          alignment: Alignment.centerLeft,
                          children: [
                            Positioned(
                              left: 0,
                              top: 0,
                              bottom: 0,
                              width:
                                  _thumbSize + (_padding * 2) + animatedDrag,
                              child: DecoratedBox(
                                decoration: BoxDecoration(
                                  borderRadius: _borderRadius,
                                  gradient: LinearGradient(
                                    colors: [
                                      AppColors.brandTint.withValues(alpha: 0.10),
                                      AppColors.brandTint.withValues(
                                        alpha: 0.16 + progress * 0.16,
                                      ),
                                    ],
                                  ),
                                ),
                              ),
                            ),
                            Positioned.fill(
                              child: IgnorePointer(
                                child: RepaintBoundary(
                                  child: CustomPaint(
                                    painter: _TravelIconsPainter(
                                      thumbCenter: thumbCenter,
                                      color: AppColors.brandTint,
                                    ),
                                  ),
                                ),
                              ),
                            ),
                            Positioned.fill(
                              child: IgnorePointer(
                                child: Center(
                                  child: Opacity(
                                    opacity: _isCompleted ? 0 : textOpacity,
                                    child: label,
                                  ),
                                ),
                              ),
                            ),
                            Positioned(
                              left: _padding + animatedDrag,
                              top: _padding,
                              child: thumb!,
                            ),
                          ],
                        );
                      },
                    ),
                  ),
                ),
              ),
            ),
          );
        },
      ),
    );
  }
}

class _TravelIconsPainter extends CustomPainter {
  const _TravelIconsPainter({required this.thumbCenter, required this.color});

  final double thumbCenter;
  final Color color;

  static const _icons = <IconData>[
    Icons.location_on_rounded,
    Icons.travel_explore_rounded,
    Icons.hotel_rounded,
    Icons.restaurant_rounded,
    Icons.route_rounded,
    Icons.map_rounded,
  ];

  /// Draws the travel icons behind the handle. Each one grows and rises as the
  /// handle passes it.
  @override
  void paint(Canvas canvas, Size size) {
    final startX = size.width * 0.15;
    final endX = size.width * 0.75;
    final spacing = (endX - startX) / (_icons.length - 1);
    final centerY = size.height / 2;
    TextPainter? painter;

    for (var index = 0; index < _icons.length; index++) {
      final x = startX + spacing * index;
      final reveal = ((thumbCenter - x - 26) / 34).clamp(0.0, 1.0).toDouble();

      if (reveal <= 0) {
        continue;
      }

      final easedReveal = Curves.easeOutCubic.transform(reveal);
      final scale = 0.38 + easedReveal * 0.58;
      final rise = (1 - easedReveal) * 10;
      final drift = (1 - reveal) * 6;
      final opacity = (0.12 + easedReveal * 0.88).clamp(0.0, 1.0).toDouble();
      final icon = _icons[index];
      final iconPainter = painter ??= TextPainter(
        textDirection: TextDirection.ltr,
      );
      iconPainter
        ..text = TextSpan(
          text: String.fromCharCode(icon.codePoint),
          style: TextStyle(
            fontFamily: icon.fontFamily,
            package: icon.fontPackage,
            fontSize: 17,
            color: color.withValues(alpha: opacity * 0.92),
          ),
        )
        ..layout();

      canvas
        ..save()
        ..translate(x + drift, centerY + rise)
        ..scale(scale);
      iconPainter.paint(
        canvas,
        Offset(-iconPainter.width / 2, -iconPainter.height / 2),
      );
      canvas.restore();
    }

    painter?.dispose();
  }

  /// Draws again only when the handle or the colour has changed.
  @override
  bool shouldRepaint(covariant _TravelIconsPainter oldDelegate) =>
      oldDelegate.thumbCenter != thumbCenter || oldDelegate.color != color;
}
