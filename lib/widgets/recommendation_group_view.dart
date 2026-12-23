import 'package:flutter/material.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/models/recommendation_group.dart';
import 'package:trip_logic/models/travel_context.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class RecommendationGroupView extends StatelessWidget {
  const RecommendationGroupView({
    super.key,
    required this.group,
    this.selectedPlaceIds = const <String>{},
  });

  final RecommendationGroup group;
  final Set<String> selectedPlaceIds;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final dark = theme.brightness == Brightness.dark;
    final recommendations = group.visibleRecommendations;

    return Padding(
      padding: const EdgeInsets.only(top: 14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              TripIconTile(
                icon: _groupIcon(group.recommendationType),
                size: 40,
                color: dark ? AppTheme.onAccent : colors.onPrimary,
                background: dark ? AppTheme.accent : colors.primary,
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      _groupTitle(group.recommendationType),
                      style: theme.textTheme.titleLarge?.copyWith(fontSize: 18),
                    ),
                    if (group.travellerQuery != null) ...[
                      const SizedBox(height: 2),
                      Text(
                        group.travellerQuery!,
                        style: theme.textTheme.bodySmall,
                      ),
                    ],
                  ],
                ),
              ),
              if (recommendations.any(
                (place) =>
                    place.id.startsWith('ov:') || place.id.startsWith('osm:'),
              ))
                IconButton(
                  tooltip: 'Place data and licences',
                  icon: const Icon(Icons.info_outline, size: 20),
                  onPressed: () => showDialog<void>(
                    context: context,
                    builder: (context) => AlertDialog(
                      title: const Text('Place data'),
                      content: const SingleChildScrollView(
                        child: SelectableText(
                          'Overture Maps Foundation\nCDLA-Permissive-2.0 and CC0-1.0\n'
                          'https://docs.overturemaps.org/attribution/\n\n'
                          '© OpenStreetMap contributors · ODbL 1.0\n'
                          'https://www.openstreetmap.org/copyright\n'
                          'Sri Lanka extract by Geofabrik. Records were filtered, '
                          'categorised and deduplicated.\n\n'
                          'Download the data and licence terms\n'
                          'https://github.com/DillonFernandez/TripLogic/tree/main/backend/data/places-20261222',
                        ),
                      ),
                      actions: [
                        TextButton(
                          onPressed: () => Navigator.pop(context),
                          child: const Text('Close'),
                        ),
                      ],
                    ),
                  ),
                ),
              if (recommendations.isNotEmpty) ...[
                const SizedBox(width: 10),
                Container(
                  constraints: const BoxConstraints(minWidth: 32),
                  padding: const EdgeInsets.symmetric(
                    horizontal: 10,
                    vertical: 6,
                  ),
                  decoration: BoxDecoration(
                    color: colors.surfaceContainerHigh,
                    borderRadius: AppRadii.pillAll,
                  ),
                  child: Text(
                    '${recommendations.length}',
                    textAlign: TextAlign.center,
                    style: theme.textTheme.labelLarge,
                  ),
                ),
              ],
            ],
          ),
          const SizedBox(height: 12),
          if (recommendations.isEmpty)
            Container(
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(
                color: _placeCardColor(colors),
                borderRadius: AppRadii.mediumAll,
              ),
              child: Row(
                children: [
                  Icon(
                    Icons.travel_explore_rounded,
                    size: 20,
                    color: colors.onSurfaceVariant,
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      group.result.message ??
                          'No matching recommendations were found.',
                      style: theme.textTheme.bodyMedium,
                    ),
                  ),
                ],
              ),
            )
          else
            for (final recommendation in recommendations) ...[
              _PlaceRecommendationCard(
                recommendation: recommendation,
                kind: group.recommendationType,
                selected: selectedPlaceIds.contains(recommendation.id),
              ),
              if (recommendation != recommendations.last)
                const SizedBox(height: 12),
            ],
        ],
      ),
    );
  }
}

Color _placeCardColor(ColorScheme colors) =>
    colors.brightness == Brightness.dark
    ? colors.surfaceContainerHigh
    : colors.surface;

Color _placeDetailColor(ColorScheme colors) =>
    colors.brightness == Brightness.dark
    ? colors.surfaceContainerLow
    : AppTheme.card(colors);

class _PlaceRecommendationCard extends StatelessWidget {
  const _PlaceRecommendationCard({
    required this.recommendation,
    required this.kind,
    required this.selected,
  });

  final PlaceRecommendation recommendation;
  final TravelRequestKind kind;
  final bool selected;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final route = recommendation.route;
    final weather = recommendation.weatherSuitability;

