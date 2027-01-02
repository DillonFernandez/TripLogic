// Shows a plain-text itinerary as a readable timeline.

import 'package:flutter/material.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/trip_icons.dart';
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
    r'^(Drive|Tuk-tuk|Bus|Ride|Walk|Cycle|Travel by wheelchair|Travel) to ',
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
          : label.startsWith('Bus')
          ? TripIcons.bus
          : label.startsWith('Ride')
          ? TripIcons.motorbike
          : label.startsWith('Cycle')
          ? TripIcons.route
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

  /// Whether the step is a visit to a place.
  bool get isVisit => _kind == _StepKind.visit;
}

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

class Itinerary {
  Itinerary._(this.intro, this.heading, this.days, this.notes, this.question);

  final List<String> intro;
  final String heading;
  final List<ItineraryDay> days;
  final List<String> notes;
  final String? question;

  /// Whether the plan has several days, each with a header line of its own.
  bool get isMultiDay => days.first.header != null;

  static final RegExp _timedLine = RegExp(
    r'^(\d{1,2}:\d{2}(?::\d{2})?)(?: to (\d{1,2}:\d{2}(?::\d{2})?))? (.+)$',
  );
  static final RegExp _retiredHours = RegExp(
    r'^(?:Opening hours are unverified for |Scheduled visits use listed regular hours|'
    r'The itinerary uses listed regular hours)',
  );

  /// Sorts the lines of the backend's text into days, steps and notes. Lines
  /// that are not understood become notes, so nothing is lost, but
  /// opening-hours lines of older chats are left out. It returns null when the
  /// text has no timeline.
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
  });

  final Itinerary itinerary;
  final Map<String, TripSpot> spots;

  /// Builds the overview, then the timeline of each day and the notes.
  @override
  Widget build(BuildContext context) {
    final multi = itinerary.isMultiDay;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _Overview(itinerary: itinerary),
        for (final (index, day) in itinerary.days.indexed) ...[
          SizedBox(height: multi ? 34 : 22),
          if (day.header case final header?) ...[
            _DayCard(header: header, number: index + 1),
            const SizedBox(height: 12),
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
}

class _Overview extends StatelessWidget {
  const _Overview({required this.itinerary});

  final Itinerary itinerary;

  /// Builds the card with the time span and the arc of the trip.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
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
              children: [TextSpan(text: ' min', style: text.labelSmall)],
            ),
            style: text.titleMedium?.copyWith(height: 1.2),
          ),
          Text(label, style: text.labelSmall),
        ],
      ),
    );

    return TripCard(
      padding: const EdgeInsets.all(20),
      radius: AppRadii.photoAll,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            multi
                ? local?.group(2) ?? 'Sri Lanka local time'
                : itinerary.heading,
            style: text.labelMedium,
          ),
          const SizedBox(height: 2),
          Semantics(
            header: true,
            child: Text(
              multi
                  ? local?.group(1) ?? itinerary.heading
                  : '${day.steps.first.start} to ${day.steps.last.end ?? day.steps.last.start}',
              style: multi ? text.headlineSmall : text.headlineMedium,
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
                            figure(day.total((step) => step.isVisit), 'Visits'),
                            figure(
                              day.total(
                                (step) => step._kind == _StepKind.travel,
                              ),
                              'Travel',
                            ),
                            figure(
                              day.total(
                                (step) => step.label.startsWith('Extra time'),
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
                Text(day.steps.first.start, style: text.labelMedium),
                Text(
                  day.steps.last.end ?? day.steps.last.start,
                  style: text.labelMedium,
                ),
              ],
            ),
          ],
          const SizedBox(height: 16),
          const _Legend(),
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
                style: text.titleSmall,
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
              style: text.labelSmall?.copyWith(
                color: TripColors.of(context).text,
              ),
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
    ).textTheme.labelMedium?.copyWith(fontSize: 13);
    final colors = TripColors.of(context);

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
        item(line(colors.link, 7), 'Visits'),
        item(line(colors.text, 2), 'Travel'),
        item(
          Row(
            children: [
              for (var dot = 0; dot < 4; dot++)
                Container(
                  width: 2.5,
                  height: 2.5,
                  margin: const EdgeInsets.symmetric(horizontal: 1),
                  decoration: BoxDecoration(
                    color: colors.secondaryText,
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
  const _DayCard({required this.header, required this.number});

  final String header;
  final int number;

  /// Builds the card at the start of a day with its date, start and end.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    var route = header.split(' · ').skip(1).join(' · ');
    final limit = RegExp(r'^(.*) \((limit .*)\)$').firstMatch(route);
    if (limit != null) route = limit[1]!;
    final ends = route.split(' → ');
    final timeWidth = MediaQuery.textScalerOf(context).scale(56);

    /// Builds the start or the end of the day on a line of its own.
    Widget end(String label, String value) {
      final match = RegExp(r'^(\d{1,2}:\d{2}) (.+)$').firstMatch(value);
      return Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(width: 46, child: Text(label, style: text.bodySmall)),
          SizedBox(
            width: timeWidth,
            child: Text(
              match?[1] ?? '',
              style: text.titleSmall?.copyWith(
                fontSize: 14.5,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
          ),
          Expanded(child: Text(match?[2] ?? value, style: text.labelMedium)),
        ],
      );
    }

    return MergeSemantics(
      child: Semantics(
        header: true,
        child: TripCard(
          padding: const EdgeInsets.fromLTRB(18, 16, 18, 16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          'Day $number',
                          style: text.labelMedium?.copyWith(color: colors.link),
                        ),
                        Text(_shortDate(header), style: text.headlineSmall),
                      ],
                    ),
                  ),
                  if (limit != null)
                    DecoratedBox(
                      decoration: BoxDecoration(
                        color: colors.surface2,
                        borderRadius: AppRadii.pillAll,
                      ),
                      child: Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 12,
                          vertical: 5,
                        ),
                        child: Text(
                          'L${limit[2]!.substring(1)}',
                          style: text.labelSmall,
                        ),
                      ),
                    ),
                ],
              ),
              const Padding(
                padding: EdgeInsets.symmetric(vertical: 12),
                child: Divider(),
              ),
              if (ends.length == 2) ...[
                end('From', ends[0]),
                const SizedBox(height: 6),
                end('To', ends[1]),
              ] else
                Text(route, style: text.labelMedium),
            ],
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

