// Describes a set of recommended places and their details.

import 'package:trip_logic/models/json_values.dart';
import 'package:trip_logic/models/travel_context.dart';

class RecommendationGroup {
  const RecommendationGroup({
    required this.requestGroupId,
    required this.recommendationType,
    required this.result,
    this.travellerQuery,
    this.requestedCount,
    this.paged = false,
  });

  /// Reads one group of place cards. An unknown kind is kept as unknown, so
  /// [isValid] can leave the group out later.
  factory RecommendationGroup.fromJson(Map<String, dynamic> json) {
    final resultMap = mapValue(json['result']);

    if (resultMap == null) {
      throw const FormatException(
        'Recommendation group result must be a JSON object.',
      );
    }

    return RecommendationGroup(
      requestGroupId: requiredString(json, 'requestGroupId'),
      recommendationType:
          TravelRequestKind.values.asNameMap()[stringValue(
            json['recommendationType'],
          )] ??
          TravelRequestKind.unknown,
      travellerQuery: stringValue(json['travellerQuery']),
      requestedCount: integerValue(json['requestedCount']),
      paged: json['paged'] == true,
      result: RecommendationResult.fromJson(resultMap),
    );
  }

  final String requestGroupId;
  final TravelRequestKind recommendationType;
  final String? travellerQuery;
  final int? requestedCount;
  final RecommendationResult result;
  final bool paged;

  /// The cards to show. A paged group shows only its current page, because the
  /// rest comes when the traveller asks for more.
  List<PlaceRecommendation> get visibleRecommendations =>
      paged ? result.topRecommendations : result.allRecommendations;

  /// Whether the group has a usable ID, a known kind and a sensible count.
  bool get isValid {
    return requestGroupId.trim().isNotEmpty &&
        !requestGroupId.contains('/') &&
        recommendationType != TravelRequestKind.unknown &&
        (requestedCount == null || requestedCount! > 0);
  }
}

class RecommendationResult {
  RecommendationResult({
    required List<PlaceRecommendation> topRecommendations,
    required List<PlaceRecommendation> moreRecommendations,
    this.message,
    this.searchedPlace,
  }) : topRecommendations = List<PlaceRecommendation>.unmodifiable(
         topRecommendations,
       ),
       moreRecommendations = List<PlaceRecommendation>.unmodifiable(
         moreRecommendations,
       );

  /// Reads the search result, treating missing card lists as empty.
  factory RecommendationResult.fromJson(Map<String, dynamic> json) {
    final topRecommendations = _placeRecommendationList(
      json['topRecommendations'],
    );

    final moreRecommendations = _placeRecommendationList(
      json['moreRecommendations'],
    );

    return RecommendationResult(
      topRecommendations: topRecommendations,
      moreRecommendations: moreRecommendations,
      message: stringValue(json['message']),
      searchedPlace: _searchedPlace(mapValue(json['location'])),
    );
  }

  final List<PlaceRecommendation> topRecommendations;
  final List<PlaceRecommendation> moreRecommendations;
  final String? message;

  final String? searchedPlace;

  /// The best matches followed by the remaining ones, as a single list.
  List<PlaceRecommendation> get allRecommendations {
    return List<PlaceRecommendation>.unmodifiable([
      ...topRecommendations,
      ...moreRecommendations,
    ]);
  }
}

/// Turns the searched location into a short name for the card heading, without
/// its district or country.
String? _searchedPlace(Map<String, dynamic>? location) {
  final name = stringValue(
    location?['displayName'],
  )?.split(RegExp(r'[,(]')).first.trim();
  return switch (name) {
    null || '' || 'Unknown location' => null,
    'Current location' => 'your location',
    'Approximate current location' => 'your approximate location',
    _ => name,
  };
}

class PlaceRecommendation {
  PlaceRecommendation({
    required this.id,
    required this.name,
    List<String> categories = const <String>[],
    this.displayAddress,
    this.distanceMeters,
    this.route,
    this.weatherMessage,
    this.forecast,
    this.score,
    this.explanation,
    this.venueAccessibilityStatus,
    this.constraintChecks = const <RecommendationConstraintCheck>[],
    this.suitabilityWarnings = const <RecommendationWarning>[],
    this.rank,
    this.latitude,
    this.longitude,
  }) : categories = List<String>.unmodifiable(categories);

