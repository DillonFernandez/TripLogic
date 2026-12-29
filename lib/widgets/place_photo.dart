// Shows photos of places, with a neutral picture until one is found.

import 'dart:async';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:trip_logic/services/beach_photos.dart';
import 'package:trip_logic/services/place_photos.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/theme/trip_photos.dart';
import 'package:trip_logic/widgets/photo_credits.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class PlacePhotoView extends StatefulWidget {
  const PlacePhotoView({
    super.key,
    required this.place,
    this.icon = TripIcons.image,
    this.fallback,
    this.background,
    this.large = false,
    this.showCredit = false,
    this.nearbyBeach = false,
    this.caption,
    this.alignment = Alignment.center,
  });

  final PlaceQuery place;
  final IconData icon;

  /// A bundled photo to use while no photo of the place is available. Without
  /// it, a neutral surface with an icon is shown.
  final TripPhoto? fallback;

  /// Any other picture to use instead of the one above.
  final Widget? background;
  final bool large;
  final bool showCredit;

  /// Whether a known beach close by may stand in, clearly named, when there is
  /// no photo of the place itself.
  final bool nearbyBeach;

  /// Tells what the photo shows when it is not the place itself.
  final String? caption;
  final Alignment alignment;

  /// Creates the state that holds the loaded photo.
  @override
  State<PlacePhotoView> createState() => _PlacePhotoViewState();
}

class _PlacePhotoViewState extends State<PlacePhotoView> {
  PlacePhoto? _photo;
  Uint8List? _bytes;
  bool _instant = false;
  bool _missing = false;

  /// Uses a photo that is already in memory at once, or starts looking.
  @override
  void initState() {
    super.initState();
    _start();
  }

  /// Looks again when the widget is reused for another place.
  @override
  void didUpdateWidget(PlacePhotoView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.place != widget.place || oldWidget.large != widget.large) {
      _photo = null;
      _bytes = null;
      _start();
    }
  }

  /// The address of the photo in the width this view needs.
  String _url(PlacePhoto photo) => widget.large ? photo.url : photo.smallUrl;

  /// Shows the photo now if possible and loads it otherwise.
  void _start() {
    final service = PlacePhotoService.instance;
    final known = service.known(widget.place);
    final ready = known == null ? null : service.loaded(_url(known));
    _instant = ready != null;
    _missing = service.missing(widget.place);
    if (ready != null) {
      _photo = known;
      _bytes = ready;
    } else {
      unawaited(_load());
    }
  }

  /// Finds and loads the photo without holding up the page. An answer for a
  /// place that is no longer shown is dropped.
  Future<void> _load() async {
    final place = widget.place;
    final service = PlacePhotoService.instance;
    final photo = await service.find(place);
    if (!mounted || widget.place != place) return;
    if (photo == null) {
      if (_missing != service.missing(place)) {
        setState(() => _missing = !_missing);
      }
      return;
    }
    final bytes = await service.image(_url(photo));
    if (bytes == null || !mounted || widget.place != place) return;
    setState(() {
      _photo = photo;
      _bytes = bytes;
    });
  }

  /// Builds the photo over the neutral picture. A damaged image leaves the
  /// neutral picture in place.
  @override
  Widget build(BuildContext context) {
    final colors = TripColors.of(context);
    final bytes = _bytes;
    final photo = _photo;
    final dark = Theme.of(context).brightness == Brightness.dark;
    final beach = widget.nearbyBeach && _missing
        ? nearbyBeachPhoto(widget.place)
        : null;

    return LayoutBuilder(
      builder: (context, constraints) => Stack(
        fit: StackFit.expand,
        children: [
          if (widget.background case final background?)
            background
          else if (widget.fallback case final fallback?)
            TripPhotoView(fallback, alignment: widget.alignment)
          else if (beach != null)
            PlacePhotoView(
              key: ValueKey(beach.key),
              place: beach,
              icon: widget.icon,
              large: widget.large,
              showCredit: widget.showCredit,
              caption: 'Nearby: ${beach.name}',
              alignment: widget.alignment,
            )
          else
            _NoPhoto(icon: widget.icon, large: widget.large),
          if (bytes != null)
            Image.memory(
              bytes,
              fit: BoxFit.cover,
              alignment: widget.alignment,
              gaplessPlayback: true,
              excludeFromSemantics: true,
              cacheWidth: widget.large
                  ? null
                  : (constraints.maxWidth *
                            MediaQuery.devicePixelRatioOf(context) *
                            1.6)
                        .round()
                        .clamp(48, 330),
              color: dark ? colors.photoShade : null,
              colorBlendMode: BlendMode.srcATop,
              errorBuilder: (_, _, _) => const SizedBox.shrink(),
              frameBuilder: (_, child, frame, synchronous) =>
                  synchronous || _instant
                  ? child
                  : AnimatedOpacity(
                      opacity: frame == null ? 0 : 1,
                      duration: const Duration(milliseconds: 280),
                      child: child,
                    ),
            ),
          if (widget.showCredit && photo != null && bytes != null)
            Positioned(right: 6, bottom: 6, child: _CreditButton(photo: photo)),
          if (widget.caption case final caption? when bytes != null)
            Positioned(
              left: 12,
              bottom: 46,
              child: TripGlass(
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(10, 6, 13, 6),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(TripIcons.place, size: 16, color: colors.text),
                      const SizedBox(width: 6),
                      Text(
                        caption,
                        style: Theme.of(context).textTheme.labelMedium,
                      ),
                    ],
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }
}

/// The neutral picture for a place without a free photo.
class _NoPhoto extends StatelessWidget {
  const _NoPhoto({required this.icon, required this.large});

  final IconData icon;
  final bool large;

  /// Builds the icon on soft arcs like the ones that show a day.
  @override
  Widget build(BuildContext context) {
    final colors = TripColors.of(context);
    if (!large) {
      return ColoredBox(
        color: colors.messageTint,
        child: Icon(icon, size: 22, color: colors.link),
      );
    }
    return ColoredBox(
      color: colors.messageTint,
      child: CustomPaint(
        painter: _ArcsPainter(AppColors.secondary.withValues(alpha: .28)),
        child: Center(
          child: DecoratedBox(
            decoration: BoxDecoration(
              color: colors.popup,
              shape: BoxShape.circle,
            ),
            child: SizedBox.square(
              dimension: 76,
              child: Icon(icon, size: 34, color: colors.link),
            ),
          ),
        ),
      ),
    );
  }
}

class _ArcsPainter extends CustomPainter {
  const _ArcsPainter(this.color);

  final Color color;

  /// Draws thin circles around the middle that run out of the picture.
  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.5;
    canvas.clipRect(Offset.zero & size);
    for (var radius = 66.0; radius < size.width * .6; radius += 30) {
      canvas.drawCircle(size.center(Offset.zero), radius, paint);
    }
  }

  /// Draws again only when the theme changes.
  @override
  bool shouldRepaint(_ArcsPainter oldDelegate) => oldDelegate.color != color;
}

class _CreditButton extends StatelessWidget {
  const _CreditButton({required this.photo});

  final PlacePhoto photo;

  /// Builds the short credit that every photo licence asks for. A tap shows
  /// the full details.
  @override
  Widget build(BuildContext context) => Semantics(
    button: true,
    label: 'Photo by ${photo.author}, ${photo.licence}',
    onTap: () => showPhotoCredits(context, photo: photo),
    excludeSemantics: true,
    child: GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: () => showPhotoCredits(context, photo: photo),
      child: ConstrainedBox(
        constraints: const BoxConstraints(minHeight: 40, maxWidth: 230),
        child: Align(
          alignment: Alignment.bottomRight,
          widthFactor: 1,
          heightFactor: 1,
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
            decoration: BoxDecoration(
              color: AppColors.black.withValues(alpha: .6),
              borderRadius: AppRadii.pillAll,
            ),
            child: Text(
              '© ${photo.author} · ${photo.licence}',
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: Theme.of(context).textTheme.labelSmall?.copyWith(
                color: AppColors.white,
                fontSize: 10.5,
              ),
            ),
          ),
        ),
      ),
    ),
  );
}

