// Shows recommended places as cards in the chat.

import 'package:flutter/material.dart';
import 'package:trip_logic/models/recommendation_group.dart';
import 'package:trip_logic/models/travel_context.dart';
import 'package:trip_logic/services/beach_photos.dart';
import 'package:trip_logic/services/place_photos.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/widgets/place_photo.dart';
import 'package:trip_logic/widgets/trip_arc.dart';
import 'package:trip_logic/widgets/trip_forecast_card.dart';
import 'package:trip_logic/widgets/trip_spots.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class RecommendationGroupView extends StatelessWidget {
  const RecommendationGroupView({
    super.key,
    required this.group,
    this.selectedPlaceIds = const <String>{},
  });

  final RecommendationGroup group;
  final Set<String> selectedPlaceIds;

  /// Builds the title with the number of places, then one card for each place.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final places = group.visibleRecommendations;
    final title = _groupTitle(group.recommendationType);

    if (places.isEmpty) {
      return Padding(
        padding: const EdgeInsets.only(left: 40),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Semantics(
              header: true,
              child: Text(title, style: text.titleMedium),
            ),
            if (group.travellerQuery != null) ...[
              const SizedBox(height: 2),
              Text(group.travellerQuery!, style: text.bodySmall),
            ],
            const SizedBox(height: 12),
            TripCard(
              padding: const EdgeInsets.all(16),
              child: Row(
                children: [
                  Container(
                    width: 46,
                    height: 46,
                    decoration: BoxDecoration(
                      color: TripColors.of(context).messageTint,
                      shape: BoxShape.circle,
                    ),
                    child: Icon(
                      TripIcons.binoculars,
                      size: 21,
                      color: TripColors.of(context).link,
                    ),
                  ),
                  const SizedBox(width: 14),
                  Expanded(
                    child: Text(
                      group.result.message ??
                          'No matching recommendations were found.',
                      style: text.titleSmall,
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      );
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        TripSectionTitle(
          title,
          subtitle: [
            ?group.travellerQuery,
            group.travellerQuery == null
                ? '${places.length} ${places.length == 1 ? 'place' : 'places'}'
                : '${places.length}',
          ].join(' · '),
        ),
        const SizedBox(height: 16),
        for (final (index, place) in places.indexed) ...[
          if (index > 0)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 24),
              child: Divider(),
            ),
          _PlaceCard(
            place: place,
            searchedPlace: group.result.searchedPlace,
            kind: group.recommendationType,
            selected: selectedPlaceIds.contains(place.id),
          ),
        ],
      ],
    );
  }
}

class _PlaceCard extends StatelessWidget {
  const _PlaceCard({
    required this.place,
    required this.searchedPlace,
    required this.kind,
    required this.selected,
  });

  final PlaceRecommendation place;
  final String? searchedPlace;
  final TravelRequestKind kind;
  final bool selected;

  /// Builds the card of one place with its photo, figures, forecast and
  /// warnings. Rows without data are left out.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final route = place.route;
    final weather = place.weatherSuitability;
    final categories = place.categories
        .map((category) => category.name)
        .where((name) => name.trim().isNotEmpty)
        .join(' · ');
    final (description, fine) = _cardDescription(place, kind);
    final remaining = route?.remainingVisitMinutes;

