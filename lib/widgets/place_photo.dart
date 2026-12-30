// Shows the bundled photo of a trip's destination.

import 'package:flutter/material.dart';
import 'package:trip_logic/theme/city_photos.dart';
import 'package:trip_logic/theme/trip_photos.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class ChatPhoto extends StatelessWidget {
  const ChatPhoto(this.city, {super.key, this.alignment = Alignment.center});

  final CityPhoto? city;
  final Alignment alignment;

  /// Shows the photo of a chat's destination in the chat, its side menu entry,
  /// the chat search, its trip summary and the profile, or the default photo
  /// when it has none.
  @override
  Widget build(BuildContext context) =>
      TripPhotoView(city ?? TripPhoto.homeHeader, alignment: alignment);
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
