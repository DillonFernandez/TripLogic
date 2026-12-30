// Finds the kind of each place that a chat mentions by name.

import 'package:flutter/material.dart';
import 'package:trip_logic/models/conversation_message.dart';
import 'package:trip_logic/models/travel_context.dart';
import 'package:trip_logic/theme/trip_icons.dart';

class TripSpot {
  const TripSpot(this.kind);

  final TravelRequestKind kind;

  /// The icon for this kind of place.
  IconData get icon => placeKindIcon(kind);
}

/// The icon for each kind of place.
IconData placeKindIcon(TravelRequestKind kind) => switch (kind) {
  TravelRequestKind.attraction => TripIcons.camera,
  TravelRequestKind.hotel => TripIcons.bed,
  TravelRequestKind.restaurant => TripIcons.food,
  TravelRequestKind.unknown => TripIcons.place,
};

final _cache = Expando<Map<String, TripSpot>>();

/// Collects the places of one message from its cards and its itinerary.
/// Only places with coordinates that the backend has checked count.
Map<String, TripSpot> _spotsOf(
  ConversationMessage message,
) => _cache[message] ??= () {
  final spots = <String, TripSpot>{};

  /// Adds one saved place when it has a name and coordinates.
  void add(Object? value) {
    if (value case {
      'name': final String name,
      'latitude': num(),
      'longitude': num(),
    }) {
      spots.putIfAbsent(
        name.trim(),
        () => TripSpot(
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
      spots[place.name.trim()] = TripSpot(group.recommendationType);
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