    final categoryNames = recommendation.categories
        .map((category) => category.name)
        .where((name) => name.trim().isNotEmpty)
        .toList();

    final details = <Widget>[
      if (recommendation.location?.displayAddress != null)
        _InformationRow(
          icon: Icons.location_on_outlined,
          text: recommendation.location!.displayAddress!,
        ),
      _InformationRow(
        icon: Icons.access_time_rounded,
        text: _hoursDescription(recommendation.hours),
      ),
      _InformationRow(
        icon: Icons.straighten_rounded,
        text: _distanceDescription(recommendation),
      ),
      if (route != null && route.available)
        _InformationRow(
          icon: Icons.route_outlined,
          text: _routeDescription(route),
        ),
      if (route?.remainingVisitMinutes != null)
        _InformationRow(
          icon: Icons.schedule_outlined,
          text:
              '${route!.remainingVisitMinutes!.round()} '
              'minutes remain for the visit',
        ),
      if (route?.plannedVisitSeconds case final seconds?
          when seconds.isFinite && seconds > 0)
        _InformationRow(
          icon: Icons.timelapse_rounded,
          text:
              '${route?.visitDurationSource == 'traveller' ? 'Your visit duration' : 'Estimated visit duration'}: '
              '${(seconds / 60).round()} min',
        ),
      if (recommendation.forecast case final forecast?)
        _InformationRow(
          icon: _weatherIcon(weather?.status),
          status: _weatherStatus(weather?.status),
          text: 'Visit forecast: $forecast',
        ),
      if (weather?.message != null)
        _InformationRow(
          icon: _weatherIcon(weather!.status),
          status: _weatherStatus(weather.status),
          text: weather.message!,
        ),
    ];

    final description = _cardDescription(recommendation, kind);
    final warningColor = AppStatus.warning.background(theme.brightness);

