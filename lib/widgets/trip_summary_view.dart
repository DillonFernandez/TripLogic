// Shows the trip details that the traveller is asked to confirm.

import 'package:flutter/material.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/theme/trip_photos.dart';
import 'package:trip_logic/widgets/place_photo.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

/// The trip summary read from the backend's plain text.
class TripSummary {
  const TripSummary(this.searches, this.details, this.closing);

  /// The title and the lines of each search.
  final List<(String, List<String>)> searches;

  /// The label and value of each trip detail, or a full line without a label.
  final List<(String?, String)> details;
  final String closing;

  /// Returns the first detail with one of these labels.
  String? operator [](String label) =>
      details.where((item) => item.$1 == label).firstOrNull?.$2;

  /// Reads the summary. It returns null when the text looks different from
  /// what is expected, so that it can be shown as it is.
  static TripSummary? parse(String text) {
    final lines = text.split('\n').map((line) => line.trimRight()).toList();
    if (lines.first.trim() != 'Please confirm these trip details:') return null;
    final searches = <(String, List<String>)>[];
    final details = <(String?, String)>[];
    final closing = <String>[];
    var section = '';

    for (final raw in lines.skip(1)) {
      final line = raw.trim();
      if (line.isEmpty) continue;
      if (line == 'Trip details') {
        section = 'details';
      } else if (line == 'Recommendations') {
        section = 'searches';
      } else if (RegExp(
        r'^(Attraction|Restaurant|Hotel) recommendations$',
      ).hasMatch(line)) {
        section = 'search';
        searches.add(('${line.split(' ').first}s', []));
      } else if (line.startsWith('• ')) {
        final item = line.substring(2);
        if (section == 'details') {
          final split = item.indexOf(': ');
          details.add(
            split < 0
                ? (null, item)
                : (item.substring(0, split), item.substring(split + 2)),
          );
        } else if (section == 'search') {
          searches.last.$2.add(item);
        } else if (section == 'searches') {
          searches.add((item, []));
        } else {
          return null;
        }
      } else if (section == 'searches' &&
          searches.isNotEmpty &&
          raw.startsWith('  ')) {
        searches.last.$2.add(line);
      } else if (line.startsWith('Please confirm') || closing.isNotEmpty) {
        closing.add(line);
      } else {
        return null;
      }
    }
    if (searches.isEmpty && details.isEmpty) return null;
    return TripSummary(searches, details, closing.join('\n'));
  }
}

/// A bundled photo that fits a wish such as "temples", or null.
TripPhoto? interestPhoto(String text) {
  final value = text.toLowerCase();
  bool has(String pattern) => RegExp(pattern).hasMatch(value);
  if (has('italian|chinese|thai|japanese|western')) return null;
  if (has('kovil|hindu')) return TripPhoto.kovil;
  if (has('temple|buddh|stupa|religio|pilgrim|spiritual')) {
    return TripPhoto.ruins;
  }
  if (has('museum|galler|\\bart\\b|heritage|histor|cultur')) {
    return TripPhoto.museum;
  }
  if (has('wildlife|safari|national park|animal|zoo|bird')) {
    return TripPhoto.wildlife;
  }
  if (has('garden|park|botanic|lake')) return TripPhoto.garden;
  if (has('waterfall|falls')) return TripPhoto.waterfall;
  if (has('seafood|fish|crab')) return TripPhoto.seafood;
  if (has('indian|vegetarian|vegan|thali|dosa')) return TripPhoto.thali;
  if (has('sri lankan|\\brice\\b|curry|local food')) return TripPhoto.rice;
  if (has('restaurant|cuisine|food|lunch|dinner|breakfast|caf|meal|dining')) {
    return TripPhoto.curries;
  }
  if (has('hotel|resort|villa|guest|hostel|stay|accommodation|lodg')) {
    return TripPhoto.hotel;
  }
  if (has('beach|coast|surf|island')) return TripPhoto.palms;
  if (has('hik|mountain|hill|trek|view|nature|scener|forest')) {
    return TripPhoto.ella;
  }
  if (has('\\btea\\b')) return TripPhoto.tea;
  if (has('landmark|attraction|sight|fort|ruin|archaeolog')) {
    return TripPhoto.sigiriyaGarden;
  }
  return null;
}

