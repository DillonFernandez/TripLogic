// Shows a plain-text itinerary as a readable timeline.

import 'package:flutter/material.dart';
import 'package:trip_logic/theme/app_theme.dart';

class ItineraryTextView extends StatelessWidget {
  const ItineraryTextView({super.key, required this.text});

  final String text;

  static final RegExp _timedLine = RegExp(
    r'^(\d{1,2}:\d{2}(?::\d{2})?)(?: to (\d{1,2}:\d{2}(?::\d{2})?))? (.+)$',
  );

  static final RegExp _retiredHours = RegExp(
    r'^(?:Opening hours are unverified for |Scheduled visits use listed regular hours|'
    r'The itinerary uses listed regular hours)',
  );

  /// Sorts the plain lines from the backend into day headings, timelines and
  /// notes. Only the layout changes, and the opening-hours lines of older chats
  /// are left out.
  @override
  Widget build(BuildContext context) {
    final blocks = <Widget>[];
    var steps = <_ItineraryStep>[];
    var notes = <String>[];

    var hasTimeline = false;

    /// Ends the current timeline, so the next part starts below it.
    void flushSteps() {
      if (steps.isEmpty) return;
      blocks.add(_Timeline(steps: steps));
      steps = [];
      hasTimeline = true;
    }

    /// Ends the current group of notes. Notes after a timeline get the
    /// title "Trip notes".
    void flushNotes() {
      if (notes.isEmpty) return;
      blocks.add(_Notes(lines: notes, title: hasTimeline ? 'Trip notes' : null));
      notes = [];
    }

    for (final raw in text.split('\n')) {
      final line = raw
          .trim()
          .replaceFirst('Wait for listed opening', 'Wait')
          .replaceFirst(' waiting for opening', ' waiting');
      if (line.isEmpty || _retiredHours.hasMatch(line)) continue;

      final timed = _timedLine.firstMatch(line);
      if (timed != null) {
        flushNotes();
        steps.add(
          _ItineraryStep(
            start: timed.group(1)!,
            end: timed.group(2),
            label: timed.group(3)!,
          ),
        );
        continue;
      }

      if (line.contains('→') && line.contains(' · ')) {
        flushSteps();
        flushNotes();
        blocks.add(_DayHeader(text: line));
        continue;
      }

      if (line.startsWith('Your ') || line.startsWith('Trip forecast')) {
        flushSteps();
        flushNotes();
        blocks.add(_Heading(text: line));
        continue;
      }

      flushSteps();
      notes.add(line);
    }
    flushSteps();
    flushNotes();

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (var index = 0; index < blocks.length; index++) ...[
          if (index > 0) const SizedBox(height: 14),
          blocks[index],
        ],
      ],
    );
  }
}

enum _StepKind { start, finish, travel, pause, visit }

class _ItineraryStep {
  _ItineraryStep({required this.start, required this.end, required this.label});

  final String start;
  final String? end;
  final String label;

  static final RegExp _travel = RegExp(
    r'^(Drive|Walk|Cycle|Travel by wheelchair|Travel) to ',
  );

  /// Works out what a line is about from the way the backend words it.
  _StepKind get kind {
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
  IconData get icon => switch (kind) {
    _StepKind.start => Icons.trip_origin_rounded,
    _StepKind.finish => Icons.flag_outlined,
    _StepKind.pause => Icons.hourglass_empty_rounded,
    _StepKind.visit => Icons.place_outlined,
    _StepKind.travel =>
      label.startsWith('Walk')
          ? Icons.directions_walk_rounded
          : label.startsWith('Cycle')
          ? Icons.directions_bike_rounded
          : label.startsWith('Travel by wheelchair')
          ? Icons.accessible_rounded
          : Icons.directions_car_outlined,
  };

  /// Splits "Name (note)" into two parts, so the note can appear in smaller
  /// text. Only visits have such notes.
  (String, String?) get titleAndNote {
    final match = RegExp(r'^(.*\S) \(([^()]*)\)$').firstMatch(label);
    if (kind != _StepKind.visit || match == null) return (label, null);
    return (match.group(1)!, match.group(2));
  }
}

class _Heading extends StatelessWidget {
  const _Heading({required this.text});

  final String text;

  /// Builds the title of the itinerary as a heading for screen readers.
  @override
  Widget build(BuildContext context) {
    return Semantics(
      header: true,
      child: Text(text, style: Theme.of(context).textTheme.titleSmall),
    );
  }
}

class _DayHeader extends StatelessWidget {
  const _DayHeader({required this.text});

  final String text;