    final details = <(IconData, String)>[
      if (place.location?.displayAddress case final address?)
        (TripIcons.place, address),
      if (_routeKilometres(place) == null)
        (TripIcons.route, _distanceDescription(place, searchedPlace)),
      if (remaining != null)
        (
          TripIcons.clock,
          remaining < 1
              ? 'No time left for the visit'
              : '${remaining.round()} minutes left for the visit',
        ),
      if (place.forecast case final forecast?)
        (weatherIcon(forecast), 'Visit forecast: $forecast')
      else if (weather?.message case final message?)
        (TripIcons.cloud, message),
    ];

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        ClipRRect(
          borderRadius: AppRadii.photoAll,
          child: AspectRatio(
            aspectRatio: 372 / 210,
            child: Stack(
              fit: StackFit.expand,
              children: [
                PlacePhotoView(
                  place: PlaceQuery(
                    place.name,
                    latitude: place.latitude,
                    longitude: place.longitude,
                    address: place.location?.displayAddress,
                  ),
                  icon: placeIcon(kind, categories),
                  nearbyBeach:
                      kind == TravelRequestKind.attraction &&
                      isOpenBeach(place.name, categories),
                  large: true,
                  showCredit: true,
                ),
                if (place.rank case final rank?)
                  Positioned(
                    left: 14,
                    top: 14,
                    child: Semantics(
                      label: 'Number $rank',
                      excludeSemantics: true,
                      child: TripGlass(
                        shape: BoxShape.circle,
                        child: SizedBox.square(
                          dimension: 36,
                          child: Center(
                            child: Text('$rank', style: text.titleSmall),
                          ),
                        ),
                      ),
                    ),
                  ),
                if (selected)
                  Positioned(
                    right: 12,
                    top: 14,
                    child: TripGlass(
                      child: Padding(
                        padding: const EdgeInsets.fromLTRB(9, 8, 14, 8),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Container(
                              width: 20,
                              height: 20,
                              decoration: const BoxDecoration(
                                color: AppColors.primary,
                                shape: BoxShape.circle,
                              ),
                              child: const Icon(
                                TripIcons.check,
                                size: 12,
                                color: AppColors.white,
                              ),
                            ),
                            const SizedBox(width: 8),
                            Text('Selected', style: text.labelMedium),
                          ],
                        ),
                      ),
                    ),
                  ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 14),
        Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Semantics(
                    header: true,
                    child: Text(place.name, style: text.titleLarge),
                  ),
                  if (categories.isNotEmpty) ...[
                    const SizedBox(height: 3),
                    Text(categories, style: text.bodySmall),
                  ],
                ],
              ),
            ),
            if (place.score case final score?) ...[
              const SizedBox(width: 12),
              _MatchScore(score: score),
            ],
          ],
        ),
        if (_metrics(route) case final metrics when metrics.isNotEmpty) ...[
          const SizedBox(height: 14),
          _Metrics(metrics),
        ],
        const SizedBox(height: 14),
        for (final (index, (icon, line)) in details.indexed) ...[
          if (index > 0) const SizedBox(height: 8),
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Padding(
                padding: const EdgeInsets.only(top: 1),
                child: Icon(icon, size: 18, color: colors.secondaryText),
              ),
              const SizedBox(width: 11),
              Expanded(child: Text(line, style: text.bodySmall)),
            ],
          ),
        ],
        if (description != null) ...[
          const SizedBox(height: 10),
          TripStatusLine(
            description,
            status: fine ? AppStatus.success : AppStatus.warning,
            markSize: 18,
          ),
        ],
        if (place.suitabilityWarnings.isNotEmpty) ...[
          const SizedBox(height: 14),
          TripCard(
            color: colors.warningTint,
            radius: AppRadii.fieldAll,
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('Suitability warnings', style: text.titleSmall),
                for (final warning in place.suitabilityWarnings) ...[
                  const SizedBox(height: 6),
                  Text(
                    warning.evidence.isEmpty
                        ? warning.message
                        : '${warning.message}\nSource: ${warning.evidence}',
                    style: text.bodySmall?.copyWith(color: colors.text),
                  ),
                ],
              ],
            ),
          ),
        ],
      ],
    );
  }
}

class _MatchScore extends StatelessWidget {
  const _MatchScore({required this.score});

  final double score;

