// Provides the shared buttons, cards, fields and labels used across the app.

import 'dart:ui' show ImageFilter;

import 'package:flutter/material.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/theme/trip_photos.dart';

const String tripAppIconAsset = 'lib/assets/images/startup/app_icon.png';

/// Shows one of the bundled photos, darker in the dark theme. Screen readers
/// skip it, because it only decorates.
class TripPhotoView extends StatelessWidget {
  const TripPhotoView(
    this.photo, {
    super.key,
    this.alignment = Alignment.center,
    this.shade = true,
  });

  final TripPhoto photo;
  final Alignment alignment;
  final bool shade;

  /// Draws the photo no larger than the space it fills, which saves memory.
  @override
  Widget build(BuildContext context) {
    final ratio = MediaQuery.devicePixelRatioOf(context);
    return LayoutBuilder(
      builder: (context, constraints) => Image.asset(
        photo.asset,
        fit: BoxFit.cover,
        width: constraints.maxWidth,
        height: constraints.maxHeight,
        alignment: alignment,
        cacheWidth: constraints.maxWidth <= 200
            ? (constraints.maxWidth * ratio * 1.6).round().clamp(1, 1280)
            : null,
        excludeFromSemantics: true,
        gaplessPlayback: true,
        frameBuilder: (_, child, frame, synchronous) => synchronous
            ? child
            : AnimatedOpacity(
                opacity: frame == null ? 0 : 1,
                duration: const Duration(milliseconds: 220),
                child: child,
              ),
        color: shade && Theme.of(context).brightness == Brightness.dark
            ? TripColors.of(context).photoShade
            : null,
        colorBlendMode: BlendMode.srcATop,
      ),
    );
  }
}

/// A photo that stands on the bottom of its space below an open sky, which
/// leaves a calm area for a headline.
class TripSkyPhoto extends StatelessWidget {
  const TripSkyPhoto(
    this.photo, {
    super.key,
    required this.sky,
    this.horizon = .14,
    this.blend = .24,
    this.alignment = Alignment.topCenter,
  });

  final TripPhoto photo;
  final Color sky;

  /// Where the photo starts, as a share of the height.
  final double horizon;

  /// How much of the height the sky needs to turn into the photo.
  final double blend;
  final Alignment alignment;