/// The bundled photo of a well-known area, or null when the app has none.
TripPhoto? _bundled(String? name, Brightness brightness) {
  final words = placeWords(name ?? '');
  final dark = brightness == Brightness.dark;
  bool has(Set<String> names) => words.intersection(names).isNotEmpty;
  if (has(const {'kandy'})) return TripPhoto.temple;
  if (has(const {'galle'}) && !has(const {'face'})) {
    return dark ? TripPhoto.lighthouseDusk : TripPhoto.lighthouse;
  }
  if (has(const {'colombo'})) return TripPhoto.colombo;
  if (has(const {'demodara'})) return TripPhoto.bridge;
  if (has(const {'ella'})) return TripPhoto.ella;
  if (has(const {'sigiriya'})) return TripPhoto.sigiriya;
  if (has(const {'mirissa'})) return TripPhoto.beach;
  if (has(const {'anuradhapura'})) {
    return dark ? TripPhoto.stupaDusk : TripPhoto.stupa;
  }
  if (has(const {'nallur'})) return TripPhoto.kovil;
  if (has(const {'yala'})) return TripPhoto.wildlife;
  if (has(const {'diyaluma'})) return TripPhoto.waterfall;
  if (has(const {'hakgala'})) return TripPhoto.garden;
  return null;
}

/// The photo of a trip's area. Large towns have a bundled photo, other places
/// are looked up, and a trip without a place shows a scene from Sri Lanka.
class DestinationPhoto extends StatelessWidget {
  const DestinationPhoto({
    super.key,
    required this.destination,
    this.title,
    this.fallback = TripPhoto.temple,
    this.large = false,
    this.alignment = Alignment.center,
  });

  final String? destination;

  /// The name of the chat, which often holds the place.
  final String? title;
  final TripPhoto fallback;
  final bool large;
  final Alignment alignment;

  /// Chooses the bundled or the looked-up photo.
  @override
  Widget build(BuildContext context) {
    final brightness = Theme.of(context).brightness;
    final bundled =
        _bundled(destination, brightness) ??
        (destination == null ? _bundled(title, brightness) : null);
    if (bundled != null || destination == null) {
      return TripPhotoView(bundled ?? fallback, alignment: alignment);
    }
    return PlacePhotoView(
      place: PlaceQuery(destination!),
      fallback: TripPhoto.hills,
      large: large,
      alignment: alignment,
    );
  }
}

/// A small rounded picture at the start or end of a row.
class TripThumbnail extends StatelessWidget {
  const TripThumbnail({super.key, required this.child, this.size = 48});

  final Widget child;
  final double size;

  /// Cuts the picture to a rounded square.
  @override
  Widget build(BuildContext context) => ClipRRect(
    borderRadius: BorderRadius.all(Radius.circular(size * .26)),
    child: SizedBox.square(dimension: size, child: child),
  );
}
