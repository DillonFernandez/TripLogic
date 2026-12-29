// Shows a plain-text itinerary as a readable timeline.

import 'package:flutter/material.dart';
import 'package:trip_logic/services/place_photos.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/widgets/place_photo.dart';
import 'package:trip_logic/widgets/trip_arc.dart';
import 'package:trip_logic/widgets/trip_spots.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

enum _StepKind { start, finish, travel, pause, visit }

class ItineraryStep {
  ItineraryStep({required this.start, required this.end, required this.label});

  final String start;
  final String? end;
  final String label;

  static final RegExp _travel = RegExp(
    r'^(Drive|Walk|Cycle|Travel by wheelchair|Travel) to ',
  );
  static final RegExp _placeOnly = RegExp(
    r'^(?:(?:Breakfast|Lunch|Dinner) at |Planned [a-z -]+ at )',
  );

  /// Works out what a line is about from the way the backend words it.
  _StepKind get _kind {
    if (label.startsWith('Start at ')) return _StepKind.start;
    if (label.startsWith('Finish at ')) return _StepKind.finish;
    if (_travel.hasMatch(label)) return _StepKind.travel;
    if (label.startsWith('Extra time') ||
        label.startsWith('Wait ') ||
        label.startsWith('Free time before ') ||
        label == 'Rest') {
      return _StepKind.pause;
    }
    return _StepKind.visit;
  }

  /// The icon for this step, which for travel shows the way of travelling.
  IconData get icon => switch (_kind) {
    _StepKind.start => TripIcons.start,
    _StepKind.finish => TripIcons.flagFill,
    _StepKind.pause => label == 'Rest' ? TripIcons.coffee : TripIcons.hourglass,
    _StepKind.visit => TripIcons.place,
    _StepKind.travel =>
      label.startsWith('Walk')
          ? TripIcons.walk
          : label.startsWith('Cycle')
          ? TripIcons.cycle
          : label.startsWith('Travel by wheelchair')
          ? TripIcons.wheelchair
          : TripIcons.car,
  };

  /// Splits "Name (note)" into two parts, so the note can appear in smaller
  /// text. Only visits have such notes.
  (String, String?) get titleAndNote {
    final match = RegExp(r'^(.*\S) \(([^()]+)\)$').firstMatch(label);
    if (_kind != _StepKind.visit || match == null) return (label, null);
    final note = match.group(2)!;
    return (match.group(1)!, note[0].toUpperCase() + note.substring(1));
  }

  /// The name of the visited place without words such as "Lunch at".
  String get placeName => titleAndNote.$1.replaceFirst(_placeOnly, '');

  /// How long the step takes, across midnight if needed.
  double get minutes {
    final until = end;
    if (until == null) return 0;
    final length = _minutes(until) - _minutes(start);
    return length < 0 ? length + 1440 : length;
  }

  /// Reads a clock time in minutes.
  static double _minutes(String time) {
    final parts = time.split(':').map(int.parse).toList();
    return parts[0] * 60 + parts[1] + (parts.length > 2 ? parts[2] / 60 : 0);
  }

  bool get isVisit => _kind == _StepKind.visit;
}

/// One day of an itinerary with its steps and the notes that follow them.
class ItineraryDay {
  ItineraryDay(this.header);

  final String? header;
  final steps = <ItineraryStep>[];
  final notes = <String>[];

  /// The day as the parts of an arc.
  List<ArcSegment> get segments {
    var number = 0;
    return [
      for (final step in steps)
        if (step.minutes > 0)
          ArcSegment(
            switch (step._kind) {
              _StepKind.visit => ArcStyle.visit,
              _StepKind.travel => ArcStyle.travel,
              _ => ArcStyle.extra,
            },
            step.minutes,
            number: step.isVisit ? ++number : null,
          ),
    ];
  }

  /// The minutes that match a test, rounded.
  int total(bool Function(ItineraryStep) test) =>
      steps.where(test).fold(0.0, (sum, step) => sum + step.minutes).round();
}

/// An itinerary read from the backend's plain text. Nothing is left out: lines
/// that are not understood appear as notes.
class Itinerary {
  Itinerary._(this.intro, this.heading, this.days, this.notes, this.question);

  final List<String> intro;
  final String heading;
  final List<ItineraryDay> days;
  final List<String> notes;
  final String? question;

  bool get isMultiDay => days.first.header != null;

