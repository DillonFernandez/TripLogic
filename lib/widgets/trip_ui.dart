// Provides the shared buttons, cards and labels used across the app.

import 'dart:ui' show ImageFilter;

import 'package:flutter/material.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';

const String tripAppIconAsset = 'lib/assets/images/startup/app_icon.png';

enum TripCircleStyle {
  surface,

  glass,

  accent,

  primary,
}

class TripCircleButton extends StatelessWidget {
  const TripCircleButton({
    super.key,
    required this.icon,
    required this.tooltip,
    required this.onPressed,
    this.style = TripCircleStyle.surface,
    this.size = 48,
    this.iconSize = 22,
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
  /// glass style blurs the photo behind it.
  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final (Color background, Color foreground) = switch (style) {
      TripCircleStyle.surface => (AppTheme.card(colors), colors.onSurface),
      TripCircleStyle.glass => (
        AppColors.white.withValues(alpha: .16),
        AppColors.white,
      ),
      TripCircleStyle.accent => (AppTheme.accent, AppTheme.onAccent),
      TripCircleStyle.primary => (colors.primary, colors.onPrimary),
    };

    Widget button = Material(
      color: background,
      shape: CircleBorder(
        side: style == TripCircleStyle.glass
            ? BorderSide(color: AppColors.white.withValues(alpha: .24))
            : style == TripCircleStyle.surface
            ? BorderSide(color: AppTheme.subtleBorder(colors))
            : BorderSide.none,
      ),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onPressed,
        customBorder: const CircleBorder(),
        child: SizedBox.square(
          dimension: size,
          child: Center(
            child: child ?? Icon(icon, size: iconSize, color: foreground),
          ),
        ),
      ),
    );

    if (style == TripCircleStyle.glass) {
      button = ClipOval(
        child: BackdropFilter(
          filter: ImageFilter.blur(sigmaX: 14, sigmaY: 14),
          child: button,
        ),
      );
    } else if (style == TripCircleStyle.surface) {
      button = DecoratedBox(
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          boxShadow: AppTheme.softShadow(colors, strength: .7),
        ),
        child: button,
      );
    }

    return Tooltip(message: tooltip, child: button);
  }
}

class TripBrandMark extends StatelessWidget {
  const TripBrandMark({super.key, this.size = 40, this.ring = true});

  final double size;
  final bool ring;

  /// Draws the app icon in a circle. Screen readers skip it, because the
  /// name is nearby.
  @override
  Widget build(BuildContext context) {
    return ExcludeSemantics(
      child: Container(
        width: size,
        height: size,
        padding: EdgeInsets.all(size * .16),
        decoration: BoxDecoration(
          color: AppColors.primary,
          shape: BoxShape.circle,
          border: ring
              ? Border.all(color: AppColors.brandTint, width: size * .05)
              : null,
        ),
        child: Image.asset(
          tripAppIconAsset,
          fit: BoxFit.contain,
          filterQuality: FilterQuality.medium,
        ),
      ),
    );
  }
}

class TripGlassPill extends StatelessWidget {
  const TripGlassPill({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.fromLTRB(5, 5, 16, 5),
    this.semanticsLabel,
  });

  final Widget child;
  final EdgeInsetsGeometry padding;
  final String? semanticsLabel;

  /// Builds a see-through pill for use on photos.
  @override
  Widget build(BuildContext context) {
    final pill = ClipRRect(
      borderRadius: AppRadii.pillAll,
      child: BackdropFilter(
        filter: ImageFilter.blur(sigmaX: 14, sigmaY: 14),
        child: DecoratedBox(
          decoration: BoxDecoration(
            color: AppColors.white.withValues(alpha: .14),
            borderRadius: AppRadii.pillAll,
            border: Border.all(color: AppColors.white.withValues(alpha: .22)),
          ),
          child: Padding(padding: padding, child: child),
        ),
      ),
    );

    if (semanticsLabel == null) return pill;
    return Semantics(
      label: semanticsLabel,
      child: ExcludeSemantics(child: pill),
    );
  }
}

class TripBrandBadge extends StatelessWidget {
  const TripBrandBadge({
    super.key,
    required this.label,
    required this.semanticsLabel,
    this.icon,
  });

  final String label;
  final String semanticsLabel;

  final IconData? icon;

  /// Builds a pill with the page name, using the app icon when no other
  /// icon is given.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return TripGlassPill(
      semanticsLabel: semanticsLabel,
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (icon == null)
            const TripBrandMark(size: 32, ring: false)
          else
            Container(
              width: 32,
              height: 32,
              decoration: const BoxDecoration(
                color: AppColors.primary,
                shape: BoxShape.circle,
              ),
              child: Icon(icon, size: 17, color: AppColors.white),
            ),
          const SizedBox(width: 10),
          Text(
            label,
            style: theme.textTheme.labelMedium?.copyWith(
              color: AppColors.white,
              fontWeight: FontWeight.w800,
              letterSpacing: 0.8,
            ),
          ),
        ],
      ),
    );
  }
}

