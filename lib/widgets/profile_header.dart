// Shows the top of the profile page and its photo cards.

import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:trip_logic/services/conversation_store_service.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/theme/trip_photos.dart';
import 'package:trip_logic/widgets/place_photo.dart';
import 'package:trip_logic/widgets/profile_avatar_background.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class ProfileHeaderArt extends StatelessWidget {
  const ProfileHeaderArt({
    super.key,
    required this.uid,
    required this.initials,
    required this.loading,
    required this.completion,
  });

  final String? uid;
  final String initials;
  final bool loading;
  final double completion;

  /// Builds the photo with the avatar on its lower edge. The ring around the
  /// avatar shows how complete the profile is.
  @override
  Widget build(BuildContext context) {
    final colors = TripColors.of(context);
    final top = MediaQuery.paddingOf(context).top;
    return SizedBox(
      width: double.infinity,
      height: top + 296,
      child: Stack(
        alignment: Alignment.bottomCenter,
        children: [
          Positioned.fill(
            bottom: 10,
            child: const TripHeadlinePhoto(
              TripPhoto.stiltFishers,
              alignment: Alignment(-.5, 0),
            ),
          ),
          const Positioned.fill(child: TripPhotoFade(from: .46)),
          CustomPaint(
            painter: _RingPainter(
              loading ? 0 : completion,
              colors.surface3,
              colors.background,
            ),
            child: Container(
              width: 116,
              height: 116,
              padding: const EdgeInsets.all(8),
              child: loading
                  ? DecoratedBox(
                      decoration: BoxDecoration(
                        color: colors.surface2,
                        shape: BoxShape.circle,
                      ),
                    )
                  : ProfileAvatarBackground(
                      uid: uid,
                      child: Center(
                        child: ExcludeSemantics(
                          child: Padding(
                            padding: const EdgeInsets.all(16),
                            child: FittedBox(
                              fit: BoxFit.scaleDown,
                              child: Text(
                                initials,
                                style: Theme.of(context).textTheme.headlineLarge
                                    ?.copyWith(
                                      color: uid == null
                                          ? null
                                          : AppColors.white,
                                      fontWeight: FontWeight.w600,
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
  }
}

class _RingPainter extends CustomPainter {
  const _RingPainter(this.share, this.track, this.page);

  final double share;
  final Color track;
  final Color page;

  /// Draws the page colour behind the avatar, then the ring clockwise from the
  /// top.
  @override
  void paint(Canvas canvas, Size size) {
    final centre = size.center(Offset.zero);
    final ring = Rect.fromCircle(center: centre, radius: size.width / 2 - 2);
    final line = Paint()
      ..style = PaintingStyle.stroke
      ..strokeCap = share >= 1 ? StrokeCap.butt : StrokeCap.round
      ..strokeWidth = 4;
    canvas
      ..drawCircle(centre, size.width / 2 - 2, Paint()..color = page)
      ..drawOval(ring, line..color = track);
    if (share > 0) {
      canvas.drawArc(
        ring,
        -math.pi / 2,
        2 * math.pi * share,
        false,
        line..color = AppColors.primary,
      );
    }
  }

  /// Draws again only when the share or the theme has changed.
  @override
  bool shouldRepaint(_RingPainter oldDelegate) =>
      oldDelegate.share != share || oldDelegate.track != track;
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

  /// The icon that fits a type of place.
  static IconData _icon(String label) => switch (label.toLowerCase()) {
    final text when text.contains('temple') => TripIcons.lotus,
    final text when text.contains('park') || text.contains('garden') =>
      TripIcons.tree,
    final text when text.contains('museum') || text.contains('galler') =>
      TripIcons.museum,
    final text when text.contains('beach') => TripIcons.umbrella,
    final text when text.contains('caf') => TripIcons.coffee,
    final text when text.contains('cuisine') || text.contains('seafood') =>
      TripIcons.food,
    final text
        when text.contains('resort') ||
            text.contains('house') ||
            text.contains('hostel') =>
      TripIcons.bed,
    _ => TripIcons.heart,
  };

  /// Builds the chips for places to prefer and to avoid, followed by a button
  /// to add more.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);

    /// Builds one chip. All of them open the travel preferences.
    Widget chip(IconData icon, Color colour, String label) => Semantics(
      button: true,
      child: Material(
        color: colors.surface1,
        shape: const StadiumBorder(),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 11),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(icon, size: 16, color: colour),
                const SizedBox(width: 8),
                Flexible(
                  child: Text(
                    label,
                    style: text.labelMedium?.copyWith(fontSize: 14.5),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );

    return Wrap(
      alignment: WrapAlignment.center,
      spacing: 8,
      runSpacing: 8,
      children: [
        for (final label in labels)
          chip(_icon(label), AppColors.success, label),
        for (final label in avoided)
          chip(TripIcons.avoid, AppColors.error, 'Avoid $label'),
        chip(
          TripIcons.add,
          colors.link,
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

  /// Builds up to three recent chats as photo cards in a row that scrolls to
  /// the side.
  @override
  Widget build(BuildContext context) => SizedBox(
    height: 196,
    child: ListView.separated(
      scrollDirection: Axis.horizontal,
      padding: const EdgeInsets.symmetric(horizontal: 20),
      itemCount: chats.length,
      separatorBuilder: (_, _) => const SizedBox(width: 12),
      itemBuilder: (context, index) {
        final chat = chats[index];
        return TripPhotoTile(
          width: 166,
          photo: DestinationPhoto(
            destination: chat.context.destination,
            title: chat.title,
            fallback: TripPhoto.ruins,
          ),
          title: chat.title,
          subtitle: MaterialLocalizations.of(
            context,
          ).formatShortMonthDay(chat.updatedAt.toLocal()),
          onTap: () => onOpen(chat.id),
        );
      },
    ),
  );
}

class ProfileThemeChoice extends StatelessWidget {
  const ProfileThemeChoice({
    super.key,
    required this.selected,
    required this.onSelected,
  });

  final ThemeMode selected;
  final ValueChanged<ThemeMode> onSelected;

  /// Builds the choice between the device, light and dark theme as three
  /// pictures. The one for the device shows both themes.
  @override
  Widget build(BuildContext context) => Row(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      _option(context, ThemeMode.system, 'Device'),
      const SizedBox(width: 14),
      _option(context, ThemeMode.light, 'Light'),
      const SizedBox(width: 14),
      _option(context, ThemeMode.dark, 'Dark'),
    ],
  );

  /// Builds one picture with its name.
  Widget _option(BuildContext context, ThemeMode mode, String label) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final chosen = mode == selected;
    const photo = TripPhotoView(
      TripPhoto.temple,
      shade: false,
      alignment: Alignment(.2, 0),
    );
    const night = ColorFiltered(
      colorFilter: ColorFilter.mode(Color(0xA6202438), BlendMode.srcATop),
      child: photo,
    );

    return Expanded(
      child: Semantics(
        button: true,
        selected: chosen,
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTap: () => onSelected(mode),
          child: Column(
            children: [
              Container(
                padding: const EdgeInsets.all(3),
                decoration: BoxDecoration(
                  borderRadius: const BorderRadius.all(Radius.circular(25)),
                  border: Border.all(
                    color: chosen ? colors.link : AppColors.transparent,
                    width: 2,
                  ),
                ),
                child: ClipRRect(
                  borderRadius: const BorderRadius.all(Radius.circular(20)),
                  child: AspectRatio(
                    aspectRatio: 1,
                    child: switch (mode) {
                      ThemeMode.light => photo,
                      ThemeMode.dark => night,
                      ThemeMode.system => const Stack(
                        fit: StackFit.expand,
                        children: [
                          photo,
                          ClipRect(clipper: _RightHalf(), child: night),
                        ],
                      ),
                    },
                  ),
                ),
              ),
              const SizedBox(height: 7),
              Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  if (chosen) ...[
                    CircleAvatar(
                      radius: 7.5,
                      backgroundColor: AppColors.primary,
                      child: const Icon(
                        TripIcons.check,
                        size: 9,
                        color: AppColors.white,
                      ),
                    ),
                    const SizedBox(width: 7),
                  ],
                  Flexible(
                    child: Text(
                      label,
                      style: chosen
                          ? text.titleSmall
                          : text.bodyMedium?.copyWith(
                              color: colors.secondaryText,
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

class _RightHalf extends CustomClipper<Rect> {
  const _RightHalf();

  /// Keeps only the right half.
  @override
  Rect getClip(Size size) =>
      Rect.fromLTRB(size.width / 2, 0, size.width, size.height);

  /// The cut never changes.
  @override
  bool shouldReclip(_RightHalf oldClipper) => false;
}

class ProfileTravelCard extends StatelessWidget {
  const ProfileTravelCard({super.key, required this.onTap});

  final VoidCallback? onTap;

  /// Builds the photo card that opens the travel preferences as one button.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Semantics(
      button: true,
      enabled: onTap != null,
      child: ClipRRect(
        borderRadius: AppRadii.photoAll,
        child: ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 180),
          child: Stack(
            alignment: Alignment.bottomLeft,
            children: [
              const Positioned.fill(
                child: TripPhotoView(
                  TripPhoto.sigiriyaGarden,
                  alignment: Alignment(0, -.35),
                ),
              ),
              const Positioned.fill(child: TripTextScrim()),
              Padding(
                padding: const EdgeInsets.fromLTRB(20, 80, 20, 18),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            'Travel preferences',
                            style: text.titleLarge?.copyWith(
                              color: AppColors.white,
                            ),
                          ),
                        ),
                        const Icon(
                          TripIcons.chevronRight,
                          size: 18,
                          color: AppColors.white,
                        ),
                      ],
                    ),
                    const SizedBox(height: 2),
                    Text(
                      'Manage your choices and preference learning.',
                      style: text.bodySmall?.copyWith(
                        color: AppColors.white,
                        fontSize: 14,
                      ),
                    ),
                  ],
                ),
              ),
              Positioned.fill(
                child: Material(
                  color: AppColors.transparent,
                  child: InkWell(onTap: onTap),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