    return Card(
      margin: EdgeInsets.zero,
      clipBehavior: Clip.antiAlias,
      color: _placeCardColor(colors),
      shape: RoundedRectangleBorder(
        borderRadius: AppRadii.largeAll,
        side: selected
            ? BorderSide(color: AppTheme.brandText(colors), width: 1.8)
            : BorderSide(color: AppTheme.subtleBorder(colors)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (recommendation.rank != null) ...[
                  Container(
                    width: 36,
                    height: 36,
                    alignment: Alignment.center,
                    decoration: const BoxDecoration(
                      color: AppTheme.accent,
                      shape: BoxShape.circle,
                    ),
                    child: Text(
                      '${recommendation.rank}',
                      style: theme.textTheme.titleMedium?.copyWith(
                        fontFamily: AppTheme.displayFont,
                        color: AppTheme.onAccent,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                  const SizedBox(width: 12),
                ],
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Padding(
                        padding: const EdgeInsets.only(top: 6),
                        child: Text(
                          recommendation.name,
                          style: theme.textTheme.titleLarge?.copyWith(
                            fontSize: 17.5,
                          ),
                        ),
                      ),
                      if (selected || recommendation.score != null) ...[
                        const SizedBox(height: 8),
                        Wrap(
                          spacing: 6,
                          runSpacing: 6,
                          children: [
                            if (selected)
                              const TripTag(
                                label: 'Selected',
                                icon: Icons.check_circle_rounded,
                                tone: TripTagTone.primary,
                                dense: true,
                              ),
                            if (recommendation.score != null)
                              TripTag(
                                label:
                                    'Match score: '
                                    '${recommendation.score!.toStringAsFixed(1)}',
                                icon: Icons.auto_awesome_rounded,
                                dense: true,
                              ),
                          ],
                        ),
                      ],
                    ],
                  ),
                ),
              ],
            ),
            if (categoryNames.isNotEmpty) ...[
              const SizedBox(height: 12),
              Wrap(
                spacing: 6,
                runSpacing: 6,
                children: [
                  for (final category in categoryNames)
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 10,
                        vertical: 5,
                      ),
                      decoration: BoxDecoration(
                        color: _placeDetailColor(colors),
                        borderRadius: AppRadii.pillAll,
                        border: Border.all(
                          color: AppTheme.subtleBorder(colors),
                        ),
                      ),
                      child: Text(
                        category,
                        style: theme.textTheme.labelMedium?.copyWith(
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                ],
              ),
            ],
            const SizedBox(height: 12),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.fromLTRB(10, 10, 12, 10),
              decoration: BoxDecoration(
                color: _placeDetailColor(colors),
                borderRadius: AppRadii.mediumAll,
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  for (var index = 0; index < details.length; index++) ...[
                    if (index > 0) const SizedBox(height: 8),
                    details[index],
                  ],
                ],
              ),
            ),
            if (description != null) ...[
              const SizedBox(height: 12),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.fromLTRB(12, 10, 12, 10),
                decoration: BoxDecoration(
                  color: colors.brightness == Brightness.dark
                      ? colors.primaryContainer
                      : colors.surfaceContainerHigh,
                  borderRadius: AppRadii.mediumAll,
                ),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Padding(
                      padding: const EdgeInsets.only(top: 1),
                      child: Icon(
                        Icons.tips_and_updates_outlined,
                        size: 17,
                        color: colors.brightness == Brightness.dark
                            ? colors.onPrimaryContainer
                            : AppColors.forestInk,
                      ),
                    ),
                    const SizedBox(width: 9),
                    Expanded(
                      child: Text(
                        description,
                        style: theme.textTheme.bodySmall?.copyWith(
                          color: colors.brightness == Brightness.dark
                              ? colors.onPrimaryContainer
                              : AppColors.forestInk,
                          height: 1.45,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ],
            if (recommendation.suitabilityWarnings.isNotEmpty) ...[
              const SizedBox(height: 12),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: Color.alphaBlend(
                    warningColor.withValues(alpha: .12),
                    _placeDetailColor(colors),
                  ),
                  borderRadius: AppRadii.mediumAll,
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Suitability warnings',
                      style: theme.textTheme.titleSmall,
                    ),
                    for (final warning
                        in recommendation.suitabilityWarnings) ...[
                      const SizedBox(height: 8),
                      _InformationRow(
                        icon: warning.status == 'unknown'
                            ? Icons.info_outline
                            : Icons.warning_amber_rounded,
                        status: AppStatus.warning,
                        text: warning.evidence.isEmpty
                            ? warning.message
                            : '${warning.message}\nEvidence: ${warning.evidence}',
                      ),
                    ],
                  ],
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

String? _cardDescription(PlaceRecommendation place, TravelRequestKind kind) {
  final notes = <String>[];
  final route = place.route;
  final access = switch (place.venueAccessibilityStatus) {
    'supported' => 'Venue evidence supports your access needs.',
    'limited' => 'Venue accessibility is limited or partly verified.',
    'unsuitable' => 'A documented venue barrier conflicts with your needs.',
    'unknown' => 'Venue accessibility is unverified.',
    _ when route?.travelMode == 'wheelchair' =>
      'Venue accessibility is unverified.',
    _ => null,
  };
  if (access != null) notes.add(access);
  final evidence = place.explanation?.toLowerCase() ?? '';
  if (kind == TravelRequestKind.restaurant &&
      (evidence.contains('dietary suitability') ||
          evidence.contains('allergy safety'))) {
    notes.add('Dietary suitability is unverified. Check with the venue.');
  }
  if (route?.timeFeasible == false) {
    notes.add('The estimated visit and travel exceed your available time.');
  }

  for (final strength in ['required', 'preferred']) {
    final checks = place.constraintChecks.where(
      (check) => check.strength == strength,
    );
    if (checks.isEmpty) continue;
    if (checks.any((check) => check.status == 'conflict')) {
      notes.add('Falls outside a $strength constraint.');
    } else if (checks.any((check) => check.status != 'met')) {
      notes.add('Some $strength details could not be verified.');
    } else {
      notes.add('Meets your $strength constraints.');
    }
  }

  final metrics = <String>[];
  final seconds = route?.outboundDurationSeconds;
  final metres = route?.outboundDistanceMeters;
  for (final check in place.constraintChecks) {
    if (check.status != 'met' && check.status != 'conflict') continue;
    if (check.kind == 'travelTimeLimit' && seconds != null) {
      metrics.add('${(seconds / 60).round()} min');
    }
    if (check.kind == 'travelDistanceLimit' && metres != null) {
      metrics.add('${(metres / 1000).toStringAsFixed(2)} km');
    }
  }
  if (metrics.isNotEmpty) {
    notes.add('One-way estimate ${metrics.toSet().join(', ')}.');
  }
  if (route?.timeFeasible == true && place.constraintChecks.isEmpty) {
    notes.add('The estimated visit and travel fit your available time.');
  }
  if (evidence.contains('could not verify these requested details')) {
    notes.add('Some requested venue details are unverified.');
  }
  if (notes.isEmpty) return null;

  final visible = <String>[];
  var words = 0;
  for (final note in notes) {
    final count = note.split(RegExp(r'\s+')).length;
    if (words + count < 50) {
      visible.add(note);
      words += count;
    }
  }
  return visible.join(' ');
}

class _InformationRow extends StatelessWidget {
  const _InformationRow({required this.icon, required this.text, this.status});

  final IconData icon;
  final String text;
  final AppStatus? status;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final statusColor = status?.background(theme.brightness);

    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Container(
          width: 28,
          height: 28,
          decoration: BoxDecoration(
            color:
                statusColor?.withValues(alpha: .14) ??
                AppTheme.controlSurface(colors),
            borderRadius: AppRadii.smallAll,
          ),
          child: Icon(
            icon,
            size: 16,
            color: statusColor ?? colors.onSurfaceVariant,
          ),
        ),
        const SizedBox(width: 10),
        Expanded(
          child: Padding(
            padding: const EdgeInsets.only(top: 5),
            child: Text(
              text,
              style: theme.textTheme.bodySmall?.copyWith(height: 1.4),
            ),
          ),
        ),
      ],
    );
  }
}