class TripAccentHeadline extends StatelessWidget {
  const TripAccentHeadline({
    super.key,
    required this.lead,
    required this.accent,
    this.style,
    this.maxLines,
  });

  final String lead;
  final String accent;
  final TextStyle? style;
  final int? maxLines;

  /// Builds a headline whose second part has the accent colour.
  @override
  Widget build(BuildContext context) {
    final base =
        style ??
        Theme.of(
          context,
        ).textTheme.displaySmall?.copyWith(color: AppColors.white);
    return Text.rich(
      TextSpan(
        style: base,
        children: [
          TextSpan(text: lead),
          TextSpan(
            text: accent,
            style: const TextStyle(color: AppColors.brandTint),
          ),
        ],
      ),
      maxLines: maxLines,
    );
  }
}

class TripIconTile extends StatelessWidget {
  const TripIconTile({
    super.key,
    required this.icon,
    this.size = 42,
    this.iconSize,
    this.color,
    this.background,
  });

  final IconData icon;
  final double size;
  final double? iconSize;
  final Color? color;
  final Color? background;

  /// Builds a small square behind an icon.
  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Container(
      width: size,
      height: size,
      decoration: BoxDecoration(
        color: background ?? AppTheme.iconSurface(colors),
        borderRadius: BorderRadius.all(Radius.circular(size * .34)),
      ),
      child: Icon(
        icon,
        size: iconSize ?? size * .5,
        color: color ?? colors.onSurfaceVariant,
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
    this.radius = AppRadii.large,
    this.border = true,
  });

  final Widget child;
  final EdgeInsetsGeometry padding;
  final Color? color;
  final VoidCallback? onTap;
  final double radius;
  final bool border;

  /// Builds the standard card. It reacts to taps only when an action is given.
  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Material(
      color: color ?? AppTheme.card(colors),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.all(Radius.circular(radius)),
        side: border
            ? BorderSide(color: AppTheme.subtleBorder(colors))
            : BorderSide.none,
      ),
      clipBehavior: Clip.antiAlias,
      child: onTap == null
          ? Padding(padding: padding, child: child)
          : InkWell(
              onTap: onTap,
              child: Padding(padding: padding, child: child),
            ),
    );
  }
}

class TripSectionTitle extends StatelessWidget {
  const TripSectionTitle({super.key, required this.title});

  final String title;

  /// Builds a section title that screen readers announce as a heading.
  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 4),
      child: Row(
        children: [
          Expanded(
            child: Text(title, style: Theme.of(context).textTheme.titleLarge),
          ),
        ],
      ),
    );
  }
}

enum TripTagTone { neutral, accent, primary, success, warning, error }

class TripTag extends StatelessWidget {
  const TripTag({
    super.key,
    required this.label,
    this.icon,
    this.tone = TripTagTone.neutral,
    this.dense = false,
  });

  final String label;
  final IconData? icon;
  final TripTagTone tone;
  final bool dense;

  /// Builds a small label in the colours of its meaning.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final brightness = theme.brightness;
    final (Color background, Color foreground) = switch (tone) {
      TripTagTone.neutral => (colors.surfaceContainerHigh, colors.onSurface),
      TripTagTone.accent => (AppTheme.accent, AppTheme.onAccent),
      TripTagTone.primary => (colors.primary, colors.onPrimary),
      TripTagTone.success => _status(AppStatus.success, brightness, colors),
      TripTagTone.warning => _status(AppStatus.warning, brightness, colors),
      TripTagTone.error => _status(AppStatus.error, brightness, colors),
    };

    return Container(
      padding: EdgeInsets.symmetric(
        horizontal: dense ? 9 : 11,
        vertical: dense ? 4 : 6,
      ),
      decoration: BoxDecoration(
        color: background,
        borderRadius: AppRadii.pillAll,
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (icon != null) ...[
            Icon(icon, size: dense ? 13 : 15, color: foreground),
            SizedBox(width: dense ? 4 : 6),
          ],
          Flexible(
            child: Text(
              label,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: theme.textTheme.labelMedium?.copyWith(
                color: foreground,
                fontSize: dense ? 11.5 : 12.5,
              ),
            ),
          ),
        ],
      ),
    );
  }

  /// Blends the status colour into the card colour, so the label stays
  /// soft but readable.
  static (Color, Color) _status(
    AppStatus status,
    Brightness brightness,
    ColorScheme colors,
  ) {
    final color = status.background(brightness);
    return (
      Color.alphaBlend(color.withValues(alpha: .14), AppTheme.card(colors)),
      color,
    );
  }
}

class TripSegment<T> {
  const TripSegment({required this.value, required this.label, this.icon});

  final T value;
  final String label;
  final IconData? icon;
}

class TripSegmentedControl<T> extends StatelessWidget {
  const TripSegmentedControl({
    super.key,
    required this.segments,
    required this.selected,
    required this.onSelected,
    this.trackColor,
  });

  final List<TripSegment<T>> segments;
  final T selected;
  final ValueChanged<T> onSelected;

  final Color? trackColor;

