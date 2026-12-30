// Describes the trip details the app needs from a chat.

import 'package:trip_logic/models/json_values.dart';
import 'package:trip_logic/theme/city_photos.dart';

enum TravelRequestKind { attraction, hotel, restaurant, unknown }

class TravelRequestGroup {
  const TravelRequestGroup({
    required this.id,
    required this.hasSearchLocation,
    required this.selectedPlaceIds,
    this.searchPlace,
  });

  /// Reads one search from the trip. Returns null when the stored group is not
  /// a complete request.
  static TravelRequestGroup? fromJson(Map<String, dynamic> json) {
    final id = stringValue(json['id']);
    final kind = TravelRequestKind.values
        .asNameMap()[stringValue(json['kind'])];
    final requestedCount = switch (json['requestedCount']) {
      final num count => count.toInt(),
      _ => null,
    };

    if (id == null ||
        id.contains('/') ||
        kind == null ||
        kind == TravelRequestKind.unknown ||
        stringValue(json['query']) == null ||
        (requestedCount != null && requestedCount <= 0)) {
      return null;
    }

    return TravelRequestGroup(
      id: id,
      hasSearchLocation: json['searchLocation'] is Map,
      searchPlace: _placeName(json['searchLocation']),
      selectedPlaceIds: List.unmodifiable(
        _stringList(json['selectedPlaceIds']),
      ),
    );
  }

  final String id;
  final bool hasSearchLocation;
  final List<String> selectedPlaceIds;
  final String? searchPlace;
}

class TravelContext {
  const TravelContext({
    this.revision = 0,
    this.hasStartingLocation = false,
    this.requestGroups = const <TravelRequestGroup>[],
    this.startingPlace,
    this.photo,
  });

  /// Reads the trip details the app needs. A later group with the same ID
  /// replaces the earlier one.
  factory TravelContext.fromJson(Map<String, dynamic> json) {
    final requestGroups = <String, TravelRequestGroup>{};

    for (final groupMap in mapList(json['requestGroups'])) {
      final group = TravelRequestGroup.fromJson(groupMap);

      if (group != null) {
        requestGroups[group.id] = group;
      }
    }

    return TravelContext(
      revision: switch (json['revision']) {
        final num revision => revision.toInt(),
        _ => 0,
      },
      hasStartingLocation: json['startingLocation'] is Map,
      startingPlace: _placeName(json['startingLocation']),
      requestGroups: List.unmodifiable(requestGroups.values),
      photo: json['destinationImage'] == null
          ? _savedPhoto(json)
          : CityPhoto.byKey(stringValue(json['destinationImage'])),
    );
  }

  final int revision;
  final bool hasStartingLocation;
  final List<TravelRequestGroup> requestGroups;
  final String? startingPlace;

  /// The photo of the trip's destination, shared by every place that shows it.
  final CityPhoto? photo;

  /// The area the trip is about, used to choose its photo.
  String? get destination =>
      requestGroups.map((group) => group.searchPlace).nonNulls.firstOrNull ??
      startingPlace;
}

/// Finds the photo for a trip saved before the server chose one. It belongs to
/// the first planned place, which is never only the start or end of the trip.
CityPhoto? _savedPhoto(Map<String, dynamic> json) {
  final places = [
    for (final group in mapList(json['requestGroups']))
      mapValue(group['searchLocation']) ?? mapValue(json['startingLocation']),
    for (final place in mapList(json['fixedPlaces']))
      if (place['role'] == 'requiredStop') mapValue(place['location']),
  ];
  for (final place in places.nonNulls) {
    final latitude = place['latitude'];
    final longitude = place['longitude'];
    if (place['verified'] != true || latitude is! num || longitude is! num) {
      continue;
    }
    final id = stringValue(place['providerPlaceId']) ?? '';
    return CityPhoto.forPlace(
      name: _placeName(place) ?? '',
      latitude: latitude.toDouble(),
      longitude: longitude.toDouble(),
      isTown:
          place['source'] == 'searched' && !id.startsWith(RegExp('osm:|ov:')),
    );
  }
  return null;
}

/// Reads the short name of a place. The phone's own location has none.
String? _placeName(dynamic value) {
  final name = stringValue(
    mapValue(value)?['displayName'],
  )?.split(RegExp('[,(]')).first.trim();
  return name == null ||
          name.isEmpty ||
          name.toLowerCase().contains('current location')
      ? null
      : name;
}

/// Returns the text values without blanks or repeats, ignoring upper
/// and lower case.
List<String> _stringList(dynamic value) {
  final values = switch (value) {
    final String text => [text],
    final Iterable items => items.whereType<String>(),
    _ => const <String>[],
  };
  final normalizedValues = <String>[];
  final seenValues = <String>{};

  for (final value in values) {
    final normalized = value.trim();

    if (normalized.isNotEmpty && seenValues.add(normalized.toLowerCase())) {
      normalizedValues.add(normalized);
    }
  }

  return normalizedValues;
}