  /// Reads one place card. Old cards with a 24-digit ID come from a retired
  /// place provider, so they only show a note to search again.
  factory PlaceRecommendation.fromJson(Map<String, dynamic> json) {
    final identifier = stringValue(json['id']) ?? '';
    if (RegExp(r'^[0-9a-fA-F]{24}$').hasMatch(identifier)) {
      return PlaceRecommendation(
        id: identifier,
        name: 'Archived place — search again to refresh',
      );
    }
    final routeMap = mapValue(json['route']);

    return PlaceRecommendation(
      id: stringValue(json['id']) ?? '',
      name: stringValue(json['name']) ?? '',
      categories: [
        for (final category in mapList(json['categories']))
          ?stringValue(category['name']),
      ],
      displayAddress: stringValue(
        mapValue(json['location'])?['displayAddress'],
      ),
      distanceMeters: integerValue(json['distanceMeters']),
      route: routeMap == null ? null : RecommendationRoute.fromJson(routeMap),
      weatherMessage: stringValue(
        mapValue(json['weatherSuitability'])?['message'],
      ),
      forecast: forecastDescription(json['weather']),
      score: _doubleValue(json['score']),
      explanation: stringValue(json['explanation']),
      venueAccessibilityStatus: stringValue(
        mapValue(json['venueAccessibility'])?['status'],
      ),
      constraintChecks: List.unmodifiable(
        mapList(
          json['constraintEvidence'],
        ).map(RecommendationConstraintCheck.fromJson),
      ),
      suitabilityWarnings: List.unmodifiable(
        mapList(json['suitabilityWarnings'])
            .map(RecommendationWarning.fromJson)
            .where(
              (warning) =>
                  warning.message.isNotEmpty &&
                  !_isRetiredHours(warning.message),
            ),
      ),
      rank: integerValue(json['rank']),
      latitude: _doubleValue(json['latitude']),
      longitude: _doubleValue(json['longitude']),
    );
  }

  final String id;
  final String name;
  final List<String> categories;
  final String? displayAddress;

  final int? distanceMeters;

  final RecommendationRoute? route;

  final String? weatherMessage;
  final String? forecast;

  final double? score;

  final String? explanation;
  final String? venueAccessibilityStatus;
  final List<RecommendationConstraintCheck> constraintChecks;
  final List<RecommendationWarning> suitabilityWarnings;
  final int? rank;
  final double? latitude;
  final double? longitude;

  /// Whether the card has the two things it cannot be shown without, an ID
  /// and a name.
  bool get isValid {
    return id.trim().isNotEmpty && name.trim().isNotEmpty;
  }
}

class RecommendationWarning {
  const RecommendationWarning(this.status, this.message, this.evidence);

  /// Reads a note about something the place does not meet or cannot confirm.
  factory RecommendationWarning.fromJson(Map<String, dynamic> json) =>
      RecommendationWarning(
        stringValue(json['status']) ?? 'unknown',
        stringValue(json['message']) ?? '',
        stringValue(json['evidence']) ?? '',
      );

  final String status;
  final String message;
  final String evidence;
}

class RecommendationConstraintCheck {
  const RecommendationConstraintCheck(this.kind, this.strength, this.status);

  /// Reads how well the place meets one special trip requirement.
  factory RecommendationConstraintCheck.fromJson(Map<String, dynamic> json) {
    return RecommendationConstraintCheck(
      stringValue(json['kind']),
      stringValue(json['strength']),
      stringValue(json['status']),
    );
  }

  final String? kind;
  final String? strength;
  final String? status;
}

class RecommendationRoute {
  const RecommendationRoute({
    required this.available,
    this.travelMode,
    this.suggestedMode,
    this.wheelchairRoute = false,
    this.durationMinutes,
    this.distanceKilometres,
    this.remainingVisitMinutes,
    this.plannedVisitSeconds,
    this.visitDurationSource,
    this.timeFeasible,
    this.outboundDurationSeconds,
    this.outboundDistanceMeters,
    this.originName,
    this.endpointName,
  });