String _groupTitle(TravelRequestKind kind) {
  switch (kind) {
    case TravelRequestKind.attraction:
      return 'Attraction recommendations';
    case TravelRequestKind.hotel:
      return 'Hotel recommendations';
    case TravelRequestKind.restaurant:
      return 'Restaurant recommendations';
    case TravelRequestKind.unknown:
      return 'Recommendations';
  }
}

IconData _groupIcon(TravelRequestKind kind) {
  switch (kind) {
    case TravelRequestKind.attraction:
      return Icons.attractions_outlined;
    case TravelRequestKind.hotel:
      return Icons.hotel_outlined;
    case TravelRequestKind.restaurant:
      return Icons.restaurant_outlined;
    case TravelRequestKind.unknown:
      return Icons.place_outlined;
  }
}

String _routeDescription(RecommendationRoute route) {
  final parts = <String>[];

  if (route.durationMinutes != null) {
    parts.add('${route.durationMinutes!.round()} minutes');
  }

  if (route.travelMode != null) {
    parts.add('by ${route.travelMode}');
  }

  if (parts.isEmpty) {
    return 'Route information available';
  }

  return parts.join(' · ');
}

String _hoursDescription(RecommendationOpeningHours? hours) {
  if (hours == null) {
    return 'Hours: Not available';
  }

  final display = hours.display;

  if (display != null) {
    return 'Hours: $display';
  }

  if (hours.regular.isEmpty) {
    return 'Hours: Not available';
  }

  final intervalsByDay = <int, List<RecommendationOpeningInterval>>{};

  for (final interval in hours.regular) {
    intervalsByDay.putIfAbsent(interval.day, () => []).add(interval);
  }

  final daySchedules = <String>[];

  for (final day in intervalsByDay.keys.toList()..sort()) {
    final intervals = intervalsByDay[day]!;
    final schedule = intervals.map(_openingIntervalDescription).join(', ');
    daySchedules.add('${_weekdayName(day)} $schedule');
  }

  return 'Hours: ${daySchedules.join('; ')}';
}

String _openingIntervalDescription(RecommendationOpeningInterval interval) {
  if (interval.allDay == true) {
    return 'Open 24 hours';
  }

  final overnightLabel = interval.overnight == true ? ' (next day)' : '';

  return '${interval.openingTime}–${interval.closingTime}$overnightLabel';
}

String _weekdayName(int day) {
  return switch (day) {
    1 => 'Mon',
    2 => 'Tue',
    3 => 'Wed',
    4 => 'Thu',
    5 => 'Fri',
    6 => 'Sat',
    7 => 'Sun',
    _ => '',
  };
}

String _distanceDescription(PlaceRecommendation recommendation) {
  final routeDistance = recommendation.route?.distanceKilometres;

  if (recommendation.route?.available == true &&
      routeDistance != null &&
      routeDistance.isFinite &&
      routeDistance >= 0) {
    return 'Route distance: ${routeDistance.toStringAsFixed(1)} km';
  }

  final searchDistance = recommendation.distanceMeters;

  if (searchDistance == null || searchDistance < 0) {
    return 'Distance: Not available';
  }

  if (searchDistance < 1000) {
    return 'From search area: $searchDistance m';
  }

  return 'From search area: '
      '${(searchDistance / 1000).toStringAsFixed(1)} km';
}

IconData _weatherIcon(String? status) {
  switch (status) {
    case 'suitable':
      return Icons.check_circle_outline;
    case 'warning':
      return Icons.warning_amber_rounded;
    case 'unsuitable':
      return Icons.error_outline;
    default:
      return Icons.cloud_outlined;
  }
}

AppStatus? _weatherStatus(String? status) => switch (status) {
  'suitable' => AppStatus.success,
  'warning' => AppStatus.warning,
  'unsuitable' => AppStatus.error,
  _ => null,
};