/// Writes a length of time such as "1 hr 15 min".
String _duration(double minutes) {
  final total = minutes.round();
  if (total < 1) return 'Under 1 min';
  return [
    if (total >= 60) '${total ~/ 60} hr',
    if (total % 60 > 0) '${total % 60} min',
  ].join(' ');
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

  /// Builds one step. A visit is a card with its length and the icon of its
  /// kind. Travel and waiting are quiet lines with their length at the end.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final visit = step.isVisit;
    final end = step._kind == _StepKind.start || step._kind == _StepKind.finish;
    final travel = step._kind == _StepKind.travel;
    final (title, note) = step.titleAndNote;
    final timeWidth = MediaQuery.textScalerOf(context).scale(56);
    final time = step.end == null ? step.start : '${step.start} to ${step.end}';
    final length = step.end == null ? null : _duration(step.minutes);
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
            child: Icon(
              step.icon,
              size: travel ? 18 : 16,
              color: travel ? colors.text : colors.secondaryText,
            ),
          );

    final Widget body;
    if (visit) {
      body = TripCard(
        radius: AppRadii.fieldAll,
        padding: const EdgeInsets.fromLTRB(14, 12, 12, 12),
        child: Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(title, style: text.titleSmall),
                  if (note != null) Text(note, style: text.bodySmall),
                  if (length != null) ...[
                    const SizedBox(height: 6),
                    Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(
                          TripIcons.clock,
                          size: 15,
                          color: colors.secondaryText,
                        ),
                        const SizedBox(width: 6),
                        Text(length, style: text.labelMedium),
                      ],
                    ),
                  ],
                ],
              ),
            ),
            const SizedBox(width: 12),
            Container(
              width: 40,
              height: 40,
              decoration: BoxDecoration(
                color: colors.messageTint,
                borderRadius: AppRadii.thumbAll,
              ),
              child: Icon(
                spot?.icon ?? TripIcons.place,
                size: 20,
                color: colors.link,
              ),
            ),
          ],
        ),
      );
    } else {
      body = Padding(
        padding: EdgeInsets.only(
          left: 14,
          right: 12,
          top: end ? 8 : 6,
          bottom: end ? 8 : 6,
        ),
        child: Row(
          children: [
            Expanded(
              child: Text(
                title,
                style: end
                    ? text.titleSmall
                    : travel
                    ? text.labelMedium
                    : text.bodySmall,
              ),
            ),
            if (length != null) ...[
              const SizedBox(width: 10),
              Text(
                length,
                style: (travel ? text.titleSmall : text.bodySmall)?.copyWith(
                  fontSize: 13.5,
                  fontFeatures: tabular,
                ),
              ),
            ],
          ],
        ),
      );
    }

    /// Builds one half of the rail, left out before the first and after the
    /// last step.
    Widget rail(bool shown) => Expanded(
      child: shown
          ? ColoredBox(color: colors.surface3, child: const SizedBox(width: 2))
          : const SizedBox(width: 2),
    );

    return MergeSemantics(
      child: Stack(
        children: [
          PositionedDirectional(
            start: timeWidth + _railWidth / 2 - 1,
            top: 0,
            bottom: 0,
            width: 2,
            child: Column(children: [rail(!isFirst), rail(!isLast)]),
          ),
          Padding(
            padding: EdgeInsets.symmetric(vertical: visit ? 6 : 1),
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
                          style:
                              (visit || end ? text.titleSmall : text.bodySmall)
                                  ?.copyWith(
                                    fontSize: 14.5,
                                    fontFeatures: tabular,
                                  ),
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
                Expanded(child: body),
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
        text.contains('time remaining') ||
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
    if (text.contains('motorbike')) return TripIcons.motorbike;
    if (RegExp(r'\bbus(es)?\b').hasMatch(text)) return TripIcons.bus;
    if (text.contains('on foot')) return TripIcons.walk;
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
