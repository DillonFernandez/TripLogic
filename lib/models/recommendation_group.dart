import 'package:trip_logic/models/travel_context.dart';

class RecommendationGroup {
  const RecommendationGroup({
    required this.requestGroupId,
    required this.recommendationType,
    required this.result,
    required this.required,
    this.travellerQuery,
    this.requestedCount,
    this.paged = false,
  });

  factory RecommendationGroup.fromJson(Map<String, dynamic> json) {
    final resultMap = _mapValue(json['result']);

    if (resultMap == null) {
      throw const FormatException(
        'Recommendation group result must be a JSON object.',
      );
    }

    return RecommendationGroup(
      requestGroupId: _requiredString(json, 'requestGroupId'),
      recommendationType:
          _enumByName(
            TravelRequestKind.values,
            _stringValue(json['recommendationType']),
          ) ??
          TravelRequestKind.unknown,
      travellerQuery: _stringValue(json['travellerQuery']),
      requestedCount: _integerValue(json['requestedCount']),
      required: json['required'] != false,
      paged: json['paged'] == true,
      result: RecommendationResult.fromJson(resultMap),
    );
  }

  final String requestGroupId;
  final TravelRequestKind recommendationType;
  final String? travellerQuery;
  final int? requestedCount;
  final bool required;
  final RecommendationResult result;
  final bool paged;

  List<PlaceRecommendation> get visibleRecommendations =>
      paged ? result.topRecommendations : result.allRecommendations;

  bool get isValid {
    return requestGroupId.trim().isNotEmpty &&
        !requestGroupId.contains('/') &&
        recommendationType != TravelRequestKind.unknown &&
        (requestedCount == null || requestedCount! > 0);
  }
}

class RecommendationResult {
  RecommendationResult({
    required this.recommendationType,
    required this.count,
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

  factory RecommendationResult.fromJson(Map<String, dynamic> json) {
    final topRecommendations = _placeRecommendationList(
      json['topRecommendations'],
    );

    final moreRecommendations = _placeRecommendationList(
      json['moreRecommendations'],
    );

    return RecommendationResult(
      recommendationType:
          _enumByName(
            TravelRequestKind.values,
            _stringValue(json['recommendationType']),
          ) ??
          TravelRequestKind.unknown,
      count:
          _integerValue(json['count']) ??
          topRecommendations.length + moreRecommendations.length,
      topRecommendations: topRecommendations,
      moreRecommendations: moreRecommendations,
      message: _stringValue(json['message']),
      searchedPlace: _searchedPlace(_mapValue(json['location'])),
    );
  }

  final TravelRequestKind recommendationType;
  final int count;
  final List<PlaceRecommendation> topRecommendations;
  final List<PlaceRecommendation> moreRecommendations;
  final String? message;

  /// The place that distances are measured from, such as "Weligama".
  final String? searchedPlace;

  List<PlaceRecommendation> get allRecommendations {
    return List<PlaceRecommendation>.unmodifiable([
      ...topRecommendations,
      ...moreRecommendations,
    ]);
  }

  bool get isEmpty {
    return allRecommendations.isEmpty;
  }
}

String? _searchedPlace(Map<String, dynamic>? location) {
  final name = _stringValue(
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
    List<RecommendationPlaceCategory> categories =
        const <RecommendationPlaceCategory>[],
    this.location,
    this.latitude,
    this.longitude,
    this.distanceMeters,
    this.telephone,
    this.website,
    this.route,
    this.weatherSuitability,
    this.forecast,
    this.score,
    this.scoreBreakdown,
    this.explanation,
    this.venueAccessibilityStatus,
    this.constraintChecks = const <RecommendationConstraintCheck>[],
    this.suitabilityWarnings = const <RecommendationWarning>[],
    this.rank,
  }) : categories = List<RecommendationPlaceCategory>.unmodifiable(categories);

  factory PlaceRecommendation.fromJson(Map<String, dynamic> json) {
    final identifier = _stringValue(json['id']) ?? '';
    if (RegExp(r'^[0-9a-fA-F]{24}$').hasMatch(identifier)) {
      return PlaceRecommendation(
        id: identifier,
        name: 'Archived place — search again to refresh',
      );
    }
    final rawCategories = json['categories'];

    final categories = <RecommendationPlaceCategory>[];

    if (rawCategories is List) {
      for (final rawCategory in rawCategories) {
        final categoryMap = _mapValue(rawCategory);

        if (categoryMap == null) {
          continue;
        }

        final category = RecommendationPlaceCategory.fromJson(categoryMap);

        if (category.isValid) {
          categories.add(category);
        }
      }
    }

    final locationMap = _mapValue(json['location']);

    final routeMap = _mapValue(json['route']);

    final weatherSuitabilityMap = _mapValue(json['weatherSuitability']);

    final scoreBreakdownMap = _mapValue(json['scoreBreakdown']);

    return PlaceRecommendation(
      id: _stringValue(json['id']) ?? '',
      name: _stringValue(json['name']) ?? '',
      categories: categories,
      location: locationMap == null
          ? null
          : RecommendationPlaceLocation.fromJson(locationMap),
      latitude: _doubleValue(json['latitude']),
      longitude: _doubleValue(json['longitude']),
      distanceMeters: _integerValue(json['distanceMeters']),
      telephone: _stringValue(json['telephone']),
      website: _stringValue(json['website']),
      route: routeMap == null ? null : RecommendationRoute.fromJson(routeMap),
      weatherSuitability: weatherSuitabilityMap == null
          ? null
          : RecommendationWeatherSuitability.fromJson(weatherSuitabilityMap),
      forecast: forecastDescription(json['weather']),
      score: _doubleValue(json['score']),
      scoreBreakdown: scoreBreakdownMap == null
          ? null
          : RecommendationScoreBreakdown.fromJson(scoreBreakdownMap),
      explanation: _stringValue(json['explanation']),
      venueAccessibilityStatus: _stringValue(
        _mapValue(json['venueAccessibility'])?['status'],
      ),
      constraintChecks: List.unmodifiable(
        (json['constraintEvidence'] is List
                ? json['constraintEvidence'] as List
                : const [])
            .map(_mapValue)
            .whereType<Map<String, dynamic>>()
            .map(RecommendationConstraintCheck.fromJson),
      ),
      suitabilityWarnings: List.unmodifiable(
        (json['suitabilityWarnings'] is List
                ? json['suitabilityWarnings'] as List
                : const [])
            .map(_mapValue)
            .whereType<Map<String, dynamic>>()
            .map(RecommendationWarning.fromJson)
            .where(
              (warning) =>
                  warning.message.isNotEmpty && !_isRetiredHours(warning.message),
            ),
      ),
      rank: _integerValue(json['rank']),
    );
  }

  final String id;
  final String name;
  final List<RecommendationPlaceCategory> categories;
  final RecommendationPlaceLocation? location;

  final double? latitude;
  final double? longitude;
  final int? distanceMeters;

  final String? telephone;
  final String? website;

  final RecommendationRoute? route;

  final RecommendationWeatherSuitability? weatherSuitability;
  final String? forecast;

  final double? score;
  final RecommendationScoreBreakdown? scoreBreakdown;

  final String? explanation;
  final String? venueAccessibilityStatus;
  final List<RecommendationConstraintCheck> constraintChecks;
  final List<RecommendationWarning> suitabilityWarnings;
  final int? rank;

  bool get isValid {
    return id.trim().isNotEmpty && name.trim().isNotEmpty;
  }

  bool get hasCoordinates {
    return latitude != null && longitude != null;
  }
}

class RecommendationWarning {
  const RecommendationWarning(this.status, this.message, this.evidence);