  /// Builds the sliding switch between options. Taps on the selected segment
  /// are reported too, so the caller decides what they do.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final count = segments.length;
    final selectedIndex = segments
        .indexWhere((segment) => segment.value == selected)
        .clamp(0, count - 1);
    final x = count == 1 ? 0.0 : -1 + 2 * selectedIndex / (count - 1);

    return ConstrainedBox(
      constraints: const BoxConstraints(minHeight: 56),
      child: DecoratedBox(
        decoration: BoxDecoration(
          color: trackColor ?? AppTheme.controlSurface(colors),
          borderRadius: AppRadii.pillAll,
        ),
        child: Padding(
          padding: const EdgeInsets.all(5),
          child: Stack(
            alignment: Alignment.center,
            children: [
              Positioned.fill(
                child: AnimatedAlign(
                  duration: const Duration(milliseconds: 280),
                  curve: Curves.easeInOutCubic,
                  alignment: Alignment(x, 0),
                  child: FractionallySizedBox(
                    widthFactor: 1 / count,
                    heightFactor: 1,
                    child: DecoratedBox(
                      decoration: BoxDecoration(
                        color: colors.primary,
                        borderRadius: AppRadii.pillAll,
                        boxShadow: AppTheme.softShadow(colors, strength: .8),
                      ),
                    ),
                  ),
                ),
              ),
              Row(
                children: [
                  for (final segment in segments)
                    Expanded(
                      child: _SegmentButton(
                        label: segment.label,
                        icon: segment.icon,
                        selected: segment.value == selected,
                        onTap: () => onSelected(segment.value),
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

class _SegmentButton extends StatelessWidget {
  const _SegmentButton({
    required this.label,
    required this.selected,
    required this.onTap,
    this.icon,
  });

  final String label;
  final IconData? icon;
  final bool selected;
  final VoidCallback onTap;

  /// Builds one option as a single button for screen readers.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final foreground = selected ? colors.onPrimary : colors.onSurface;

    return Semantics(
      button: true,
      selected: selected,
      label: label,
      excludeSemantics: true,
      child: Material(
        color: AppColors.transparent,
        shape: const StadiumBorder(),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 12),
            child: Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                if (icon != null) ...[
                  Icon(icon, size: 17, color: foreground),
                  const SizedBox(width: 7),
                ],
                Flexible(
                  child: AnimatedDefaultTextStyle(
                    duration: const Duration(milliseconds: 200),
                    style: (theme.textTheme.labelLarge ?? const TextStyle())
                        .copyWith(
                          color: foreground,
                          fontWeight: selected
                              ? FontWeight.w800
                              : FontWeight.w600,
                        ),
                    child: Text(
                      label,
                      maxLines: 2,
                      textAlign: TextAlign.center,
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class TripDialogHeader extends StatelessWidget {
  const TripDialogHeader({
    super.key,
    required this.icon,
    required this.title,
    this.accentColor,
  });

  final IconData icon;
  final String title;

  final Color? accentColor;

  /// Builds the title of a dialog with its icon, in red for actions
  /// that delete something.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    return Row(
      children: [
        TripIconTile(
          icon: icon,
          size: 46,
          color: accentColor ?? AppTheme.onAccentSoft(colors),
          background:
              accentColor?.withValues(alpha: .12) ??
              AppTheme.accentSoft(colors),
        ),
        const SizedBox(width: 14),
        Expanded(
          child: Text(
            title,
            style: theme.textTheme.headlineSmall?.copyWith(
              color: colors.onSurface,
            ),
          ),
        ),
      ],
    );
  }
}

class TripStatusBanner extends StatelessWidget {
  const TripStatusBanner({
    super.key,
    required this.message,
    required this.status,
    required this.icon,
  });

  final String message;
  final AppStatus status;
  final IconData icon;

  /// Builds a status message inside the side menu, which screen readers read
  /// out as it appears.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final foreground = AppStatus.foreground(theme.brightness);
    return Semantics(
      liveRegion: true,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
        decoration: BoxDecoration(
          color: status.background(theme.brightness),
          borderRadius: AppRadii.mediumAll,
        ),
        child: Row(
          children: [
            Icon(icon, color: foreground, size: 20),
            const SizedBox(width: 10),
            Expanded(
              child: Text(
                message,
                style: theme.textTheme.bodySmall?.copyWith(
                  color: foreground,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Creates the message at the bottom of a page in the colours of its status.
SnackBar tripStatusSnackBar(
  BuildContext context, {
  required String message,
  required AppStatus status,
  required IconData icon,
  Duration duration = const Duration(seconds: 4),
}) {
  final theme = Theme.of(context);
  final foreground = AppStatus.foreground(theme.brightness);
  return SnackBar(
    behavior: SnackBarBehavior.floating,
    duration: duration,
    backgroundColor: status.background(theme.brightness),
    content: Row(
      children: [
        Icon(icon, color: foreground),
        const SizedBox(width: 12),
        Expanded(
          child: Text(
            message,
            style: theme.textTheme.bodyMedium?.copyWith(
              color: foreground,
              fontWeight: FontWeight.w700,
            ),
          ),
        ),
      ],
    ),
  );
}
