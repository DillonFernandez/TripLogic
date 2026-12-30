// Shows the welcome screen for signed-out travellers.

import 'dart:async';

import 'package:flutter/gestures.dart' show DragStartBehavior;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:trip_logic/pages/start/login.dart';
import 'package:trip_logic/pages/start/terms_privacy.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/theme/trip_photos.dart';
import 'package:trip_logic/widgets/auth_shell.dart' show noTransitionRoute;
import 'package:trip_logic/widgets/trip_dialog.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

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
      noTransitionRoute<bool>(
        TermsPrivacyPage(initialDocument: initialDocument),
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
        builder: (dialogContext) => TripDialog(
          photo: Theme.of(dialogContext).brightness == Brightness.dark
              ? TripPhoto.lighthouseDusk
              : TripPhoto.lighthouse,
          alignment: const Alignment(0, .7),
          icon: TripIcons.shield,
          title: 'Accept Terms & Privacy first',
          message:
              'Please review and accept the Terms & Privacy information before continuing.',
          actionLabel: 'Review now',
          onAction: () {
            Navigator.pop(dialogContext);
            unawaited(_openLegalPage(initialDocument: 'terms'));
          },
        ),
      ),
    );
  }

  /// Continues to the sign-in page, but only after the terms were accepted. It
  /// ends when the traveller comes back.
  Future<void> _handleExplore() async {
    if (!_hasAcceptedLegal.value) {
      _showTermsRequiredDialog();
      return;
    }

    await Navigator.push<void>(
      context,
      noTransitionRoute<void>(const LoginPage()),
    );
  }

  /// Releases the notifier.
  @override
  void dispose() {
    _hasAcceptedLegal.dispose();
    super.dispose();
  }

  /// Builds the headline over the photo and the panel with the slider. The
  /// page scrolls when the text is too large for the screen.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);

    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: AppTheme.overlayStyle(context),
      child: Scaffold(
        body: Stack(
          fit: StackFit.expand,
          children: [
            // The top of the photo fades into the sky, which leaves a calm area
            // for the headline.
            const TripSkyPhoto(TripPhoto.bridgeTall, sky: Color(0xFFD9E3EC)),
            SafeArea(
              child: LayoutBuilder(
                builder: (_, constraints) => SingleChildScrollView(
                  child: ConstrainedBox(
                    constraints: BoxConstraints(
                      minHeight: constraints.maxHeight,
                    ),
                    child: Column(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Padding(
                          padding: const EdgeInsets.fromLTRB(26, 16, 26, 40),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [
                              Row(
                                children: [
                                  const TripBrandMark(size: 30),
                                  const SizedBox(width: 10),
                                  Text('Trip Logic', style: text.titleSmall),
                                ],
                              ),
                              const SizedBox(height: 26),
                              Semantics(
                                header: true,
                                child: Text(
                                  'Trips built\naround you.',
                                  style: text.displayLarge,
                                ),
                              ),
                            ],
                          ),
                        ),
                        ConstrainedBox(
                          constraints: const BoxConstraints(maxWidth: 480),
                          child: Container(
                            margin: const EdgeInsets.fromLTRB(12, 0, 12, 8),
                            padding: const EdgeInsets.fromLTRB(24, 22, 24, 18),
                            decoration: BoxDecoration(
                              color: colors.background,
                              borderRadius: const BorderRadius.all(
                                Radius.circular(30),
                              ),
                            ),
                            child: _SplashPanel(
                              acceptedLegal: _hasAcceptedLegal,
                              onExplore: _handleExplore,
                              onOpenTerms: () =>
                                  _openLegalPage(initialDocument: 'terms'),
                              onOpenPrivacy: () =>
                                  _openLegalPage(initialDocument: 'privacy'),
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

class _SplashPanel extends StatelessWidget {
  const _SplashPanel({
    required this.acceptedLegal,
    required this.onExplore,
    required this.onOpenTerms,
    required this.onOpenPrivacy,
  });

  final ValueNotifier<bool> acceptedLegal;
  final Future<void> Function() onExplore;
  final VoidCallback onOpenTerms;
  final VoidCallback onOpenPrivacy;

  /// Builds the short introduction, the slider and the note about the terms.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('Explore more. Plan less.', style: text.headlineSmall),
        const SizedBox(height: 6),
        Text(
          'Personalized places, routes and plans, made for the way you travel.',
          style: text.bodyMedium?.copyWith(
            color: TripColors.of(context).secondaryText,
          ),
        ),
        const SizedBox(height: 18),
        ValueListenableBuilder<bool>(
          valueListenable: acceptedLegal,
          builder: (_, hasAcceptedLegal, _) => Column(
            children: [
              _SlideToExplore(
                onCompleted: onExplore,
                resetSignal: hasAcceptedLegal,
              ),
              const SizedBox(height: 12),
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
    final style = Theme.of(context).textTheme.bodySmall?.copyWith(height: 1.5);
    final linkStyle = style?.copyWith(
      color: TripColors.of(context).link,
      fontWeight: FontWeight.w600,
    );

    /// Builds a link inside the note that screen readers announce as a link.
    Widget link(String label, VoidCallback onTap) => Semantics(
      link: true,
      button: true,
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 2),
          child: Text(
            label,
            style: linkStyle,
            textScaler: TextScaler.noScaling,
          ),
        ),
      ),
    );

    return Text.rich(
      TextSpan(
        style: style,
        children: [
          if (hasAcceptedLegal)
            const WidgetSpan(
              alignment: PlaceholderAlignment.middle,
              child: Padding(
                padding: EdgeInsets.only(right: 6),
                child: TripStatusMark(AppStatus.success, size: 15),
              ),
            ),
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
            text: hasAcceptedLegal ? ' at any time.' : ' before continuing.',
          ),
        ],
      ),
      textAlign: TextAlign.center,
    );
  }
}

class _SlideToExplore extends StatefulWidget {
  const _SlideToExplore({required this.onCompleted, this.resetSignal = false});

  final Future<void> Function() onCompleted;
  final bool resetSignal;

  /// Creates the state that holds the position of the slider.
  @override
  State<_SlideToExplore> createState() => _SlideToExploreState();
}

class _SlideToExploreState extends State<_SlideToExplore> {
  static const _height = 60.0;
  static const _thumbSize = 50.0;
  static const _padding = 5.0;

  double _dragPosition = 0;
  bool _isDragging = false;
  bool _isCompleted = false;

  /// Moves the handle back to the start once the terms are accepted, so the
  /// traveller can slide again.
  @override
  void didUpdateWidget(covariant _SlideToExplore oldWidget) {
    super.didUpdateWidget(oldWidget);

    if (widget.resetSignal && !oldWidget.resetSignal) _reset();
  }

  /// Puts the handle back at the start.
  void _reset() {
    _dragPosition = 0;
    _isDragging = false;
    _isCompleted = false;
  }

  /// Continues, and puts the handle back when the traveller returns to
  /// this page.
  Future<void> _continue() async {
    if (!mounted) return;
    await widget.onCompleted();
    if (mounted && _isCompleted) setState(_reset);
  }

  /// Continues without a drag, for screen readers, switches and keyboards. A
  /// second activation is ignored once the next page or message is on top.
  void _activate() {
    if (_isCompleted || ModalRoute.of(context)?.isCurrent == false) return;
    unawaited(HapticFeedback.mediumImpact());
    unawaited(_continue());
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
      Future<void>.delayed(const Duration(milliseconds: 280), _continue),
    );
  }

  /// Builds the slider, whose text fades as the handle passes over it. Screen
  /// readers, switches and keyboards use it as a button.
  @override
  Widget build(BuildContext context) {
    final colors = TripColors.of(context);
    final label = Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Text('Slide to explore', style: Theme.of(context).textTheme.titleSmall),
        const SizedBox(width: 10),
        Icon(TripIcons.slide, size: 17, color: colors.secondaryText),
      ],
    );

    return FocusableActionDetector(
      actions: {
        ActivateIntent: CallbackAction<ActivateIntent>(
          onInvoke: (_) => _activate(),
        ),
      },
      child: Semantics(
        button: true,
        label: 'Slide to explore',
        hint: 'Drag the circular handle to the right',
        value: _isCompleted ? 'Completed' : 'Not completed',
        onTap: _activate,
        excludeSemantics: true,
        child: LayoutBuilder(
          builder: (_, constraints) {
            final maxDrag = (constraints.maxWidth - _thumbSize - (_padding * 2))
                .clamp(0.0, double.infinity)
                .toDouble();

            return RepaintBoundary(
              child: Container(
                height: _height,
                clipBehavior: Clip.antiAlias,
                decoration: BoxDecoration(
                  color: colors.surface2,
                  borderRadius: AppRadii.pillAll,
                ),
                child: TweenAnimationBuilder<double>(
                  tween: Tween<double>(end: _dragPosition),
                  duration: _isDragging
                      ? Duration.zero
                      : const Duration(milliseconds: 300),
                  curve: Curves.easeOutCubic,
                  child: GestureDetector(
                    behavior: HitTestBehavior.opaque,
                    dragStartBehavior: DragStartBehavior.down,
                    onHorizontalDragStart: _startDragging,
                    onHorizontalDragUpdate: (details) =>
                        _updateDragging(details, maxDrag),
                    onHorizontalDragEnd: (_) => _finishDragging(maxDrag),
                    onHorizontalDragCancel: () => _finishDragging(maxDrag),
                    child: Container(
                      width: _thumbSize,
                      height: _thumbSize,
                      decoration: const BoxDecoration(
                        shape: BoxShape.circle,
                        color: AppColors.primary,
                      ),
                      child: Icon(
                        _isCompleted ? TripIcons.check : TripIcons.forward,
                        size: 21,
                        color: AppColors.white,
                      ),
                    ),
                  ),
                  builder: (_, animatedDrag, thumb) {
                    final progress = maxDrag == 0
                        ? 0.0
                        : (animatedDrag / maxDrag).clamp(0.0, 1.0).toDouble();
                    final textOpacity = (1 - (progress - .1) / .18)
                        .clamp(0.0, 1.0)
                        .toDouble();

                    return Stack(
                      alignment: Alignment.centerLeft,
                      children: [
                        Positioned(
                          left: 0,
                          top: 0,
                          bottom: 0,
                          width: progress == 0
                              ? 0
                              : _thumbSize + (_padding * 2) + animatedDrag,
                          child: DecoratedBox(
                            decoration: BoxDecoration(
                              color: AppColors.secondary.withValues(alpha: .55),
                              borderRadius: AppRadii.pillAll,
                            ),
                          ),
                        ),
                        Positioned.fill(
                          child: IgnorePointer(
                            child: RepaintBoundary(
                              child: CustomPaint(
                                painter: _TravelIconsPainter(
                                  thumbCenter:
                                      _padding +
                                      animatedDrag +
                                      (_thumbSize / 2),
                                  color: colors.text,
                                ),
                              ),
                            ),
                          ),
                        ),
                        Positioned.fill(
                          left: _thumbSize,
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
            );
          },
        ),
      ),
    );
  }
}

class _TravelIconsPainter extends CustomPainter {
  const _TravelIconsPainter({required this.thumbCenter, required this.color});

  final double thumbCenter;
  final Color color;

  static const _icons = <IconData>[
    TripIcons.train,
    TripIcons.lotus,
    TripIcons.umbrella,
    TripIcons.food,
    TripIcons.bed,
  ];

  /// Draws the travel icons behind the handle. Each one appears as the
  /// handle passes it.
  @override
  void paint(Canvas canvas, Size size) {
    final startX = size.width * .105;
    final spacing = (size.width * .69 - startX) / (_icons.length - 1);

    for (final (index, icon) in _icons.indexed) {
      final x = startX + spacing * index;
      final reveal = ((thumbCenter - x - 30) / 34).clamp(0.0, 1.0).toDouble();
      if (reveal <= 0) continue;

      final eased = Curves.easeOutCubic.transform(reveal);
      final painter = TextPainter(
        textDirection: TextDirection.ltr,
        text: TextSpan(
          text: String.fromCharCode(icon.codePoint),
          style: TextStyle(
            fontFamily: icon.fontFamily,
            fontSize: 21,
            color: color.withValues(alpha: eased),
          ),
        ),
      )..layout();
      canvas
        ..save()
        ..translate(x, size.height / 2 + (1 - eased) * 8)
        ..scale(.6 + eased * .4);
      painter
        ..paint(canvas, Offset(-painter.width / 2, -painter.height / 2))
        ..dispose();
      canvas.restore();
    }
  }

  /// Draws again only when the handle or the colour has changed.
  @override
  bool shouldRepaint(covariant _TravelIconsPainter oldDelegate) =>
      oldDelegate.thumbCenter != thumbCenter || oldDelegate.color != color;
}