  /// Reads the travel details. Every figure is optional, because the route
  /// service may not have answered.
  factory RecommendationRoute.fromJson(Map<String, dynamic> json) {
    return RecommendationRoute(
      available: json['available'] == true,
      travelMode: stringValue(json['travelMode']),
      suggestedMode: stringValue(json['suggestedMode']),
      wheelchairRoute:
          json['wheelchairRoute'] == true || json['travelMode'] == 'wheelchair',
      durationMinutes: _doubleValue(json['durationMinutes']),
      distanceKilometres: _doubleValue(json['distanceKilometres']),
      remainingVisitMinutes: _doubleValue(json['remainingVisitMinutes']),
      plannedVisitSeconds: _doubleValue(json['plannedVisitSeconds']),
      visitDurationSource: stringValue(json['visitDurationSource']),
      timeFeasible: json['timeFeasible'] is bool
          ? json['timeFeasible'] as bool
          : null,
      outboundDurationSeconds: _doubleValue(json['outboundDurationSeconds']),
      outboundDistanceMeters: _doubleValue(json['outboundDistanceMeters']),
      originName: stringValue(json['originName']),
      endpointName: stringValue(json['endpointName']),
    );
  }

  final bool available;
  final String? travelMode;

  /// A better way to make this one journey, such as walking a short distance
  /// instead of waiting for a bus.
  final String? suggestedMode;
  final bool wheelchairRoute;

  /// How the journey is made, such as "by bus", or null when it is unknown.
  String? get travelLabel => wheelchairRoute
      ? 'by wheelchair'
      : switch (suggestedMode ?? travelMode) {
          null => null,
          'driving' => 'by car',
          'walking' => 'walking',
          final mode => 'by $mode',
        };

  final double? durationMinutes;
  final double? distanceKilometres;

  final double? remainingVisitMinutes;
  final double? plannedVisitSeconds;
  final String? visitDurationSource;
  final bool? timeFeasible;

  final double? outboundDurationSeconds;
  final double? outboundDistanceMeters;

  /// Where the journey starts, and where it ends when that is another place.
  final String? originName;
  final String? endpointName;
}

/// Describes the forecast in one line. Newer replies send the conditions as
/// text, while older saved cards hold only weather codes.
String? forecastDescription(Object? value) {
  final data = mapValue(value);
  if (data == null) return null;
  final descriptions = switch (data['conditions']) {
    final List items => items.whereType<String>().toList(),
    _ => <String>[],
  };
  if (data['weatherCodes'] case final List codes when descriptions.isEmpty) {
    for (final code in codes) {
      final label = switch (code) {
        0 => 'Clear sky',
        1 => 'Mainly clear',
        2 => 'Partly cloudy',
        3 => 'Overcast',
        45 || 48 => 'Fog',
        51 || 53 || 55 => 'Drizzle',
        56 || 57 => 'Freezing drizzle',
        61 || 63 || 65 => 'Rain',
        66 || 67 => 'Freezing rain',
        71 || 73 || 75 || 77 => 'Snow',
        80 || 81 || 82 => 'Rain showers',
        85 || 86 => 'Snow showers',
        95 => 'Thunderstorms',
        96 || 99 => 'Thunderstorms with hail',
        _ => null,
      };
      if (label != null && !descriptions.contains(label)) {
        descriptions.add(label);
      }
    }
  }
  final average = _doubleValue(data['temperatureAverageC']);
  final low = _doubleValue(data['temperatureMinC']);
  final high = _doubleValue(data['temperatureMaxC']);
  final chance = _doubleValue(data['precipitationProbabilityMax']);
  final parts = <String>[
    if (descriptions.isNotEmpty) descriptions.join(', '),
    if (average != null && average.isFinite)
      'Average ${average.toStringAsFixed(1)} °C'
    else if (low != null && high != null && low.isFinite && high.isFinite)
      low == high
          ? '${low.toStringAsFixed(1)} °C'
          : '${low.toStringAsFixed(1)}–${high.toStringAsFixed(1)} °C',
    if (chance != null && chance >= 0 && chance <= 100)
      'Up to ${chance.round()}% precipitation chance',
  ];
  return parts.isEmpty ? null : parts.join(' · ');
}

/// Reads a list of place cards and leaves out the ones that cannot be shown.
List<PlaceRecommendation> _placeRecommendationList(dynamic value) => mapList(
  value,
).map(PlaceRecommendation.fromJson).where((place) => place.isValid).toList();

/// Returns a decimal number, or null when the value is not a normal number.
double? _doubleValue(dynamic value) {
  if (value is num && value.isFinite) {
    return value.toDouble();
  }

  return null;
}

/// Whether a saved warning is about opening hours, which older chats can still
/// hold although the app no longer shows them.
bool _isRetiredHours(String message) => RegExp(
  r'^(?:Opening hours (?:for the proposed day|are listed)|No published opening interval|'
  r'The proposed visit does not fit the published opening hours|'
  r'The estimated arrival is outside a usable opening window)',
).hasMatch(message);