class TripSummaryCard extends StatelessWidget {
  const TripSummaryCard({
    super.key,
    required this.summary,
    required this.destination,
  });

  final TripSummary summary;
  final String? destination;

  static const _shownAbove = {
    'Date',
    'Dates',
    'Daily start time',
    'Final arrival deadline',
  };

  /// Builds the card with the photo, the times, the searches and the details.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final date = summary['Date'] ?? _shortRange(summary['Dates']);
    final start = summary['Daily start time'];
    final end = summary['Final arrival deadline'];
    final both = start != null && end != null;
    final details = [
      for (final item in summary.details)
        if (!_shownAbove.contains(item.$1) ||
            !both &&
                (item.$1 == 'Daily start time' ||
                    item.$1 == 'Final arrival deadline'))
          item,
    ];
    final kandy = destination?.toLowerCase().contains('kandy') ?? false;

    return ClipRRect(
      borderRadius: AppRadii.photoAll,
      child: ColoredBox(
        color: colors.surface1,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            ConstrainedBox(
              constraints: const BoxConstraints(minHeight: 184),
              child: Stack(
                alignment: Alignment.bottomLeft,
                children: [
                  Positioned.fill(
                    child: kandy
                        ? const TripPhotoView(TripPhoto.kandyLake)
                        : DestinationPhoto(
                            destination: destination,
                            fallback: TripPhoto.hills,
                            large: true,
                          ),
                  ),
                  const Positioned.fill(child: TripTextScrim()),
                  Padding(
                    padding: const EdgeInsets.fromLTRB(20, 70, 20, 18),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          'Trip summary',
                          style: text.labelMedium?.copyWith(
                            color: AppColors.white,
                          ),
                        ),
                        const SizedBox(height: 2),
                        Semantics(
                          header: true,
                          child: Text(
                            date ?? 'Dates not set',
                            style: text.headlineMedium?.copyWith(
                              color: AppColors.white,
                              fontSize: 26,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
            Padding(
              padding: const EdgeInsets.all(20),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (both) ...[
                    _Times(
                      start: start,
                      end: end,
                      mode: summary['Travel mode'] ?? '',
                    ),
                    const Padding(
                      padding: EdgeInsets.symmetric(vertical: 18),
                      child: Divider(),
                    ),
                  ],
                  if (summary.searches.isNotEmpty) ...[
                    Text('Recommendations', style: text.titleMedium),
                    const SizedBox(height: 12),
                    for (final (index, search) in summary.searches.indexed) ...[
                      if (index > 0)
                        const Padding(
                          padding: EdgeInsets.symmetric(vertical: 10),
                          child: Divider(indent: 62),
                        ),
                      _SearchRow(title: search.$1, lines: search.$2),
                    ],
                  ],
                  if (details.isNotEmpty) ...[
                    if (summary.searches.isNotEmpty)
                      const Padding(
                        padding: EdgeInsets.symmetric(vertical: 18),
                        child: Divider(),
                      ),
                    Text('Trip details', style: text.titleMedium),
                    const SizedBox(height: 12),
                    for (final (index, item) in details.indexed) ...[
                      if (index > 0)
                        const Padding(
                          padding: EdgeInsets.symmetric(vertical: 11),
                          child: Divider(indent: 35),
                        ),
                      _DetailRow(label: item.$1, value: item.$2),
                    ],
                  ],
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  /// Shortens "28 December 2026 to 30 December 2026" to "28 to 30 December
  /// 2026".
  static String? _shortRange(String? dates) {
    if (dates == null) return null;
    final parts = dates.split(' to ');
    if (parts.length != 2) return dates;
    final first = parts[0].split(' ');
    final last = parts[1].split(' ');
    if (first.length != 3 || last.length != 3 || first[2] != last[2]) {
      return dates;
    }
    return first[1] == last[1]
        ? '${first[0]} to ${parts[1]}'
        : '${first[0]} ${first[1]} to ${parts[1]}';
  }
}

/// The icon for a way of travelling.
IconData travelModeIcon(String mode) => switch (mode.toLowerCase()) {
  final value when value.contains('walk') => TripIcons.walk,
  final value when value.contains('cycl') => TripIcons.cycle,
  final value when value.contains('wheelchair') => TripIcons.wheelchair,
  _ => TripIcons.car,
};

class _Times extends StatelessWidget {
  const _Times({required this.start, required this.end, required this.mode});

  final String start;
  final String end;
  final String mode;

  /// Builds the first and the last time of a day with the travel mode between
  /// them.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);

    /// Builds one time above its label.
    Widget time(String value, String label, CrossAxisAlignment side) =>
        MergeSemantics(
          child: Column(
            crossAxisAlignment: side,
            children: [
              Text(value, style: text.titleLarge?.copyWith(fontSize: 21)),
              Text(label, style: text.bodySmall),
            ],
          ),
        );

    /// Builds a short line.
    Widget line() => Container(width: 20, height: 2, color: colors.surface3);

    return LayoutBuilder(
      builder: (context, constraints) => Wrap(
        alignment: WrapAlignment.spaceBetween,
        runSpacing: 10,
        children: [
          time(start, 'Daily start time', CrossAxisAlignment.start),
          if (constraints.maxWidth > 300 &&
              MediaQuery.textScalerOf(context).scale(1) < 1.2)
            Padding(
              padding: const EdgeInsets.only(top: 4),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  line(),
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 9),
                    child: Icon(
                      travelModeIcon(mode),
                      size: 23,
                      color: colors.secondaryText,
                    ),
                  ),
                  line(),
                ],
              ),
            ),
          time(end, 'Final arrival deadline', CrossAxisAlignment.end),
        ],
      ),
    );
  }
}

class _SearchRow extends StatelessWidget {
  const _SearchRow({required this.title, required this.lines});

  final String title;
  final List<String> lines;

  /// Builds one search with a picture of what it looks for.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final place = lines
        .where((line) => line.startsWith('Location: '))
        .firstOrNull
        ?.substring(10)
        .replaceFirst(RegExp(r', Sri Lanka$'), '');
    final rest = lines.where((line) => !line.startsWith('Location: '));
    final wishes = rest.join(' ');
    return MergeSemantics(
      child: Row(
        children: [
          TripThumbnail(
            child: TripPhotoView(
              interestPhoto(wishes) ??
                  interestPhoto(title) ??
                  TripPhoto.sigiriyaGarden,
            ),
          ),
          const SizedBox(width: 14),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text([title, ?place].join(' · '), style: text.titleSmall),
                for (final line in rest) Text(line, style: text.bodySmall),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _DetailRow extends StatelessWidget {
  const _DetailRow({required this.label, required this.value});

  final String? label;
  final String value;

  /// The icon that fits a detail.
  IconData get _icon => switch (label) {
    'Starting location' || 'Fixed start point' => TripIcons.place,
    'Final ending location' => TripIcons.flag,
    'Already-booked hotel planning base' ||
    'Daily base' ||
    'Overnight stop' => TripIcons.bed,
    'Required stop' => TripIcons.pin,
    'Travellers' => TripIcons.people,
    'Travel mode' => travelModeIcon(value),
    'Accessibility needs' => TripIcons.wheelchair,
    'Saved preferences' || 'General preferences' => TripIcons.heart,
    'General avoidances' => TripIcons.avoid,
    'Start date' || 'End date' => TripIcons.calendar,
    'Available time' ||
    'Daily start time' ||
    'Final arrival deadline' => TripIcons.clock,
    _ =>
      label?.contains('constraint') ?? false
          ? TripIcons.checklist
          : TripIcons.info,
  };

  /// Builds the detail with its label above the value.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return MergeSemantics(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(_icon, size: 21, color: TripColors.of(context).secondaryText),
          const SizedBox(width: 14),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (label != null) Text(label!, style: text.bodySmall),
                Text(value, style: text.labelMedium?.copyWith(fontSize: 15)),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
