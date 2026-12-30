// Finds the coordinates of places that a chat mentions by name.

import 'package:flutter/material.dart';
import 'package:trip_logic/models/conversation_message.dart';
import 'package:trip_logic/models/travel_context.dart';
import 'package:trip_logic/services/place_photos.dart';
import 'package:trip_logic/theme/trip_icons.dart';

class TripSpot {
  const TripSpot(this.place, this.kind);

  final PlaceQuery place;
  final TravelRequestKind kind;

  /// The neutral icon for a place without a photo.
  IconData get icon => placeKindIcon(kind);
}

/// The icon for each kind of place.
IconData placeKindIcon(TravelRequestKind kind) => switch (kind) {
  TravelRequestKind.attraction => TripIcons.camera,
  TravelRequestKind.hotel => TripIcons.bed,
  TravelRequestKind.restaurant => TripIcons.food,
  TravelRequestKind.unknown => TripIcons.place,
};

/// The icon that fits the type of a place best, such as waves for a beach.
IconData placeIcon(TravelRequestKind kind, String types) {
  final words = placeWords(types);

  /// Whether the types contain one of these words.
  bool has(Set<String> names) => words.intersection(names).isNotEmpty;
  if (has(const {'cafe', 'coffee', 'tea', 'bakery'})) return TripIcons.coffee;
  if (kind != TravelRequestKind.attraction) return placeKindIcon(kind);
  if (has(const {'beach', 'waterfall', 'lake', 'river'})) {
    return TripIcons.waves;
  }
  if (has(const {'aquarium'})) return TripIcons.fish;
  if (has(const {
    'temple',
    'spiritual',
    'monastery',
    'church',
    'mosque',
    'stupa',
  })) {
    return TripIcons.lotus;
  }
  if (has(const {
    'museum',
    'gallery',
    'palace',
    'historic',
    'monument',
    'fort',
    'castle',
  })) {
    return TripIcons.museum;
  }
  if (has(const {'park', 'garden', 'nature', 'forest', 'zoo'})) {
    return TripIcons.tree;
  }
  if (has(const {'mountain', 'lookout', 'hiking', 'cave'})) {
    return TripIcons.mountains;
  }
  return placeKindIcon(kind);
}

final _cache = Expando<Map<String, TripSpot>>();

/// Collects the places of one message from its cards and its itinerary, with
/// the coordinates that the backend has checked.
Map<String, TripSpot> _spotsOf(
  ConversationMessage message,
) => _cache[message] ??= () {
  final spots = <String, TripSpot>{};

  /// Adds one saved place when it has a name and coordinates.
  void add(Object? value) {
    if (value case {
      'name': final String name,
      'latitude': final num latitude,
      'longitude': final num longitude,
    }) {
      spots.putIfAbsent(
        name.trim(),
        () => TripSpot(
          PlaceQuery(
            name.trim(),
            latitude: latitude.toDouble(),
            longitude: longitude.toDouble(),
          ),
          TravelRequestKind.values.asNameMap()[value['recommendationType'] ??
                  (value['kind'] == 'hotel' ? 'hotel' : null)] ??
              TravelRequestKind.unknown,
        ),
      );
    }
  }

  for (final group in message.recommendationGroups) {
    for (final place in group.result.allRecommendations) {
      if (place.latitude == null || place.longitude == null) continue;
      spots[place.name.trim()] = TripSpot(
        PlaceQuery(
          place.name.trim(),
          latitude: place.latitude,
          longitude: place.longitude,
        ),
        group.recommendationType,
      );
    }
  }
  if (message.data['itinerary'] case final Map itinerary) {
    final days = itinerary['days'];
    for (final day in [itinerary, if (days is List) ...days]) {
      if (day is! Map) continue;
      for (final key in const ['stops', 'events']) {
        if (day[key] case final List items) items.forEach(add);
      }
      add(day['overnightBase']);
    }
    if (itinerary['overnightStays'] case final List stays) stays.forEach(add);
  }
  return spots;
}();

/// Collects the places of a whole chat by their name.
Map<String, TripSpot> tripSpots(Iterable<ConversationMessage> messages) => {
  for (final message in messages)
    if (message.isFromAssistant) ..._spotsOf(message),
};