  /// Builds the sky with the photo in front of it. The dark theme uses the
  /// same night sky everywhere.
  @override
  Widget build(BuildContext context) {
    final colour = Theme.of(context).brightness == Brightness.dark
        ? const Color(0xFF1B2038)
        : sky;
    return ColoredBox(
      color: colour,
      child: LayoutBuilder(
        builder: (context, constraints) => Stack(
          children: [
            Positioned.fill(
              top: constraints.maxHeight * horizon,
              child: TripPhotoView(photo, alignment: alignment),
            ),
            Positioned(
              left: 0,
              right: 0,
              top: constraints.maxHeight * horizon - 1,
              height: constraints.maxHeight * blend,
              child: DecoratedBox(
                decoration: BoxDecoration(
                  gradient: LinearGradient(
                    begin: Alignment.topCenter,
                    end: Alignment.bottomCenter,
                    stops: const [0, .45, 1],
                    colors: [
                      colour,
                      colour.withValues(alpha: .72),
                      colour.withValues(alpha: 0),
                    ],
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

/// Fades whatever is behind it into the page, from clear to the page colour.
class TripPhotoFade extends StatelessWidget {
  const TripPhotoFade({super.key, this.from = .5, this.veil = 0});

  final double from;

  /// How strongly the top is softened so that text on the photo is readable.
  final double veil;

  /// Builds the fade over the full size of the photo.
  @override
  Widget build(BuildContext context) {
    final page = TripColors.of(context).background;
    return IgnorePointer(
      child: DecoratedBox(
        decoration: BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            stops: [0, from * .75, from, from + (1 - from) * .55, 1],
            colors: [
              page.withValues(alpha: veil),
              page.withValues(alpha: veil * .45),
              page.withValues(alpha: .06),
              page.withValues(alpha: .62),
              page,
            ],
          ),
        ),
      ),
    );
  }
}

/// Darkens the lower part of a photo so that white text on it is readable.
class TripTextScrim extends StatelessWidget {
  const TripTextScrim({super.key});

  /// Builds the shade over the full size of the photo.
  @override
  Widget build(BuildContext context) => const IgnorePointer(
    child: DecoratedBox(
      decoration: BoxDecoration(
        gradient: LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          stops: [.15, .55, 1],
          colors: [Color(0x00000000), Color(0x66000000), Color(0xBF000000)],
        ),
      ),
    ),
  );
}

/// Keeps the phone's status bar readable while the page scrolls below it.
class TripStatusVeil extends StatefulWidget {
  const TripStatusVeil({super.key, required this.child});

  final Widget child;

  /// Creates the state that knows whether the page has been scrolled.
  @override
  State<TripStatusVeil> createState() => _TripStatusVeilState();
}

class _TripStatusVeilState extends State<TripStatusVeil> {
  /// How far the page scrolls before the photo at its top has passed.
  static const _from = 150;

  bool _scrolled = false;

  /// Notes when the page passes the point where the bar needs a background.
  bool _onScroll(ScrollNotification notice) {
    if (notice.depth != 0 || notice.metrics.axis != Axis.vertical) return false;
    final scrolled = notice.metrics.pixels > _from;
    if (scrolled != _scrolled) setState(() => _scrolled = scrolled);
    return false;
  }

  /// Builds the page with a strip behind the status bar.
  @override
  Widget build(BuildContext context) => NotificationListener(
    onNotification: _onScroll,
    child: Stack(
      children: [
        widget.child,
        Positioned(
          left: 0,
          right: 0,
          top: 0,
          height: MediaQuery.paddingOf(context).top,
          child: IgnorePointer(
            child: AnimatedOpacity(
              opacity: _scrolled ? .94 : 0,
              duration: const Duration(milliseconds: 160),
              child: ColoredBox(color: TripColors.of(context).background),
            ),
          ),
        ),
      ],
    ),
  );
}

enum TripCircleStyle { surface, glass }

class TripCircleButton extends StatelessWidget {
  const TripCircleButton({
    super.key,
    required this.icon,
    required this.tooltip,
    required this.onPressed,
    this.style = TripCircleStyle.surface,
    this.size = 44,
    this.iconSize = 21,
    this.child,
  });

  final IconData icon;
  final String tooltip;
  final VoidCallback? onPressed;
  final TripCircleStyle style;
  final double size;
  final double iconSize;

  final Widget? child;

  /// Builds a round icon button. The label also serves screen readers, and the
  /// touch area is never smaller than 48.
  @override
  Widget build(BuildContext context) {
    final colors = TripColors.of(context);
    final glass = style == TripCircleStyle.glass;
    final button = TripGlass(
      enabled: glass,
      shape: BoxShape.circle,
      child: Material(
        color: glass ? AppColors.transparent : colors.surface2,
        shape: const CircleBorder(),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: onPressed,
          customBorder: const CircleBorder(),
          child: SizedBox.square(
            dimension: size,
            child: Center(
              child: child ?? Icon(icon, size: iconSize, color: colors.text),
            ),
          ),
        ),
      ),
    );

    return Tooltip(
      message: tooltip,
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        excludeFromSemantics: true,
        onTap: onPressed,
        child: Padding(
          padding: EdgeInsets.all(size < 48 ? (48 - size) / 2 : 0),
          child: button,
        ),
      ),
    );
  }
}

/// A see-through surface for controls that lie on a photo.
class TripGlass extends StatelessWidget {
  const TripGlass({
    super.key,
    required this.child,
    this.shape = BoxShape.rectangle,
    this.enabled = true,
  });

  final Widget child;
  final BoxShape shape;
  final bool enabled;

  /// Blurs the photo behind the child. Without a photo it only shows the child.
  @override
  Widget build(BuildContext context) {
    if (!enabled) return child;
    final colors = TripColors.of(context);
    final circle = shape == BoxShape.circle;
    final surface = BackdropFilter(
      filter: ImageFilter.blur(sigmaX: 16, sigmaY: 16),
      child: DecoratedBox(
        decoration: BoxDecoration(
          color: colors.glass,
          shape: shape,
          borderRadius: circle ? null : AppRadii.pillAll,
          border: Border.all(color: colors.glassBorder),
        ),
        child: child,
      ),
    );
    return circle
        ? ClipOval(child: surface)
        : ClipRRect(borderRadius: AppRadii.pillAll, child: surface);
  }
}

class TripBrandMark extends StatelessWidget {
  const TripBrandMark({super.key, this.size = 40});

  final double size;

  /// Draws the app logo in a circle. Screen readers skip it, because the
  /// name is nearby.
  @override
  Widget build(BuildContext context) => ExcludeSemantics(
    child: Container(
      width: size,
      height: size,
      padding: EdgeInsets.all(size * .1),
      decoration: const BoxDecoration(
        color: AppColors.primary,
        shape: BoxShape.circle,
      ),
      child: Image.asset(
        tripAppIconAsset,
        fit: BoxFit.contain,
        filterQuality: FilterQuality.medium,
        cacheWidth: (size * MediaQuery.devicePixelRatioOf(context)).round(),
      ),
    ),
  );
}

/// The quiet style of buttons next to a main action, such as Cancel.
ButtonStyle tripQuietButton(
  BuildContext context, {
  bool onPopup = false,
  double height = 54,
}) {
  final colors = TripColors.of(context);
  return FilledButton.styleFrom(
    backgroundColor: onPopup ? colors.popupField : colors.surface2,
    foregroundColor: colors.text,
    disabledBackgroundColor: onPopup ? colors.popupField : colors.surface2,
    disabledForegroundColor: colors.secondaryText,
    minimumSize: Size(64, height),
  );
}

/// The style of buttons that delete something.
ButtonStyle tripDangerButton() => FilledButton.styleFrom(
  backgroundColor: AppColors.error,
  foregroundColor: AppColors.white,
);

class TripSpinner extends StatelessWidget {
  const TripSpinner({super.key, this.size = 20});

  final double size;

  /// Builds the small progress ring used in buttons and status cards.
  @override
  Widget build(BuildContext context) => SizedBox.square(
    dimension: size,
    child: CircularProgressIndicator(strokeWidth: size < 24 ? 2.2 : 2.6),
  );
}

/// The round or triangular mark of a message that something worked or failed.
class TripStatusMark extends StatelessWidget {
  const TripStatusMark(this.status, {super.key, this.size = 20});

  final AppStatus status;
  final double size;

  /// Draws the mark. The text next to it already says what happened.
  @override
  Widget build(BuildContext context) => ExcludeSemantics(
    child: CustomPaint(
      size: Size.square(size),
      painter: _StatusPainter(status),
    ),
  );
}

class _StatusPainter extends CustomPainter {
  const _StatusPainter(this.status);

  final AppStatus status;

  /// Draws a tick on green, or an exclamation mark on red or amber. The mark
  /// on amber is dark, because white would be hard to see.
  @override
  void paint(Canvas canvas, Size size) {
    final s = size.width;
    final fill = Paint()..color = status.color;
    final mark = Paint()
      ..color = status == AppStatus.warning ? AppColors.ink : AppColors.white
      ..style = PaintingStyle.stroke
      ..strokeWidth = s * .1
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round;

    if (status == AppStatus.warning) {
      final triangle = Path()
        ..moveTo(s * .5, s * .13)
        ..lineTo(s * .92, s * .86)
        ..lineTo(s * .08, s * .86)
        ..close();
      canvas
        ..drawPath(triangle, fill)
        ..drawPath(
          triangle,
          Paint()
            ..color = status.color
            ..style = PaintingStyle.stroke
            ..strokeWidth = s * .13
            ..strokeJoin = StrokeJoin.round,
        )
        ..drawLine(Offset(s * .5, s * .39), Offset(s * .5, s * .59), mark)
        ..drawLine(Offset(s * .5, s * .74), Offset(s * .5, s * .741), mark);
      return;
    }

    canvas.drawCircle(size.center(Offset.zero), s / 2, fill);
    if (status == AppStatus.success) {
      canvas.drawPath(
        Path()
          ..moveTo(s * .3, s * .52)
          ..lineTo(s * .44, s * .65)
          ..lineTo(s * .7, s * .37),
        mark,
      );
    } else {
      canvas
        ..drawLine(Offset(s * .5, s * .27), Offset(s * .5, s * .54), mark)
        ..drawLine(Offset(s * .5, s * .72), Offset(s * .5, s * .721), mark);
    }
  }

  /// Draws again only when the status has changed.
  @override
  bool shouldRepaint(_StatusPainter oldDelegate) =>
      oldDelegate.status != status;
}

/// A word such as "Error" or "Warning" behind the mark of its status.
class TripStatusLabel extends StatelessWidget {
  const TripStatusLabel(this.status, this.text, {super.key});

  final AppStatus status;
  final String text;

  /// Builds the label at the start of a message.
  @override
  Widget build(BuildContext context) => Row(
    mainAxisSize: MainAxisSize.min,
    children: [
      TripStatusMark(status, size: 17),
      const SizedBox(width: 9),
      Text(text, style: Theme.of(context).textTheme.titleSmall),
    ],
  );
}

/// The arrow of a row that opens something.
class TripChevron extends StatelessWidget {
  const TripChevron({super.key});

  /// Builds the arrow in the colour of quiet text.
  @override
  Widget build(BuildContext context) => Icon(
    TripIcons.chevronRight,
    size: 17,
    color: TripColors.of(context).secondaryText,
  );
}

/// The number of a stop or choice in a dark circle.
class TripNumberMark extends StatelessWidget {
  const TripNumberMark(this.number, {super.key});

  final String number;

  /// Builds the circle, which keeps its size when the text is enlarged.
  @override
  Widget build(BuildContext context) {
    final colors = TripColors.of(context);
    return Container(
      width: 26,
      height: 26,
      alignment: Alignment.center,
      decoration: BoxDecoration(color: colors.text, shape: BoxShape.circle),
      child: Text(
        number,
        textScaler: TextScaler.noScaling,
        style: Theme.of(context).textTheme.labelMedium?.copyWith(
          color: colors.background,
          fontWeight: FontWeight.w600,
          height: 1,
        ),
      ),
    );
  }
}

class TripCard extends StatelessWidget {
  const TripCard({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(18),
    this.color,
    this.onTap,
    this.radius = AppRadii.cardAll,
  });

  final Widget child;
  final EdgeInsetsGeometry padding;
  final Color? color;
  final VoidCallback? onTap;
  final BorderRadius radius;

  /// Builds the standard card. It reacts to taps only when an action is given.
  @override
  Widget build(BuildContext context) => Material(
    color: color ?? TripColors.of(context).surface1,
    borderRadius: radius,
    clipBehavior: Clip.antiAlias,
    child: InkWell(
      onTap: onTap,
      child: Padding(padding: padding, child: child),
    ),
  );
}

/// A photo with a title on it, used for chats and trip ideas.
class TripPhotoTile extends StatelessWidget {
  const TripPhotoTile({
    super.key,
    required this.photo,
    required this.title,
    required this.onTap,
    this.subtitle,
    this.width,
    this.selected = false,
  });

  final Widget photo;
  final String title;
  final String? subtitle;
  final double? width;
  final bool selected;
  final VoidCallback onTap;

  /// Builds the tile. The selected one has an outline and a tick.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final tile = ClipRRect(
      borderRadius: AppRadii.cardAll,
      child: Stack(
        fit: StackFit.expand,
        children: [
          photo,
          const TripTextScrim(),
          Padding(
            padding: const EdgeInsets.all(15),
            child: Column(
              mainAxisAlignment: MainAxisAlignment.end,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Flexible(
                  child: Text(
                    title,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: text.titleSmall?.copyWith(color: AppColors.white),
                  ),
                ),
                if (subtitle != null)
                  Text(
                    subtitle!,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: text.bodySmall?.copyWith(
                      color: AppColors.white,
                      height: 1.25,
                    ),
                  ),
              ],
            ),
          ),
          if (selected)
            const Positioned(
              top: 12,
              right: 12,
              child: CircleAvatar(
                radius: 12.5,
                backgroundColor: AppColors.primary,
                child: Icon(TripIcons.check, size: 14, color: AppColors.white),
              ),
            ),
          Material(
            color: AppColors.transparent,
            child: InkWell(onTap: onTap),
          ),
        ],
      ),
    );

    return Semantics(
      button: true,
      selected: selected,
      child: SizedBox(
        width: width,
        child: selected
            ? Stack(
                clipBehavior: Clip.none,
                fit: StackFit.expand,
                children: [
                  tile,
                  Positioned(
                    left: -4,
                    right: -4,
                    top: -4,
                    bottom: -4,
                    child: IgnorePointer(
                      child: DecoratedBox(
                        decoration: BoxDecoration(
                          borderRadius: const BorderRadius.all(
                            Radius.circular(26),
                          ),
                          border: Border.all(
                            color: TripColors.of(context).link,
                            width: 2,
                          ),
                        ),
                      ),
                    ),
                  ),
                ],
              )
            : tile,
      ),
    );
  }
}

class TripSectionTitle extends StatelessWidget {
  const TripSectionTitle(this.title, {super.key, this.subtitle});

  final String title;
  final String? subtitle;

  /// Builds a section title that screen readers announce as a heading.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Semantics(
          header: true,
          child: Text(title, style: text.titleLarge?.copyWith(fontSize: 21.5)),
        ),
        if (subtitle != null) ...[
          const SizedBox(height: 3),
          Text(subtitle!, style: text.bodySmall),
        ],
      ],
    );
  }
}

