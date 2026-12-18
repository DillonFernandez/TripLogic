import 'dart:ui' show ImageFilter;

import 'package:flutter/material.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';

/// Shared presentation components for the Trip Logic design system.
///
/// Every screen builds on these pieces so buttons, cards, tags and headers
/// keep the same shape, spacing and colour behaviour in both themes.

const String tripAppIconAsset = 'lib/assets/images/startup/app_icon.png';

enum TripCircleStyle {
  /// Raised card colour, used on the page background.
  surface,

  /// Frosted glass, used on top of photography.
  glass,

  /// Brand green accent fill.
  accent,

  /// Brand green primary fill.
  primary,
}

/// Circular icon button with a tooltip, used for back, menu and search.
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

  /// Optional content that replaces the icon, such as an avatar.
  final Widget? child;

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

/// Round brand mark: the Trip Logic icon on a brand green disc with a light
/// brand-tint ring.
class TripBrandMark extends StatelessWidget {
  const TripBrandMark({super.key, this.size = 40, this.ring = true});

  final double size;
  final bool ring;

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

/// Frosted pill that sits on top of photography, such as the brand badge.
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

/// Brand badge shown on photo heroes: logo disc plus a short label.
class TripBrandBadge extends StatelessWidget {
  const TripBrandBadge({
    super.key,
    required this.label,
    required this.semanticsLabel,
    this.icon,
  });

  final String label;
  final String semanticsLabel;

  /// Optional icon shown instead of the brand logo.
  final IconData? icon;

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

/// Headline where one phrase is picked out in the brand tint, used on photo
/// heroes.
class TripAccentHeadline extends StatelessWidget {
  const TripAccentHeadline({
    super.key,
    required this.lead,
    required this.accent,
    this.style,
    this.maxLines,
    this.accentColor = AppColors.brandTint,
  });

  final String lead;
  final String accent;
  final TextStyle? style;
  final int? maxLines;
  final Color accentColor;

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
            style: TextStyle(color: accentColor),
          ),
        ],
      ),
      maxLines: maxLines,
    );
  }
}

/// Rounded square that holds an icon, used in rows, headers and dialogs.
class TripIconTile extends StatelessWidget {
  const TripIconTile({
    super.key,
    required this.icon,
    this.size = 42,
    this.iconSize,
    this.color,
    this.background,
    this.circle = false,
  });

  final IconData icon;
  final double size;
  final double? iconSize;
  final Color? color;
  final Color? background;
  final bool circle;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Container(
      width: size,
      height: size,
      decoration: BoxDecoration(
        color: background ?? AppTheme.iconSurface(colors),
        shape: circle ? BoxShape.circle : BoxShape.rectangle,
        borderRadius: circle
            ? null
            : BorderRadius.all(Radius.circular(size * .34)),
      ),
      child: Icon(
        icon,
        size: iconSize ?? size * .5,
        color: color ?? colors.onSurfaceVariant,
      ),
    );
  }
}

/// Raised content card with an optional tap action.
class TripCard extends StatelessWidget {
  const TripCard({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(18),
    this.color,
    this.onTap,
    this.radius = AppRadii.large,
    this.border = true,
    this.shadow = false,
  });

  final Widget child;
  final EdgeInsetsGeometry padding;
  final Color? color;
  final VoidCallback? onTap;
  final double radius;
  final bool border;
  final bool shadow;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final borderRadius = BorderRadius.all(Radius.circular(radius));
    final card = Material(
      color: color ?? AppTheme.card(colors),
      shape: RoundedRectangleBorder(
        borderRadius: borderRadius,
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

    if (!shadow) return card;
    return DecoratedBox(
      decoration: BoxDecoration(
        borderRadius: borderRadius,
        boxShadow: AppTheme.softShadow(colors),
      ),
      child: card,
    );
  }
}

/// Section heading used above groups of cards.
class TripSectionTitle extends StatelessWidget {
  const TripSectionTitle({
    super.key,
    required this.title,
    this.subtitle,
    this.trailing,
  });

  final String title;
  final String? subtitle;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 4),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(title, style: theme.textTheme.titleLarge),
                if (subtitle != null) ...[
                  const SizedBox(height: 4),
                  Text(subtitle!, style: theme.textTheme.bodySmall),
                ],
              ],
            ),
          ),
          if (trailing != null) ...[const SizedBox(width: 12), trailing!],
        ],
      ),
    );
  }
}

enum TripTagTone { neutral, accent, primary, success, warning, error }

/// Small rounded label for statuses, counts and categories.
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

/// Pill-shaped segmented switch with a sliding indicator.
///
/// [onSelected] receives every tap, including taps on the selected segment, so
/// callers decide which segments are actionable.
class TripSegmentedControl<T> extends StatelessWidget {
  const TripSegmentedControl({
    super.key,
    required this.segments,
    required this.selected,
    required this.onSelected,
    this.minHeight = 56,
    this.trackColor,
  });

  final List<TripSegment<T>> segments;
  final T selected;
  final ValueChanged<T> onSelected;
  final double minHeight;

  /// Background behind the segments. Defaults to the control surface.
  final Color? trackColor;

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
      constraints: BoxConstraints(minHeight: minHeight),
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

/// Icon tile and title used at the top of dialogs.
class TripDialogHeader extends StatelessWidget {
  const TripDialogHeader({
    super.key,
    required this.icon,
    required this.title,
    this.accentColor,
  });

  final IconData icon;
  final String title;

  /// Optional colour for destructive or status dialogs.
  final Color? accentColor;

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

/// Inline status message with an icon, used for chat-list feedback.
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

/// Floating snack bar coloured by status, shared by every screen.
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