  factory RecommendationWarning.fromJson(Map<String, dynamic> json) =>
      RecommendationWarning(
        _stringValue(json['status']) ?? 'unknown',
        _stringValue(json['message']) ?? '',
        _stringValue(json['evidence']) ?? '',
      );

  final String status;
  final String message;
  final String evidence;
}

class RecommendationConstraintCheck {
  const RecommendationConstraintCheck(this.kind, this.strength, this.status);

  factory RecommendationConstraintCheck.fromJson(Map<String, dynamic> json) {
    return RecommendationConstraintCheck(
      _stringValue(json['kind']),
      _stringValue(json['strength']),
      _stringValue(json['status']),
    );
  }

  final String? kind;
  final String? strength;
  final String? status;
}

class RecommendationPlaceCategory {
  const RecommendationPlaceCategory({required this.name, this.id});

  factory RecommendationPlaceCategory.fromJson(Map<String, dynamic> json) {
    return RecommendationPlaceCategory(
      id: _stringValue(json['id']),
      name: _stringValue(json['name']) ?? '',
    );
  }

  final String? id;
  final String name;

  bool get isValid {
    return name.trim().isNotEmpty;
  }
}

class RecommendationPlaceLocation {
  const RecommendationPlaceLocation({
    this.address,
    this.locality,
    this.region,
    this.country,
    this.displayAddress,
  });

  factory RecommendationPlaceLocation.fromJson(Map<String, dynamic> json) {
    return RecommendationPlaceLocation(
      address: _stringValue(json['address']),
      locality: _stringValue(json['locality']),
      region: _stringValue(json['region']),
      country: _stringValue(json['country']),
      displayAddress: _stringValue(json['displayAddress']),
    );
  }

  final String? address;
  final String? locality;
  final String? region;
  final String? country;
  final String? displayAddress;
}

class RecommendationRoute {
  const RecommendationRoute({
    required this.available,
    this.travelMode,
    this.durationMinutes,
    this.distanceKilometres,
    this.availableTimeMinutes,
    this.remainingVisitMinutes,
    this.plannedVisitSeconds,
    this.visitDurationSource,
    this.timeFeasible,
    this.outboundDurationSeconds,
    this.outboundDistanceMeters,
    this.returnDurationSeconds,
  });

