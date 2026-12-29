// Shows a reply of the assistant with its cards.

import 'package:flutter/material.dart';
import 'package:trip_logic/models/conversation_message.dart';
import 'package:trip_logic/models/recommendation_group.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/widgets/itinerary_text_view.dart';
import 'package:trip_logic/widgets/recommendation_group_view.dart';
import 'package:trip_logic/widgets/route_warning_view.dart';
import 'package:trip_logic/widgets/trip_forecast_card.dart';
import 'package:trip_logic/widgets/trip_spots.dart';
import 'package:trip_logic/widgets/trip_summary_view.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class AssistantMessageView extends StatelessWidget {
  const AssistantMessageView({
    super.key,
    required this.message,
    required this.text,
    required this.showText,
    required this.selectedPlaceIds,
    this.spots = const {},
    this.destination,
    this.navigation,
  });

  final ConversationMessage message;
  final String text;

  /// Whether the text is shown. Place cards often say the same already.
  final bool showText;

  /// The places the traveller has chosen from a group.
  final Set<String> Function(RecommendationGroup) selectedPlaceIds;
  final Map<String, TripSpot> spots;
  final String? destination;

  /// The button or note about opening the route in Google Maps.
  final Widget? navigation;

  /// Turns the message into text beside the logo and cards over the full
  /// width. Text that is not recognised is shown as it is.
  @override
  Widget build(BuildContext context) {
    final (rest, forecast) = TripForecast.take(
      showText ? text : '',
      message.data['tripForecast'],
    );
    final parts = <Widget>[];

    /// Adds text beside the logo unless it is blank.
    void say(String words) {
      if (words.trim().isNotEmpty) parts.add(AssistantText(words.trim()));
    }

    final itinerary = message.type == ConversationMessageType.itinerary
        ? Itinerary.parse(rest)
        : null;
    final summary = message.type == ConversationMessageType.confirmation
        ? TripSummary.parse(rest)
        : null;
    final warning = message.type == ConversationMessageType.warning
        ? RouteWarning.parse(rest)
        : null;

    if (itinerary != null) {
      for (final line in itinerary.intro) {
        if (line.startsWith('Accepted time overrun')) {
          parts.add(_AcceptedOverrun(line));
        } else {
          say(line);
        }
      }
      parts.add(
        ItineraryView(
          itinerary: itinerary,
          spots: spots,
          destination: destination,
        ),
      );
    } else if (summary != null) {
      parts.add(TripSummaryCard(summary: summary, destination: destination));
      say(summary.closing);
    } else if (warning != null) {
      parts.add(RouteWarningView(warning: warning, spots: spots));
      say(warning.closing);
    } else if (rest.isNotEmpty) {
      parts.addAll(_plain(rest));
    }

    if (forecast != null) parts.add(TripForecastCard(forecast: forecast));
    for (final group in message.recommendationGroups) {
      parts.add(
        RecommendationGroupView(
          group: group,
          selectedPlaceIds: selectedPlaceIds(group),
        ),
      );
    }
    if (navigation != null) parts.add(navigation!);
    if (itinerary?.question case final question?) say(question);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final (index, part) in parts.indexed) ...[
          if (index > 0) const SizedBox(height: 20),
          part,
        ],
      ],
    );
  }

  static final _choice = RegExp(r'^(\d{1,2})\. (.+)$');

  /// Builds ordinary text. Numbered choices below it become a card.
  List<Widget> _plain(String text) {
    final Widget? label = switch (message.type) {
      ConversationMessageType.error => const _ErrorLabel(),
      ConversationMessageType.warning => const TripWarningLabel(),
      _ => null,
    };
    final lines = text.split('\n');
    final first = lines.indexWhere(_choice.hasMatch);
    var last = first;
    while (last >= 0 &&
        last + 1 < lines.length &&
        _choice.hasMatch(lines[last + 1])) {
      last++;
    }
    if (first < 0 || last == first) return [AssistantText(text, label: label)];

    final before = lines.take(first).join('\n').trim();
    final after = lines.skip(last + 1).join('\n').trim();
    return [
      if (before.isNotEmpty) AssistantText(before, label: label),
      _Choices([
        for (final line in lines.sublist(first, last + 1))
          (_choice.firstMatch(line)![1]!, _choice.firstMatch(line)![2]!),
      ]),
      if (after.isNotEmpty) AssistantText(after),
    ];
  }
}