  static final RegExp _timedLine = RegExp(
    r'^(\d{1,2}:\d{2}(?::\d{2})?)(?: to (\d{1,2}:\d{2}(?::\d{2})?))? (.+)$',
  );
  static final RegExp _retiredHours = RegExp(
    r'^(?:Opening hours are unverified for |Scheduled visits use listed regular hours|'
    r'The itinerary uses listed regular hours)',
  );

  /// Sorts the lines into days, steps and notes. It returns null when the text
  /// has no timeline. Opening-hours lines of older chats are left out.
  static Itinerary? parse(String text) {
    final intro = <String>[];
    final days = <ItineraryDay>[];
    final notes = <String>[];
    String? heading;
    String? question;
    var gap = false;

    for (final raw in text.split('\n')) {
      final line = raw
          .trim()
          .replaceFirst('Wait for listed opening', 'Wait')
          .replaceFirst(' waiting for opening', ' waiting');
      if (line.isEmpty) {
        gap = true;
        continue;
      }
      if (_retiredHours.hasMatch(line)) continue;

      final timed = _timedLine.firstMatch(line);
      if (timed != null) {
        if (days.isEmpty) days.add(ItineraryDay(null));
        days.last.steps.add(
          ItineraryStep(
            start: timed.group(1)!,
            end: timed.group(2),
            label: timed.group(3)!,
          ),
        );
      } else if (line.contains('→') && line.contains(' · ')) {
        days.add(ItineraryDay(line));
      } else if (heading == null && line.startsWith('Your ')) {
        heading = line;
      } else if (days.isEmpty) {
        intro.add(line);
      } else if (line.endsWith('?')) {
        question = question == null ? line : '$question\n$line';
      } else if (notes.isEmpty && !gap && days.last.header != null) {
        days.last.notes.add(line);
        continue;
      } else {
        notes.add(line);
      }
      gap = false;
    }
    if (heading == null || days.isEmpty || days.every((d) => d.steps.isEmpty)) {
      return null;
    }
    return Itinerary._(intro, heading, days, notes, question);
  }
}

class ItineraryView extends StatelessWidget {
  const ItineraryView({
    super.key,
    required this.itinerary,
    this.spots = const {},
    this.destination,
  });

  final Itinerary itinerary;
  final Map<String, TripSpot> spots;
  final String? destination;

  /// Builds the overview, then the timeline of each day and the notes.
  @override
  Widget build(BuildContext context) {
    final multi = itinerary.isMultiDay;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _Overview(itinerary: itinerary, photo: _photo(itinerary.days)),
        for (final day in itinerary.days) ...[
          const SizedBox(height: 26),
          if (day.header case final header?) ...[
            _DayCard(header: header, photo: _photo([day])),
            const SizedBox(height: 20),
          ],
          _Timeline(day: day, spots: spots),
          if (day.notes.isNotEmpty) ...[
            const SizedBox(height: 18),
            ItineraryNotes(
              title: day.notes.first.startsWith('Overnight')
                  ? 'Overnight'
                  : 'Day summary',
              lines: day.notes,
            ),
          ],
        ],
        if (itinerary.notes.isNotEmpty) ...[
          SizedBox(height: multi ? 26 : 22),
          ItineraryNotes(title: 'Trip notes', lines: itinerary.notes),
        ],
      ],
    );
  }

  /// The photo of a visit on the first of these days with known places, or the
  /// area of the trip.
  Widget _photo(List<ItineraryDay> days) {
    final area = DestinationPhoto(destination: destination, large: true);
    for (final day in days) {
      final places = [
        for (final step in day.steps)
          if (step.isVisit) ?spots[step.placeName]?.place,
      ];
      if (places.isNotEmpty) {
        return _SpotPhoto(
          key: ValueKey(places.map((place) => place.key).join()),
          places: places,
          otherwise: area,
        );
      }
    }
    return area;
  }
}

/// Shows the photo of the first place that has one.
class _SpotPhoto extends StatefulWidget {
  const _SpotPhoto({super.key, required this.places, required this.otherwise});

  final List<PlaceQuery> places;
  final Widget otherwise;

  /// Creates the state that holds the chosen place.
  @override
  State<_SpotPhoto> createState() => _SpotPhotoState();
}

class _SpotPhotoState extends State<_SpotPhoto> {
  PlaceQuery? _chosen;

  /// Starts looking through the places.
  @override
  void initState() {
    super.initState();
    _choose();
  }

  /// Takes the first place with a photo.
  Future<void> _choose() async {
    for (final place in widget.places) {
      final photo = await PlacePhotoService.instance.find(place);
      if (!mounted) return;
      if (photo != null) {
        setState(() => _chosen = place);
        return;
      }
    }
  }

