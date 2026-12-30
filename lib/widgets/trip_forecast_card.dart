// Shows the weather forecast of a trip.

import 'package:flutter/material.dart';
import 'package:trip_logic/models/recommendation_group.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

/// Chooses the icon that fits a description of the weather.
IconData weatherIcon(String conditions) {
  final text = conditions.toLowerCase();
  final bright = text.contains('clear') || text.contains('partly');
  if (text.contains('thunder')) return TripIcons.storm;
  if (text.contains('rain') ||
      text.contains('drizzle') ||
      text.contains('shower')) {
    return bright ? TripIcons.partlySunny : TripIcons.rain;
  }
  if (text.contains('fog')) return TripIcons.fog;
  if (text.contains('partly')) return TripIcons.partlySunny;
  if (bright) return TripIcons.sun;
  return TripIcons.cloud;
}

class ForecastDay {
  const ForecastDay({
    required this.label,
    this.conditions = '',
    this.temperature,
    this.rain,
    this.note,
  });

  final String label;
  final String conditions;
  final String? temperature;
  final String? rain;
  final String? note;
}

class ForecastPlace {
  const ForecastPlace(this.name, this.days);

  final String name;
  final List<ForecastDay> days;
}

class TripForecast {
  const TripForecast(this.places, this.notes, {this.title = _heading});

  final List<ForecastPlace> places;
  final List<String> notes;
  final String title;

  static const _heading = 'Trip forecast';
  static const _todayHeading = "Today's weather";
  static final _todayPlace = RegExp(r'^([^:]+): (.+)$');
  static final _day = RegExp(r'^([A-Z][a-z]{2} \d{1,2} [A-Z][a-z]{2}): (.+)$');
  static final _temperature = RegExp(r'^(-?[\d.]+(?: to -?[\d.]+)?) °C$');
  static final _rain = RegExp(r'^up to ([\d.]+%) precipitation chance$');

  /// Takes the forecast out of a message. It returns the remaining text and
  /// the forecast, which is null when the message has none. The figures of a
  /// weather answer keep the whole text above their card.
  static (String, TripForecast?) take(
    String text,
    Object? data, [
    Object? answer,
  ]) {
    final lines = text.split('\n');
    final start = lines.indexWhere((line) => line.trim().startsWith(_heading));
    if (start < 0) {
      final asked = _fromData(answer, const [], title: 'Weather');
      if (asked != null) return (text, asked);
      final saved = _fromData(data, const []);
      return saved != null ? (text, saved) : _takeToday(text);
    }
    var end = lines.indexWhere((line) => line.trim().isEmpty, start + 1);
    if (end < 0) end = lines.length;

    final places = <ForecastPlace>[];
    final notes = <String>[];
    String? name;
    for (var index = start + 1; index < end; index++) {
      final line = lines[index].trim();
      final day = _day.firstMatch(line);
      if (day == null) {
        final next = index + 1 < end ? lines[index + 1].trim() : '';
        if (_day.hasMatch(next)) {
          name = line;
        } else {
          notes.add(line);
        }
        continue;
      }
      if (name != null || places.isEmpty) {
        places.add(ForecastPlace(name ?? '', []));
        name = null;
      }
      places.last.days.add(_readDay(day[1]!, day[2]!));
    }
    final rest = _without(lines, start, end);
    final saved = _fromData(data, notes);
    if (saved != null) return (rest, saved);
    if (places.isEmpty) return (text, null);
    return (rest, TripForecast(places, notes));
  }

  /// Takes out today's weather, which is shown while the visit date is still
  /// unknown. Each place has one line, followed by the request for a date.
  static (String, TripForecast?) _takeToday(String text) {
    final lines = text.split('\n');
    final start = lines.indexWhere((line) => line.trim() == _todayHeading);
    if (start < 0) return (text, null);
    var end = lines.indexWhere((line) => line.trim().isEmpty, start + 1);
    if (end < 0) end = lines.length;

    final places = <ForecastPlace>[];
    final notes = <String>[];
    for (final line in lines.sublist(start + 1, end)) {
      if (_todayPlace.firstMatch(line.trim()) case final match?) {
        places.add(ForecastPlace(match[1]!, [_readDay('Today', match[2]!)]));
      } else {
        notes.add(line.trim());
      }
    }
    if (places.isEmpty) return (text, null);
    return (
      _without(lines, start, end),
      TripForecast(places, notes, title: _todayHeading),
    );
  }