  /// Builds the heading of a day with its date and route.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    return Semantics(
      header: true,
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.fromLTRB(12, 10, 12, 10),
        decoration: BoxDecoration(
          color: AppTheme.controlSurface(colors),
          borderRadius: AppRadii.smallAll,
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(
              Icons.calendar_today_outlined,
              size: 16,
              color: AppTheme.brandText(colors),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                text,
                style: theme.textTheme.labelMedium?.copyWith(height: 1.4),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _Timeline extends StatelessWidget {
  const _Timeline({required this.steps});

  final List<_ItineraryStep> steps;

  /// Builds the steps of one day below each other.
  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        for (var index = 0; index < steps.length; index++)
          _TimelineRow(step: steps[index], isLast: index == steps.length - 1),
      ],
    );
  }
}

class _TimelineRow extends StatelessWidget {
  const _TimelineRow({required this.step, required this.isLast});

  final _ItineraryStep step;
  final bool isLast;

  /// Builds one step with its time, marker and text. The marker is laid over
  /// the row and takes its height, so the row is measured only once. Space is
  /// left for it and for the gap below.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final kind = step.kind;
    final major = kind != _StepKind.travel && kind != _StepKind.pause;
    final brand = AppTheme.brandText(colors);
    final (title, note) = step.titleAndNote;
    final time = step.end == null ? step.start : '${step.start} to ${step.end}';

    return MergeSemantics(
      child: Stack(
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              SizedBox(
                width: 62,
                child: Padding(
                  padding: const EdgeInsets.only(top: 1),
                  child: Semantics(
                    label: time,
                    excludeSemantics: true,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          step.start,
                          style: theme.textTheme.labelMedium?.copyWith(
                            color: major
                                ? colors.onSurface
                                : colors.onSurfaceVariant,
                            fontFeatures: const [FontFeature.tabularFigures()],
                          ),
                        ),
                        if (step.end != null)
                          Text(
                            step.end!,
                            style: theme.textTheme.labelSmall?.copyWith(
                              color: colors.onSurfaceVariant,
                              fontWeight: FontWeight.w500,
                              letterSpacing: 0,
                              fontFeatures: const [
                                FontFeature.tabularFigures(),
                              ],
                            ),
                          ),
                      ],
                    ),
                  ),
                ),
              ),
              const SizedBox(width: 30),
              Expanded(
                child: Padding(
                  padding: EdgeInsets.only(bottom: isLast ? 0 : 14),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Padding(
                        padding: const EdgeInsets.only(top: 1),
                        child: Icon(
                          step.icon,
                          size: major ? 17 : 15,
                          color: major ? brand : colors.onSurfaceVariant,
                        ),
                      ),
                      const SizedBox(width: 6),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              title,
                              style: major
                                  ? theme.textTheme.titleSmall
                                  : theme.textTheme.bodySmall,
                            ),
                            if (note != null) ...[
                              const SizedBox(height: 2),
                              Text(note, style: theme.textTheme.bodySmall),
                            ],
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ],
          ),
          PositionedDirectional(
            start: 62,
            width: 22,
            top: 0,
            bottom: 0,
            child: Column(
              children: [
                const SizedBox(height: 4),
                Container(
                  width: major ? 10 : 7,
                  height: major ? 10 : 7,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: major ? brand : colors.surface,
                    border: major
                        ? null
                        : Border.all(color: colors.outline, width: 1.5),
                  ),
                ),
                if (!isLast)
                  Expanded(
                    child: Container(
                      width: 1.5,
                      margin: const EdgeInsets.symmetric(vertical: 3),
                      color: colors.outlineVariant,
                    ),
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _Notes extends StatelessWidget {
  const _Notes({required this.lines, this.title});

  final List<String> lines;
  final String? title;

  static final RegExp _labelled = RegExp(r'^([^:.]{2,40}): (.+)$');

  /// Builds the notes and shows the part before a colon in bold.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final body = theme.textTheme.bodySmall?.copyWith(
      color: colors.onSurface,
      height: 1.45,
    );

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.fromLTRB(12, 10, 12, 10),
      decoration: BoxDecoration(
        color: AppTheme.controlSurface(colors),
        borderRadius: AppRadii.smallAll,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (title != null) ...[
            Semantics(
              header: true,
              child: Text(title!, style: theme.textTheme.labelMedium),
            ),
            const SizedBox(height: 8),
          ],
          for (var index = 0; index < lines.length; index++) ...[
            if (index > 0) const SizedBox(height: 6),
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Padding(
                  padding: const EdgeInsets.only(top: 7, right: 8),
                  child: Container(
                    width: 4,
                    height: 4,
                    decoration: BoxDecoration(
                      color: colors.onSurfaceVariant,
                      shape: BoxShape.circle,
                    ),
                  ),
                ),
                Expanded(
                  child: switch (_labelled.firstMatch(lines[index])) {
                    final match? => Text.rich(
                      TextSpan(
                        children: [
                          TextSpan(
                            text: '${match.group(1)}: ',
                            style: const TextStyle(fontWeight: FontWeight.w700),
                          ),
                          TextSpan(text: match.group(2)),
                        ],
                      ),
                      style: body,
                    ),
                    null => Text(lines[index], style: body),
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
