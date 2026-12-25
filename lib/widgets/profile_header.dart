// Shows the illustrated top section of the profile page.

import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:trip_logic/services/conversation_store_service.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/widgets/profile_avatar_background.dart';

class ProfileHeaderArt extends StatelessWidget {
  const ProfileHeaderArt({
    super.key,
    required this.uid,
    required this.initials,
    required this.loading,
  });

  final String? uid;
  final String initials;
  final bool loading;

  /// Builds the landscape, the avatar and the travel stickers around it.
  /// Positions are measured from the bottom, so the picture keeps its place
  /// when the header grows.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;

    return LayoutBuilder(
      builder: (context, constraints) {
        final centre = constraints.maxWidth / 2;
        final base = constraints.maxHeight - 340;

        /// Places one tilted icon, given its distance from the centre and the
        /// top of the picture.
        Widget sticker(
          IconData icon, {
          required double x,
          required double y,
          required double size,
          required double turns,
          required Color background,
          required Color foreground,
        }) => Positioned(
          left: math.max(4, centre + x),
          top: base + y,
          child: ExcludeSemantics(
            child: Transform.rotate(
              angle: turns * math.pi / 180,
              child: Container(
                width: size,
                height: size,
                decoration: BoxDecoration(
                  color: background,
                  borderRadius: BorderRadius.circular(size * .34),
                  border: Border.all(color: AppColors.white, width: 4),
                  boxShadow: AppTheme.softShadow(colors, strength: 2),
                ),
                child: Icon(icon, size: size * .5, color: foreground),
              ),
            ),
          ),
        );

        return ColoredBox(
          color: AppColors.primary,
          child: Stack(
            children: [
              const Positioned.fill(
                child: CustomPaint(painter: _LandscapePainter()),
              ),
              Positioned(
                left: 0,
                right: 0,
                bottom: -1,
                height: 101,
                child: DecoratedBox(
                  decoration: BoxDecoration(
                    gradient: LinearGradient(
                      begin: Alignment.topCenter,
                      end: Alignment.bottomCenter,
                      colors: [
                        colors.surface.withValues(alpha: 0),
                        colors.surface,
                      ],
                      stops: const [0, .92],
                    ),
                  ),
                ),
              ),
              sticker(
                Icons.flight_rounded,
                x: -157,
                y: 96,
                size: 82,
                turns: -12,
                background: AppColors.primaryVariant,
                foreground: AppColors.white,
              ),
              sticker(
                Icons.location_on_outlined,
                x: 87,
                y: 102,
                size: 72,
                turns: 12,
                background: AppColors.white,
                foreground: AppColors.primary,
              ),
              sticker(
                Icons.explore_outlined,
                x: -171,
                y: 222,
                size: 74,
                turns: 10,
                background: AppColors.white,
                foreground: AppColors.primary,
              ),
              sticker(
                Icons.luggage_outlined,
                x: 89,
                y: 214,
                size: 82,
                turns: -10,
                background: AppColors.primaryVariant,
                foreground: AppColors.brandTint,
              ),
              Positioned(
                left: centre - 72,
                bottom: 12,
                width: 144,
                height: 144,
                child: DecoratedBox(
                  decoration: BoxDecoration(
                    color: AppTheme.card(colors),
                    shape: BoxShape.circle,
                  ),
                  child: Padding(
                    padding: const EdgeInsets.all(5),
                    child: loading
                        ? DecoratedBox(
                            decoration: BoxDecoration(
                              color: AppTheme.controlSurface(colors),
                              shape: BoxShape.circle,
                            ),
                          )
                        : ProfileAvatarBackground(
                            uid: uid,
                            child: Center(
                              child: ExcludeSemantics(
                                child: Padding(
                                  padding: const EdgeInsets.all(20),
                                  child: FittedBox(
                                    fit: BoxFit.scaleDown,
                                    child: Text(
                                      initials,
                                      style: theme.textTheme.displaySmall,
                                    ),
                                  ),
                                ),
                              ),
                            ),
                          ),
                  ),
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}

class _LandscapePainter extends CustomPainter {
  const _LandscapePainter();

  /// Draws the clouds, the dotted route and the hills, scaled to the width
  /// of the screen.
  @override
  void paint(Canvas canvas, Size size) {
    canvas.save();
    canvas.translate(0, size.height - 340);
    canvas.scale(size.width / 390, 1);

    final cloud = Paint()..color = AppColors.white.withValues(alpha: .14);
    for (final oval in const [
      Rect.fromLTWH(-10, 73, 140, 44),
      Rect.fromLTWH(59, 58, 72, 44),
      Rect.fromLTWH(258, 155, 144, 40),
      Rect.fromLTWH(266, 142, 68, 40),
    ]) {
      canvas.drawOval(oval, cloud);
    }

    final route = Path()
      ..moveTo(-20, 190)
      ..cubicTo(60, 90, 150, 250, 230, 130)
      ..cubicTo(310, 10, 360, 110, 410, 70);
    final dot = Paint()..color = AppColors.white.withValues(alpha: .35);
    for (final metric in route.computeMetrics()) {
      for (var at = 0.0; at < metric.length; at += 11) {
        final point = metric.getTangentForOffset(at);
        if (point != null) canvas.drawCircle(point.position, 1.2, dot);
      }
    }

    final hills = Path()
      ..moveTo(0, 250)
      ..lineTo(70, 185)
      ..lineTo(120, 225)
      ..lineTo(185, 160)
      ..lineTo(270, 240)
      ..lineTo(325, 200)
      ..lineTo(390, 250)
      ..lineTo(390, 340)
      ..lineTo(0, 340)
      ..close();
    canvas.drawPath(
      hills,
      Paint()..color = AppColors.primaryVariant.withValues(alpha: .75),
    );
    canvas.restore();
  }

  /// The landscape never changes, so it is drawn only once.
  @override
  bool shouldRepaint(_LandscapePainter oldDelegate) => false;
}

class ProfilePreferenceChips extends StatelessWidget {
  const ProfilePreferenceChips({
    super.key,
    required this.labels,
    this.avoided = const [],
    required this.onTap,
  });

  final List<String> labels;
  final List<String> avoided;
  final VoidCallback? onTap;

  /// Builds the chips for places to prefer and to avoid, followed by a button
  /// to add more.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;

    /// Builds one chip. All of them open the travel preferences.
    Widget chip(IconData icon, String label) => Material(
      color: AppTheme.card(colors),
      shape: StadiumBorder(
        side: BorderSide(color: AppTheme.subtleBorder(colors)),
      ),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 10),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(icon, size: 15, color: AppTheme.brandText(colors)),
              const SizedBox(width: 6),
              Flexible(child: Text(label, style: theme.textTheme.labelMedium)),
            ],
          ),
        ),
      ),
    );

    return Wrap(
      alignment: WrapAlignment.center,
      spacing: 8,
      runSpacing: 8,
      children: [
        for (final label in labels) chip(Icons.location_on_outlined, label),
        for (final label in avoided)
          chip(Icons.do_not_disturb_on_outlined, 'Avoid $label'),
        chip(
          Icons.add_rounded,
          labels.isEmpty && avoided.isEmpty ? 'Add preferences' : 'Add',
        ),
      ],
    );
  }
}

class ProfileRecentTrips extends StatelessWidget {
  const ProfileRecentTrips({
    super.key,
    required this.chats,
    required this.onOpen,
  });