/// Text of the assistant beside the logo.
class AssistantText extends StatelessWidget {
  const AssistantText(this.text, {super.key, this.label});

  final String text;
  final Widget? label;

  static const _headings = {'Worth checking before you go'};

  /// Builds the text and shows known headings in bold.
  @override
  Widget build(BuildContext context) {
    final style = Theme.of(context).textTheme.bodyLarge;
    final lines = text.split('\n');
    return AssistantRow(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (label != null) ...[label!, const SizedBox(height: 4)],
          Semantics(
            container: true,
            child: lines.any(_headings.contains)
                ? Text.rich(
                    TextSpan(
                      children: [
                        for (final (index, line) in lines.indexed)
                          TextSpan(
                            text: index < lines.length - 1 ? '$line\n' : line,
                            style: _headings.contains(line)
                                ? const TextStyle(fontWeight: FontWeight.w600)
                                : null,
                          ),
                      ],
                    ),
                    style: style,
                  )
                : Text(text, style: style),
          ),
        ],
      ),
    );
  }
}

/// Places something of the assistant beside the logo.
class AssistantRow extends StatelessWidget {
  const AssistantRow({super.key, required this.child});

  final Widget child;

  /// Builds the row and lines the logo up with the first line of text.
  @override
  Widget build(BuildContext context) => Row(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      const TripBrandMark(size: 28),
      const SizedBox(width: 12),
      Expanded(
        child: Padding(padding: const EdgeInsets.only(top: 2), child: child),
      ),
    ],
  );
}

class _ErrorLabel extends StatelessWidget {
  const _ErrorLabel();

  /// Builds the word "Error" behind its red mark.
  @override
  Widget build(BuildContext context) => Row(
    mainAxisSize: MainAxisSize.min,
    children: [
      const TripStatusMark(AppStatus.error, size: 17),
      const SizedBox(width: 9),
      Text('Error', style: Theme.of(context).textTheme.titleSmall),
    ],
  );
}

class _Choices extends StatelessWidget {
  const _Choices(this.choices);

  final List<(String, String)> choices;

  /// Builds the numbered places to choose from. The first part of a place is
  /// its name, the rest its district and province.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;

    /// Splits "Madampe, Uraliyagara, Puttalam District, North Western
    /// Province" into the place and the area it lies in.
    (String, String) split(String label) {
      final parts = label.split(', ');
      final area = parts.indexWhere(
        (part) => part.endsWith('District') || part.endsWith('Province'),
      );
      final cut = area > 0 ? area : 1;
      return (parts.take(cut).join(', '), parts.skip(cut).join(', '));
    }

    return TripCard(
      padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 4),
      child: Column(
        children: [
          for (final (index, (number, label)) in choices.indexed) ...[
            if (index > 0) const Divider(indent: 40),
            MergeSemantics(
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 13),
                child: Row(
                  children: [
                    TripNumberMark(number),
                    const SizedBox(width: 14),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(split(label).$1, style: text.titleSmall),
                          if (split(label).$2.isNotEmpty)
                            Text(split(label).$2, style: text.bodySmall),
                        ],
                      ),
                    ),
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

class _AcceptedOverrun extends StatelessWidget {
  const _AcceptedOverrun(this.text);

  final String text;

  /// Builds the reminder that the traveller accepted a longer route.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final split = text.indexOf('. ');
    return TripCard(
      color: colors.warningTint,
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Padding(
            padding: EdgeInsets.only(top: 1),
            child: TripStatusMark(AppStatus.warning, size: 19),
          ),
          const SizedBox(width: 13),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  split < 0 ? text : text.substring(0, split),
                  style: theme.titleSmall,
                ),
                if (split >= 0)
                  Text(
                    text.substring(split + 2),
                    style: theme.bodySmall?.copyWith(color: colors.text),
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