  /// Joins the lines around the part that became a card.
  static String _without(List<String> lines, int start, int end) => [
    ...lines.take(start),
    ...lines.skip(end),
  ].join('\n').replaceAll(RegExp(r'\n{3,}'), '\n\n').trim();

  /// Reads one line such as "Rain · 21 to 26 °C · up to 63% precipitation
  /// chance".
  static ForecastDay _readDay(String label, String details) {
    String? temperature, rain;
    final conditions = <String>[], notes = <String>[];
    for (final part in details.split(' · ')) {
      if (_temperature.firstMatch(part) case final match?) {
        temperature = match[1];
      } else if (_rain.firstMatch(part) case final match?) {
        rain = match[1];
      } else if (part.startsWith('some hours') ||
          part.startsWith('may affect') ||
          part.startsWith('no ')) {
        notes.add(_sentence(part));
      } else {
        conditions.add(part);
      }
    }
    return ForecastDay(
      label: label,
      conditions: conditions.join(', '),
      temperature: temperature,
      rain: rain,
      note: notes.isEmpty ? null : notes.join('. '),
    );
  }

  /// Reads the forecast that the backend saves next to the message. It is
  /// complete, while the text can be shortened.
  static TripForecast? _fromData(
    Object? data,
    List<String> notes, {
    String title = _heading,
  }) {
    if (data is! List) return null;
    final places = <ForecastPlace>[
      for (final place in data)
        if (place case {
          'name': final String name,
          'days': final List days,
        } when days.any((day) => day is Map && day['date'] is String))
          ForecastPlace(name.split(',').first, [
            for (final day in days)
              if (day case {'date': final String date}) _savedDay(date, day),
          ]),
    ];
    if (places.isEmpty) return null;
    return TripForecast(places, [
      for (final note in notes)
        if (!note.contains('could not fit in this message')) note,
    ], title: title);
  }

  /// Reads one saved day.
  static ForecastDay _savedDay(String date, Map day) {
    /// Writes a number without a needless ".0".
    String number(num value) =>
        value == value.roundToDouble() ? '${value.round()}' : '$value';

    final low = day['temperatureMinC'];
    final high = day['temperatureMaxC'];
    final chance = day['precipitationProbabilityMax'];
    final conditions = [
      if (day['conditions'] case final List items) ...items.whereType<String>(),
    ].join(', ');
    final hours = day['availableHours'];
    final risky = day['elevatedRiskHours'];
    final known = forecastDescription(day) != null;
    return ForecastDay(
      label: _label(date),
      conditions: conditions,
      temperature: low is num && high is num
          ? low == high
                ? number(low)
                : '${number(low)} to ${number(high)}'
          : null,
      rain: chance is num ? '${number(chance)}%' : null,
      note: [
        if (!known) 'No forecast available',
        if (known && hours is num && hours > 0 && hours < 24)
          'Some hours missing',
        if (risky is num && risky >= 3) 'May affect outdoor plans',
      ].join('. ').nullIfEmpty,
    );
  }

  /// Writes a date such as "Mon 28 Dec".
  static String _label(String date) {
    final day = DateTime.tryParse(date);
    if (day == null) return date;
    const weekdays = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
    const months = [
      'Jan',
      'Feb',
      'Mar',
      'Apr',
      'May',
      'Jun',
      'Jul',
      'Aug',
      'Sep',
      'Oct',
      'Nov',
      'Dec',
    ];
    return '${weekdays[day.weekday - 1]} ${day.day} ${months[day.month - 1]}';
  }

  /// Starts a text with a capital letter.
  static String _sentence(String text) =>
      text[0].toUpperCase() + text.substring(1);
}

extension on String {
  /// Null instead of a blank text.
  String? get nullIfEmpty => isEmpty ? null : this;
}

class TripForecastCard extends StatefulWidget {
  const TripForecastCard({super.key, required this.forecast});

  final TripForecast forecast;

  /// Creates the state that remembers whether the days are open.
  @override
  State<TripForecastCard> createState() => _TripForecastCardState();
}

