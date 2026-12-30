// Shows the bundled photo of a trip's area.

import 'package:flutter/material.dart';
import 'package:trip_logic/theme/city_photos.dart';
import 'package:trip_logic/theme/trip_photos.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

/// Splits a place name into lower-case words without accents.
Set<String> _placeWords(String name) {
  const accents = 'àáâãäåāăçćčèéêëēėęìíîïīñńòóôõöøōŏšśşùúûüūŭýÿžźżḍḷṃṇṅṭ';
  const plain = 'aaaaaaaaccceeeeeeeiiiiinnoooooooosssuuuuuuyyzzzdlmnnt';
  final text = name.toLowerCase().split('').map((letter) {
    final index = accents.indexOf(letter);
    return index < 0 ? letter : plain[index];
  }).join();
  return text
      .replaceAll(RegExp("['’]s\\b"), '')
      .split(RegExp(r'[^\p{L}\p{N}]+', unicode: true))
      .toSet();
}

/// The bundled photo of a well-known area, or null when the app has none.
TripPhoto? _bundled(String? name) {
  final words = _placeWords(name ?? '');

  /// Whether the name contains one of these words.
  bool has(Set<String> names) => words.intersection(names).isNotEmpty;
  if (has(const {'kandy'})) return TripPhoto.temple;
  if (has(const {'galle'}) && !has(const {'face'})) {
    return TripPhoto.lighthouse;
  }
  if (has(const {'colombo'})) return TripPhoto.colombo;
  if (has(const {'demodara'})) return TripPhoto.bridge;
  if (has(const {'ella'})) return TripPhoto.ella;
  if (has(const {'sigiriya'})) return TripPhoto.sigiriya;
  if (has(const {'mirissa'})) return TripPhoto.beach;
  if (has(const {'anuradhapura'})) return TripPhoto.stupa;
  if (has(const {'nallur'})) return TripPhoto.kovil;
  if (has(const {'yala'})) return TripPhoto.wildlife;
  if (has(const {'diyaluma'})) return TripPhoto.waterfall;
  if (has(const {'hakgala'})) return TripPhoto.garden;
  return null;
}

class ChatPhoto extends StatelessWidget {
  const ChatPhoto(this.city, {super.key, this.alignment = Alignment.center});

  final CityPhoto? city;
  final Alignment alignment;

  /// Shows the photo of a chat's destination in the chat, its side menu entry
  /// and its trip summary, or the default photo when it has none.
  @override
  Widget build(BuildContext context) =>
      TripPhotoView(city ?? TripPhoto.hills, alignment: alignment);
}

class DestinationPhoto extends StatelessWidget {
  const DestinationPhoto({super.key, required this.destination, this.title});

  final String? destination;
  final String? title;

  /// Shows the photo of a trip's area in the chat search and on the profile.
  /// Well-known areas have their own photo, other places show the hills, and a
  /// trip without a place uses the chat name or a scene from Sri Lanka.
  @override
  Widget build(BuildContext context) {
    final bundled =
        _bundled(destination) ?? (destination == null ? _bundled(title) : null);
    return TripPhotoView(
      bundled ?? (destination == null ? TripPhoto.ruins : TripPhoto.hills),
    );
  }
}

class TripThumbnail extends StatelessWidget {
  const TripThumbnail({super.key, required this.child, this.size = 48});

  final Widget child;
  final double size;

  /// Cuts the picture at the start or end of a row to a small rounded square.
  @override
  Widget build(BuildContext context) => ClipRRect(
    borderRadius: BorderRadius.all(Radius.circular(size * .26)),
    child: SizedBox.square(dimension: size, child: child),
  );
}