/// A line of text behind a small status mark, such as a form error.
class TripStatusLine extends StatelessWidget {
  const TripStatusLine(
    this.text, {
    super.key,
    this.status = AppStatus.error,
    this.markSize = 17,
  });

  final String text;
  final AppStatus status;
  final double markSize;

  /// Builds the line and lets screen readers announce it when it appears.
  @override
  Widget build(BuildContext context) => Semantics(
    liveRegion: true,
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(
          padding: const EdgeInsets.only(top: 1),
          child: TripStatusMark(status, size: markSize),
        ),
        const SizedBox(width: 10),
        Expanded(
          child: Text(text, style: Theme.of(context).textTheme.labelMedium),
        ),
      ],
    ),
  );
}

class TripSegment<T> {
  const TripSegment({required this.value, required this.label});

  final T value;
  final String label;
}

class TripSegmentedControl<T> extends StatelessWidget {
  const TripSegmentedControl({
    super.key,
    required this.segments,
    required this.selected,
    required this.onSelected,
  });

  final List<TripSegment<T>> segments;
  final T selected;
  final ValueChanged<T> onSelected;

  /// Builds the sliding switch between options. Taps on the selected segment
  /// are reported too, so the caller decides what they do.
  @override
  Widget build(BuildContext context) {
    final colors = TripColors.of(context);
    final count = segments.length;
    final selectedIndex = segments
        .indexWhere((segment) => segment.value == selected)
        .clamp(0, count - 1);
    final x = count == 1 ? 0.0 : -1 + 2 * selectedIndex / (count - 1);

    return ConstrainedBox(
      constraints: const BoxConstraints(minHeight: 48),
      child: DecoratedBox(
        decoration: BoxDecoration(
          color: colors.surface2,
          borderRadius: AppRadii.pillAll,
        ),
        child: Padding(
          padding: const EdgeInsets.all(4),
          child: Stack(
            alignment: Alignment.center,
            children: [
              Positioned.fill(
                child: AnimatedAlign(
                  duration: MediaQuery.disableAnimationsOf(context)
                      ? Duration.zero
                      : const Duration(milliseconds: 260),
                  curve: Curves.easeOutCubic,
                  alignment: Alignment(x, 0),
                  child: FractionallySizedBox(
                    widthFactor: 1 / count,
                    heightFactor: 1,
                    child: DecoratedBox(
                      decoration: BoxDecoration(
                        color: colors.selectedTab,
                        borderRadius: AppRadii.pillAll,
                        boxShadow: [
                          BoxShadow(
                            color: AppColors.black.withValues(alpha: .08),
                            blurRadius: 8,
                            offset: const Offset(0, 2),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
              Row(
                children: [
                  for (final segment in segments)
                    Expanded(
                      child: Semantics(
                        button: true,
                        selected: segment.value == selected,
                        label: segment.label,
                        onTap: () => onSelected(segment.value),
                        excludeSemantics: true,
                        child: InkWell(
                          customBorder: const StadiumBorder(),
                          onTap: () => onSelected(segment.value),
                          child: ConstrainedBox(
                            constraints: const BoxConstraints(minHeight: 40),
                            child: Center(
                              child: Text(
                                segment.label,
                                textAlign: TextAlign.center,
                                maxLines: 2,
                                style: Theme.of(context).textTheme.titleSmall
                                    ?.copyWith(
                                      fontWeight: segment.value == selected
                                          ? FontWeight.w600
                                          : FontWeight.w400,
                                      color: segment.value == selected
                                          ? colors.text
                                          : colors.secondaryText,
                                    ),
                              ),
                            ),
                          ),
                        ),
                      ),
                    ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// A round icon with a line of text for a page or list without content.
class TripEmptyState extends StatelessWidget {
  const TripEmptyState({super.key, required this.icon, required this.title});

  final IconData icon;
  final String title;

  /// Builds the icon above its text.
  @override
  Widget build(BuildContext context) {
    final colors = TripColors.of(context);
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Container(
          width: 88,
          height: 88,
          decoration: BoxDecoration(
            color: colors.messageTint,
            shape: BoxShape.circle,
          ),
          child: Icon(icon, size: 34, color: colors.link),
        ),
        const SizedBox(height: 18),
        ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 250),
          child: Text(
            title,
            textAlign: TextAlign.center,
            style: Theme.of(context).textTheme.titleMedium,
          ),
        ),
      ],
    );
  }
}

/// One grey placeholder that stands for content that is still loading.
class TripBone extends StatelessWidget {
  const TripBone({
    super.key,
    this.width,
    required this.height,
    this.radius = AppRadii.pillAll,
  });

  final double? width;
  final double height;
  final BorderRadius radius;

  /// Builds the placeholder in the colour of quiet surfaces.
  @override
  Widget build(BuildContext context) => Container(
    width: width,
    height: height,
    decoration: BoxDecoration(
      color: TripColors.of(context).surface2,
      borderRadius: radius,
    ),
  );
}

/// The message shown inside the side menu, which would cover a normal one.
class TripStatusBanner extends StatelessWidget {
  const TripStatusBanner({
    super.key,
    required this.message,
    required this.status,
  });

  final String message;
  final AppStatus status;

  /// Builds the message, which screen readers read out as it appears.
  @override
  Widget build(BuildContext context) => Semantics(
    liveRegion: true,
    child: TripCard(
      radius: AppRadii.fieldAll,
      padding: const EdgeInsets.all(16),
      child: Row(
        children: [
          TripStatusMark(status),
          const SizedBox(width: 12),
          Expanded(
            child: Text(
              message,
              style: Theme.of(context).textTheme.labelMedium,
            ),
          ),
        ],
      ),
    ),
  );
}

/// Shows a message at the bottom and replaces the previous one.
void showTripMessage(
  BuildContext context,
  String message, {
  AppStatus status = AppStatus.error,
  Duration duration = const Duration(seconds: 4),
  SnackBarAction? action,
}) => ScaffoldMessenger.of(context)
  ..hideCurrentSnackBar()
  ..showSnackBar(
    SnackBar(
      duration: duration,
      action: action,
      padding: const EdgeInsets.fromLTRB(16, 4, 8, 4),
      content: Padding(
        padding: const EdgeInsets.symmetric(vertical: 14),
        child: Row(
          children: [
            TripStatusMark(status, size: 22),
            const SizedBox(width: 14),
            Expanded(child: Text(message)),
          ],
        ),
      ),
    ),
  );

/// A page title under a back button on a plain page.
class TripPlainHeader extends StatelessWidget {
  const TripPlainHeader(this.title, {super.key});

  final String title;

  /// Builds the back button with the large title below it.
  @override
  Widget build(BuildContext context) => SafeArea(
    bottom: false,
    child: Padding(
      padding: const EdgeInsets.fromLTRB(14, 10, 20, 0),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          TripCircleButton(
            icon: TripIcons.back,
            tooltip: 'Back',
            onPressed: () => Navigator.of(context).maybePop(),
          ),
          const SizedBox(height: 14),
          Padding(
            padding: const EdgeInsets.only(left: 6),
            child: Semantics(
              header: true,
              child: Text(
                title,
                style: Theme.of(context).textTheme.headlineLarge,
              ),
            ),
          ),
        ],
      ),
    ),
  );
}