class _TripForecastCardState extends State<TripForecastCard> {
  bool _open = false;

  /// Builds the first day as a summary, or all days with their details.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final forecast = widget.forecast;
    final place = forecast.places.first;
    final days = place.days;
    final first = days.first;
    final single =
        forecast.places.length == 1 && days.length == 1 && first.note == null;
    final open = _open && !single;
    final range = days.length == 1
        ? (first.label == 'Today' ? '' : first.label)
        : '${_shortDay(first.label)} to ${_shortDay(days.last.label)}';

    return TripCard(
      child: AnimatedSize(
        duration: const Duration(milliseconds: 220),
        curve: Curves.easeOutCubic,
        alignment: Alignment.topCenter,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Semantics(
                        header: true,
                        child: Text(forecast.title, style: text.titleSmall),
                      ),
                      Text(
                        [
                          if (forecast.places.length == 1) place.name,
                          if (forecast.places.length > 1)
                            '${forecast.places.length} places',
                          range,
                        ].where((part) => part.isNotEmpty).join(' · '),
                        style: text.bodySmall,
                      ),
                    ],
                  ),
                ),
                if (!single)
                  TripCircleButton(
                    icon: open ? TripIcons.chevronUp : TripIcons.chevronDown,
                    iconSize: 18,
                    size: 40,
                    tooltip: 'Daily forecast details',
                    onPressed: () => setState(() => _open = !_open),
                  ),
              ],
            ),
            const SizedBox(height: 10),
            if (!open)
              _summary(context, first)
            else ...[
              Text('Daily forecast details', style: text.bodySmall),
              for (final place in forecast.places) ...[
                if (forecast.places.length > 1)
                  Padding(
                    padding: const EdgeInsets.only(top: 12),
                    child: Text(place.name, style: text.titleSmall),
                  ),
                for (final (index, day) in place.days.indexed) ...[
                  if (index > 0) const Divider(indent: 42),
                  _dayRow(context, day),
                ],
              ],
            ],
            for (final note in forecast.notes)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(
                  note,
                  style: text.bodySmall?.copyWith(color: colors.text),
                ),
              ),
          ],
        ),
      ),
    );
  }

  /// Leaves out the weekday, as in "28 Dec".
  static String _shortDay(String label) => label.split(' ').skip(1).join(' ');

  /// Builds the large summary of one day.
  Widget _summary(BuildContext context, ForecastDay day) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Icon(weatherIcon(day.conditions), size: 44, color: colors.text),
            const SizedBox(width: 18),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  if (day.temperature != null)
                    Text.rich(
                      TextSpan(
                        text: day.temperature,
                        children: [
                          TextSpan(text: ' °C', style: text.bodySmall),
                        ],
                      ),
                      style: text.headlineMedium,
                    ),
                  Text(
                    day.conditions.isEmpty
                        ? day.note ?? 'No forecast available'
                        : day.conditions,
                    style: text.labelMedium,
                  ),
                ],
              ),
            ),
          ],
        ),
        if (day.rain != null) ...[
          const SizedBox(height: 12),
          Row(
            children: [
              Icon(TripIcons.drop, size: 17, color: colors.secondaryText),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  'Up to ${day.rain} precipitation chance',
                  style: text.bodySmall,
                ),
              ),
            ],
          ),
        ],
      ],
    );
  }

  /// Builds one day of the open list.
  Widget _dayRow(BuildContext context, ForecastDay day) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final details = [
      if (day.conditions.isNotEmpty) day.conditions,
      ?day.note,
    ].join('. ');
    return MergeSemantics(
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 12),
        child: Row(
          children: [
            Icon(weatherIcon(day.conditions), size: 27, color: colors.text),
            const SizedBox(width: 15),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(day.label, style: text.titleSmall),
                  if (details.isNotEmpty) Text(details, style: text.bodySmall),
                ],
              ),
            ),
            const SizedBox(width: 10),
            Column(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: [
                if (day.temperature != null)
                  Text('${day.temperature} °C', style: text.titleSmall),
                if (day.rain != null)
                  Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(
                        TripIcons.drop,
                        size: 14,
                        color: colors.secondaryText,
                      ),
                      const SizedBox(width: 3),
                      Text(day.rain!, style: text.bodySmall),
                    ],
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