  final List<StoredConversationSummary> chats;
  final ValueChanged<String> onOpen;

  /// Builds up to three recent chats as tilted cards, with the newest
  /// in the middle.
  @override
  Widget build(BuildContext context) {
    final ordered = chats.length == 3 ? [chats[1], chats[0], chats[2]] : chats;

    return LayoutBuilder(
      builder: (context, constraints) {
        final width = (constraints.maxWidth - 16) / 3;

        return SizedBox(
          height: 196,
          child: Row(
            mainAxisAlignment: MainAxisAlignment.center,
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              for (var i = 0; i < ordered.length; i++) ...[
                if (i > 0) const SizedBox(width: 8),
                Transform.rotate(
                  angle: ordered.length == 3 ? (i - 1) * 6 * math.pi / 180 : 0,
                  child: SizedBox(
                    width: width,
                    height: ordered.length == 3 && i != 1 ? 160 : 176,
                    child: _TripMemoryCard(
                      chat: ordered[i],
                      colour: identical(ordered[i], chats[0])
                          ? AppColors.primary
                          : chats.length > 1 && identical(ordered[i], chats[1])
                          ? AppColors.primaryVariant
                          : ProfileSwatch.sky.dark,
                      icon: identical(ordered[i], chats[0])
                          ? Icons.explore_outlined
                          : chats.length > 1 && identical(ordered[i], chats[1])
                          ? Icons.location_on_outlined
                          : Icons.luggage_outlined,
                      onTap: () => onOpen(ordered[i].id),
                    ),
                  ),
                ),
              ],
            ],
          ),
        );
      },
    );
  }
}

class _TripMemoryCard extends StatelessWidget {
  const _TripMemoryCard({
    required this.chat,
    required this.colour,
    required this.icon,
    required this.onTap,
  });

  final StoredConversationSummary chat;
  final Color colour;
  final IconData icon;
  final VoidCallback onTap;

  /// Builds one card with the name of the chat and the day it was last used.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;

    return Semantics(
      button: true,
      child: Material(
        color: colour,
        elevation: 4,
        shape: RoundedRectangleBorder(
          borderRadius: AppRadii.largeAll,
          side: BorderSide(color: AppTheme.card(colors), width: 3),
        ),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(icon, size: 32, color: AppColors.white),
                const SizedBox(height: 8),
                Expanded(
                  child: Align(
                    alignment: Alignment.bottomLeft,
                    child: Text(
                      chat.title,
                      maxLines: 3,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.titleSmall?.copyWith(
                        color: AppColors.white,
                      ),
                    ),
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  MaterialLocalizations.of(
                    context,
                  ).formatShortMonthDay(chat.updatedAt.toLocal()),
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: AppColors.white,
                    fontSize: 11,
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