  /// Builds the photo of the place, or the area of the trip until then.
  @override
  Widget build(BuildContext context) => switch (_chosen) {
    final place? => PlacePhotoView(
      place: place,
      large: true,
      background: widget.otherwise,
    ),
    null => widget.otherwise,
  };
}

class _Overview extends StatelessWidget {
  const _Overview({required this.itinerary, required this.photo});

  final Itinerary itinerary;
  final Widget photo;

  /// Builds the photo card with the time span and the arc of the trip.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final light = text.apply(
      bodyColor: AppColors.white,
      displayColor: AppColors.white,
    );
    final multi = itinerary.isMultiDay;
    final day = itinerary.days.first;
    final local = RegExp(r'^(.*?) \((.*)\)$').firstMatch(itinerary.heading);

    /// Builds one figure in the middle of the arc.
    Widget figure(int minutes, String label) => Padding(
      padding: const EdgeInsets.symmetric(horizontal: 13),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Text.rich(
            TextSpan(
              text: '$minutes',
              children: [
                TextSpan(
                  text: ' min',
                  style: light.labelSmall?.copyWith(color: AppColors.white),
                ),
              ],
            ),
            style: light.titleMedium?.copyWith(height: 1.2),
          ),
          Text(
            label,
            style: light.labelSmall?.copyWith(color: AppColors.white),
          ),
        ],
      ),
    );

    return ClipRRect(
      borderRadius: AppRadii.photoAll,
      child: Stack(
        children: [
          Positioned.fill(child: photo),
          Positioned.fill(
            child: ColoredBox(color: AppColors.ink.withValues(alpha: .66)),
          ),
          Padding(
            padding: const EdgeInsets.all(20),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  multi
                      ? local?.group(2) ?? 'Sri Lanka local time'
                      : itinerary.heading,
                  style: light.labelMedium,
                ),
                const SizedBox(height: 2),
                Semantics(
                  header: true,
                  child: Text(
                    multi
                        ? local?.group(1) ?? itinerary.heading
                        : '${day.steps.first.start} to ${day.steps.last.end ?? day.steps.last.start}',
                    style: multi ? light.headlineSmall : light.headlineMedium,
                  ),
                ),
                const SizedBox(height: 18),
                if (multi)
                  LayoutBuilder(
                    builder: (context, constraints) => Wrap(
                      spacing: 10,
                      runSpacing: 16,
                      children: [
                        for (final day in itinerary.days)
                          SizedBox(
                            width: (constraints.maxWidth - 20) / 3,
                            child: _SmallDay(day),
                          ),
                      ],
                    ),
                  )
                else ...[
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 4),
                    child: SizedBox(
                      height: 112,
                      child: Stack(
                        children: [
                          Positioned.fill(
                            bottom: 12,
                            child: DayArc(segments: day.segments),
                          ),
                          Positioned(
                            left: 40,
                            right: 40,
                            bottom: 0,
                            child: FittedBox(
                              fit: BoxFit.scaleDown,
                              child: Row(
                                children: [
                                  figure(
                                    day.total((step) => step.isVisit),
                                    'Visits',
                                  ),
                                  figure(
                                    day.total(
                                      (step) => step._kind == _StepKind.travel,
                                    ),
                                    'Travel',
                                  ),
                                  figure(
                                    day.total(
                                      (step) =>
                                          step.label.startsWith('Extra time'),
                                    ),
                                    'Extra time',
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                  const SizedBox(height: 6),
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text(day.steps.first.start, style: light.labelMedium),
                      Text(
                        day.steps.last.end ?? day.steps.last.start,
                        style: light.labelMedium,
                      ),
                    ],
                  ),
                ],
                const SizedBox(height: 16),
                const _Legend(),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _SmallDay extends StatelessWidget {
  const _SmallDay(this.day);

  final ItineraryDay day;

  /// Builds the small arc of one day with its date and times.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final first = day.steps.firstOrNull;
    final last = day.steps.lastOrNull;
    return Column(
      children: [
        SizedBox(
          width: 88,
          height: 46,
          child: Stack(
            alignment: Alignment.bottomCenter,
            children: [
              Positioned.fill(
                child: DayArc(segments: day.segments, small: true),
              ),
              Text(
                _shortDate(day.header!),
                textScaler: TextScaler.noScaling,
                style: text.titleSmall?.copyWith(color: AppColors.white),
              ),
            ],
          ),
        ),
        const SizedBox(height: 6),
        if (first != null && last != null)
          FittedBox(
            fit: BoxFit.scaleDown,
            child: Text(
              '${first.start} to ${last.end ?? last.start}',
              style: text.labelSmall?.copyWith(color: AppColors.white),
            ),
          ),
      ],
    );
  }
}

/// Shortens "28 Dec 2026 · ..." to "28 Dec".
String _shortDate(String header) =>
    header.split(' · ').first.split(' ').take(2).join(' ');

class _Legend extends StatelessWidget {
  const _Legend();

  /// Explains the three kinds of lines in the arc.
  @override
  Widget build(BuildContext context) {
    final style = Theme.of(
      context,
    ).textTheme.labelMedium?.copyWith(color: AppColors.white, fontSize: 13);

    /// Builds one sample with its meaning.
    Widget item(Widget sample, String label) => Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        ExcludeSemantics(child: sample),
        const SizedBox(width: 7),
        Text(label, style: style),
      ],
    );

    /// Builds a short line.
    Widget line(Color colour, double height) => Container(
      width: 18,
      height: height,
      decoration: BoxDecoration(color: colour, borderRadius: AppRadii.pillAll),
    );

    return Wrap(
      alignment: WrapAlignment.center,
      spacing: 20,
      runSpacing: 4,
      children: [
        item(line(AppColors.secondary, 7), 'Visits'),
        item(line(AppColors.white, 2), 'Travel'),
        item(
          Row(
            children: [
              for (var dot = 0; dot < 4; dot++)
                Container(
                  width: 2.5,
                  height: 2.5,
                  margin: const EdgeInsets.symmetric(horizontal: 1),
                  decoration: const BoxDecoration(
                    color: AppColors.white,
                    shape: BoxShape.circle,
                  ),
                ),
            ],
          ),
          'Extra time',
        ),
      ],
    );
  }
}

class _DayCard extends StatelessWidget {
  const _DayCard({required this.header, required this.photo});

  final String header;
  final Widget photo;

  /// Builds the photo at the start of a day with its date and route.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final route = header.split(' · ').skip(1).join(' · ');
    final limit = RegExp(r'^(.*) \((limit .*)\)$').firstMatch(route);
    return MergeSemantics(
      child: Semantics(
        header: true,
        child: ClipRRect(
          borderRadius: AppRadii.photoAll,
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: 168),
            child: Stack(
              alignment: Alignment.bottomLeft,
              children: [
                Positioned.fill(child: photo),
                const Positioned.fill(child: TripTextScrim()),
                Padding(
                  padding: const EdgeInsets.fromLTRB(20, 60, 20, 18),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        _shortDate(header),
                        style: text.headlineMedium?.copyWith(
                          color: AppColors.white,
                        ),
                      ),
                      Text(
                        limit?[1] ?? route,
                        style: text.labelMedium?.copyWith(
                          color: AppColors.white,
                        ),
                      ),
                      if (limit != null)
                        Text(
                          'L${limit[2]!.substring(1)}',
                          style: text.labelSmall?.copyWith(
                            color: AppColors.white,
                          ),
                        ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _Timeline extends StatelessWidget {
  const _Timeline({required this.day, required this.spots});

  final ItineraryDay day;
  final Map<String, TripSpot> spots;

  /// Builds the steps of one day below each other and numbers the visits.
  @override
  Widget build(BuildContext context) {
    var number = 0;
    return Column(
      children: [
        for (final (index, step) in day.steps.indexed)
          _TimelineRow(
            step: step,
            number: step.isVisit ? ++number : null,
            isFirst: index == 0,
            isLast: index == day.steps.length - 1,
            spot: step.isVisit ? spots[step.placeName] : null,
          ),
      ],
    );
  }
}

class _TimelineRow extends StatelessWidget {
  const _TimelineRow({
    required this.step,
    required this.number,
    required this.isFirst,
    required this.isLast,
    required this.spot,
  });

  final ItineraryStep step;
  final int? number;
  final bool isFirst;
  final bool isLast;
  final TripSpot? spot;

  static const _railWidth = 30.0;

  /// Builds one step with its time, marker and text. The rail lies behind the
  /// row and takes its height, so the row is measured only once.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final visit = step.isVisit;
    final end = step._kind == _StepKind.start || step._kind == _StepKind.finish;
    final major = visit || end;
    final (title, note) = step.titleAndNote;
    final timeWidth = MediaQuery.textScalerOf(context).scale(56);
    final time = step.end == null ? step.start : '${step.start} to ${step.end}';
    const tabular = [FontFeature.tabularFigures()];

    final marker = visit
        ? TripNumberMark('$number')
        : end
        ? Container(
            width: 26,
            height: 26,
            decoration: BoxDecoration(
              color: colors.surface2,
              shape: BoxShape.circle,
            ),
            child: Icon(
              step.icon,
              size: step._kind == _StepKind.start ? 12 : 13,
              color: colors.text,
            ),
          )
        : Container(
            width: 26,
            height: 26,
            color: colors.background,
            child: Icon(step.icon, size: 16, color: colors.secondaryText),
          );

    return MergeSemantics(
      child: Stack(
        children: [
          PositionedDirectional(
            start: timeWidth + _railWidth / 2 - 1,
            top: isFirst ? 22 : 0,
            bottom: isLast ? 22 : 0,
            width: 2,
            child: ColoredBox(color: colors.surface3),
          ),
          Padding(
            padding: EdgeInsets.symmetric(vertical: visit ? 11 : 4),
            child: Row(
              children: [
                SizedBox(
                  width: timeWidth,
                  child: Semantics(
                    label: time,
                    excludeSemantics: true,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          step.start,
                          style: (major ? text.titleSmall : text.bodySmall)
                              ?.copyWith(fontSize: 14.5, fontFeatures: tabular),
                        ),
                        if (visit && step.end != null)
                          Text(
                            step.end!,
                            style: text.labelSmall?.copyWith(
                              fontFeatures: tabular,
                            ),
                          ),
                      ],
                    ),
                  ),
                ),
                SizedBox(
                  width: _railWidth,
                  child: Center(child: marker),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        title,
                        style: major ? text.titleSmall : text.bodySmall,
                      ),
                      if (note != null) Text(note, style: text.bodySmall),
                    ],
                  ),
                ),
                if (spot case final spot?) ...[
                  const SizedBox(width: 12),
                  TripThumbnail(
                    size: 60,
                    child: PlacePhotoView(place: spot.place, icon: spot.icon),
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class ItineraryNotes extends StatelessWidget {
  const ItineraryNotes({super.key, required this.lines, required this.title});

  final List<String> lines;
  final String title;

  static final RegExp _labelled = RegExp(r'^([^:.]{2,60}): (.+)$');

  /// The icon that fits what a note is about.
  static IconData _icon(String line) {
    final text = line.toLowerCase();
    if (text.startsWith('route distance')) return TripIcons.route;
    if (text.startsWith('planned time') ||
        text.startsWith('total ') ||
        text.startsWith('time remaining') ||
        text.contains(' scheduled')) {
      return TripIcons.timer;
    }
    if (text.contains('accommodation') || text.contains('overnight')) {
      return TripIcons.bed;
    }
    if (RegExp(r'\b(lunch|dinner|breakfast|restaurant)\b').hasMatch(text)) {
      return TripIcons.food;
    }
    if (text.contains('wheelchair') ||
        text.contains('step-free') ||
        text.contains('accessib')) {
      return TripIcons.wheelchair;
    }
    if (text.contains('°c')) return weatherOf(line);
    if (text.contains('weather') || text.contains('forecast')) {
      return TripIcons.rain;
    }
    if (text.contains('traffic')) return TripIcons.car;
    return TripIcons.info;
  }

  /// The weather icon for a note with a forecast.
  static IconData weatherOf(String line) =>
      line.toLowerCase().contains('rain') &&
          !line.toLowerCase().contains('clear')
      ? TripIcons.rain
      : TripIcons.partlySunny;

  /// Builds the notes and shows the part before a colon in bold.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final style = text.bodySmall?.copyWith(color: colors.text);

    return TripCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Semantics(header: true, child: Text(title, style: text.titleSmall)),
          for (final line in lines) ...[
            const SizedBox(height: 10),
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Padding(
                  padding: const EdgeInsets.only(top: 1),
                  child: Icon(
                    _icon(line),
                    size: 18,
                    color: colors.secondaryText,
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: switch (_labelled.firstMatch(line)) {
                    final match? => Text.rich(
                      TextSpan(
                        children: [
                          TextSpan(
                            text: '${match[1]}: ',
                            style: const TextStyle(fontWeight: FontWeight.w600),
                          ),
                          TextSpan(text: match[2]),
                        ],
                      ),
                      style: style,
                    ),
                    null => Text(line, style: style),
                  },
                ),
              ],
            ),
          ],
        ],
      ),
    );
  }
}