  factory RecommendationRoute.fromJson(Map<String, dynamic> json) {
    return RecommendationRoute(
      available: json['available'] == true,
      travelMode: _stringValue(json['travelMode']),
      durationMinutes: _doubleValue(json['durationMinutes']),
      distanceKilometres: _doubleValue(json['distanceKilometres']),
      availableTimeMinutes: _doubleValue(json['availableTimeMinutes']),
      remainingVisitMinutes: _doubleValue(json['remainingVisitMinutes']),
      plannedVisitSeconds: _doubleValue(json['plannedVisitSeconds']),
      visitDurationSource: _stringValue(json['visitDurationSource']),
      timeFeasible: json['timeFeasible'] is bool
          ? json['timeFeasible'] as bool
          : null,
      outboundDurationSeconds: _doubleValue(json['outboundDurationSeconds']),
      outboundDistanceMeters: _doubleValue(json['outboundDistanceMeters']),
      returnDurationSeconds: _doubleValue(json['returnDurationSeconds']),
    );
  }

  final bool available;
  final String? travelMode;

  final double? durationMinutes;
  final double? distanceKilometres;

  final double? availableTimeMinutes;
  final double? remainingVisitMinutes;
  final double? plannedVisitSeconds;
  final String? visitDurationSource;
  final bool? timeFeasible;

  final double? outboundDurationSeconds;
  final double? outboundDistanceMeters;
  final double? returnDurationSeconds;
}

String? forecastDescription(Object? value) {
  final data = _mapValue(value);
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

class RecommendationWeatherSuitability {
  const RecommendationWeatherSuitability({
    this.status,
    this.environment,
    this.riskLevel,
    this.score,
    this.message,
  });

  factory RecommendationWeatherSuitability.fromJson(Map<String, dynamic> json) {
    return RecommendationWeatherSuitability(
      status: _stringValue(json['status']),
      environment: _stringValue(json['environment']),
      riskLevel: _stringValue(json['riskLevel']),
      score: _doubleValue(json['score']),
      message: _stringValue(json['message']),
    );
  }

  final String? status;
  final String? environment;
  final String? riskLevel;
  final double? score;
  final String? message;
}

class RecommendationScoreBreakdown {
  const RecommendationScoreBreakdown({
    this.category,
    this.route,
    this.weather,
    this.travelPartner,
    this.searchRelevance,
  });

  factory RecommendationScoreBreakdown.fromJson(Map<String, dynamic> json) {
    return RecommendationScoreBreakdown(
      category: _doubleValue(json['category']),
      route: _doubleValue(json['route']),
      weather: _doubleValue(json['weather']),
      travelPartner: _doubleValue(json['travelPartner']),
      searchRelevance: _doubleValue(json['searchRelevance']),
    );
  }

  final double? category;
  final double? route;
  final double? weather;
  final double? travelPartner;
  final double? searchRelevance;
}

List<PlaceRecommendation> _placeRecommendationList(dynamic value) {
  if (value is! List) {
    return const <PlaceRecommendation>[];
  }

  final recommendations = <PlaceRecommendation>[];

  for (final rawRecommendation in value) {
    final recommendationMap = _mapValue(rawRecommendation);

    if (recommendationMap == null) {
      continue;
    }

    final recommendation = PlaceRecommendation.fromJson(recommendationMap);

    if (recommendation.isValid) {
      recommendations.add(recommendation);
    }
  }

  return recommendations;
}

String _requiredString(Map<String, dynamic> json, String fieldName) {
  final value = _stringValue(json[fieldName]);

  if (value == null) {
    throw FormatException('$fieldName must be a non-empty string.');
  }

  return value;
}

String? _stringValue(dynamic value) {
  if (value is! String) {
    return null;
  }

  final normalized = value.trim();

  return normalized.isEmpty ? null : normalized;
}

int? _integerValue(dynamic value) {
  if (value is int) {
    return value;
  }

  if (value is num && value.isFinite) {
    final integerValue = value.toInt();

    if (value == integerValue) {
      return integerValue;
    }
  }

  return null;
}

double? _doubleValue(dynamic value) {
  if (value is num && value.isFinite) {
    return value.toDouble();
  }

  return null;
}

/// Older saved chats can still hold opening-hours warnings.
bool _isRetiredHours(String message) => RegExp(
  r'^(?:Opening hours (?:for the proposed day|are listed)|No published opening interval|'
  r'The proposed visit does not fit the published opening hours|'
  r'The estimated arrival is outside a usable opening window)',
).hasMatch(message);

Map<String, dynamic>? _mapValue(dynamic value) {
  if (value is Map<String, dynamic>) {
    return Map<String, dynamic>.from(value);
  }

  if (value is Map) {
    return value.map((key, item) => MapEntry(key.toString(), item));
  }

  return null;
}

T? _enumByName<T extends Enum>(List<T> values, String? name) {
  if (name == null) {
    return null;
  }

  for (final value in values) {
    if (value.name == name) {
      return value;
    }
  }

  return null;
}