  /// Builds the arc with the score below it, read out as one sentence.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Semantics(
      label: 'Match score: ${score.toStringAsFixed(1)}',
      excludeSemantics: true,
      child: Column(
        children: [
          SizedBox(
            width: 62,
            height: 34,
            child: Stack(
              children: [
                Positioned.fill(
                  child: ShareArc(
                    share: score / 100,
                    width: 5,
                    rest: TripColors.of(context).surface3,
                  ),
                ),
                Positioned(
                  left: 0,
                  right: 0,
                  bottom: 0,
                  child: Text(
                    score.toStringAsFixed(1),
                    textAlign: TextAlign.center,
                    textScaler: TextScaler.noScaling,
                    style: text.titleSmall?.copyWith(height: 1.1),
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 4),
          Text('Match score', style: text.labelSmall),
        ],
      ),
    );
  }
}

class _Metrics extends StatelessWidget {
  const _Metrics(this.metrics);

  final List<(String, String, String)> metrics;

  /// Builds up to three figures next to each other with lines between them.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    return IntrinsicHeight(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (final (index, (value, unit, label)) in metrics.indexed) ...[
            if (index > 0) ...[
              VerticalDivider(width: 1, color: colors.separator),
              const SizedBox(width: 15),
            ],
            Expanded(
              child: MergeSemantics(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text.rich(
                      TextSpan(
                        text: value,
                        children: [
                          TextSpan(
                            text: unit,
                            style: text.bodySmall?.copyWith(height: 1.2),
                          ),
                        ],
                      ),
                      style: text.titleMedium,
                    ),
                    const SizedBox(height: 2),
                    Text(label, style: text.labelSmall),
                  ],
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

/// The three main figures of the route, leaving out what is not known.
List<(String, String, String)> _metrics(RecommendationRoute? route) {
  if (route == null) return const [];
  final kilometres = route.distanceKilometres;
  final minutes = route.durationMinutes;
  final visit = route.plannedVisitSeconds;
  return [
    if (route.available &&
        kilometres != null &&
        kilometres.isFinite &&
        kilometres >= 0)
      (kilometres.toStringAsFixed(1), ' km', 'Route distance'),
    if (route.available && minutes != null)
      (
        minutes.round() < 1 ? 'Under 1' : '${minutes.round()}',
        ' min',
        route.travelMode == null ? 'Travel time' : 'By ${route.travelMode}',
      ),
    if (visit != null && visit.isFinite && visit > 0)
      (
        '${(visit / 60).round()}',
        ' min',
        route.visitDurationSource == 'traveller'
            ? 'Your visit'
            : 'Estimated visit',
      ),
  ];
}

/// Sums up what matters most about a place in fewer than 50 words, starting
/// with access and dietary needs. The second value tells whether everything in
/// it is good news.
(String?, bool) _cardDescription(
  PlaceRecommendation place,
  TravelRequestKind kind,
) {
  final notes = <String>[];
  var fine = true;

  /// Adds one note and remembers whether it needs attention.
  void note(String text, {bool good = false}) {
    notes.add(text);
    fine &= good;
  }

  final route = place.route;
  switch (place.venueAccessibilityStatus) {
    case 'supported':
      note('Venue evidence supports your access needs.', good: true);
    case 'limited':
      note('Venue accessibility is limited or partly verified.');
    case 'unsuitable':
      note('A documented venue barrier conflicts with your needs.');
    case 'unknown':
      note('Venue accessibility is unverified.');
    default:
      if (route?.travelMode == 'wheelchair') {
        note('Venue accessibility is unverified.');
      }
  }
  final evidence = place.explanation?.toLowerCase() ?? '';
  if (kind == TravelRequestKind.restaurant &&
      (evidence.contains('dietary suitability') ||
          evidence.contains('allergy safety'))) {
    note('Dietary suitability is unverified. Check with the venue.');
  }
  if (route?.timeFeasible == false) {
    note('The estimated visit and travel exceed your available time.');
  }

  for (final strength in ['required', 'preferred']) {
    final checks = place.constraintChecks.where(
      (check) => check.strength == strength,
    );
    if (checks.isEmpty) continue;
    if (checks.any((check) => check.status == 'conflict')) {
      note('Falls outside a $strength constraint.');
    } else if (checks.any((check) => check.status != 'met')) {
      note('Some $strength details could not be verified.');
    } else {
      note('Meets your $strength constraints.', good: true);
    }
  }

  final metrics = <String>[];
  final seconds = route?.outboundDurationSeconds;
  final metres = route?.outboundDistanceMeters;
  for (final check in place.constraintChecks) {
    if (check.status != 'met' && check.status != 'conflict') continue;
    if (check.kind == 'travelTimeLimit' && seconds != null) {
      metrics.add(
        seconds < 60 ? 'under a minute' : '${(seconds / 60).round()} min',
      );
    }
    if (check.kind == 'travelDistanceLimit' && metres != null) {
      metrics.add('${(metres / 1000).toStringAsFixed(2)} km');
    }
  }
  if (metrics.isNotEmpty) {
    note('One-way estimate ${metrics.toSet().join(', ')}.', good: true);
  }
  if (route?.timeFeasible == true && place.constraintChecks.isEmpty) {
    note('The estimated visit and travel fit your available time.', good: true);
  }
  if (evidence.contains('could not verify these requested details')) {
    note('Some requested venue details are unverified.');
  }
  if (notes.isEmpty) return (null, true);

  final visible = <String>[];
  var words = 0;
  for (final line in notes) {
    final count = line.split(RegExp(r'\s+')).length;
    if (words + count < 50) {
      visible.add(line);
      words += count;
    }
  }
  return (visible.join(' '), fine);
}

/// The heading for each kind of place.
String _groupTitle(TravelRequestKind kind) => switch (kind) {
  TravelRequestKind.attraction => 'Attraction recommendations',
  TravelRequestKind.hotel => 'Hotel recommendations',
  TravelRequestKind.restaurant => 'Restaurant recommendations',
  TravelRequestKind.unknown => 'Recommendations',
};

/// The real route distance, or null when there is no usable route.
double? _routeKilometres(PlaceRecommendation place) {
  final distance = place.route?.distanceKilometres;
  return place.route?.available == true &&
          distance != null &&
          distance.isFinite &&
          distance >= 0
      ? distance
      : null;
}

/// Gives the straight distance and says where it was measured from. It is only
/// used when no route distance is known.
String _distanceDescription(PlaceRecommendation place, String? searchedPlace) {
  final metres = place.distanceMeters;
  if (metres == null || metres < 0) return 'Distance: Not available';
  final distance = metres < 1000
      ? '$metres m'
      : '${(metres / 1000).toStringAsFixed(1)} km';
  return '$distance from ${searchedPlace ?? 'the search area'}';
}
