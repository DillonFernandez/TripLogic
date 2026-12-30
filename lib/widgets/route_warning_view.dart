// Shows by how much a route is too long and which stops could be left out.

import 'package:flutter/material.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/widgets/trip_arc.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class RemovalOption {
  const RemovalOption(this.name, this.saves, this.effect);

  final String name;
  final String saves;
  final String effect;
}

class RouteWarning {
  const RouteWarning({
    required this.needed,
    required this.available,
    required this.more,
    required this.explanation,
    required this.options,
    required this.closing,
    this.intro = '',
  });

  final String needed;
  final String available;
  final String more;
  final String explanation;
  final List<RemovalOption> options;
  final String closing;
  final String intro;

  static const _time = r'((?:\d+ (?:hr|min|sec) ?)+)';
  static final _summary = RegExp(
    '^The selected route needs at least $_time.*'
    'Available time is $_time\\. You need $_time more\\.\$',
  );
  static final _option = RegExp(
    '^Remove (.+) to save $_time\\. (The best remaining order .+)\$',
  );

  /// Reads the warning from the backend's text, keeping words before it apart.
  /// It returns null when the text
  /// looks different from what is expected, so that it can be shown as it is.
  static RouteWarning? parse(String text) {
    final lines = [
      for (final line in text.split('\n'))
        if (line.trim().isNotEmpty) line.trim(),
    ];
    final start = lines.indexWhere(_summary.hasMatch);
    if (start < 0) return null;
    final summary = _summary.firstMatch(lines[start])!;
    final options = <RemovalOption>[];
    final closing = <String>[];
    for (final line in lines.skip(start + 1)) {
      if (line == 'Removal options') continue;
      final option = _option.firstMatch(line);
      if (option != null) {
        options.add(RemovalOption(option[1]!, option[2]!.trim(), option[3]!));
      } else {
        closing.add(line);
      }
    }
    return RouteWarning(
      needed: summary[1]!.trim(),
      available: summary[2]!.trim(),
      more: summary[3]!.trim(),
      explanation: lines[start].replaceFirst(
        RegExp(r' You need [^.]* more\.$'),
        '',
      ),
      options: options,
      closing: closing.join('\n\n'),
      intro: lines.take(start).join('\n\n'),
    );
  }

  /// Turns a duration such as "2 hr 15 min" into minutes.
  static double minutes(String time) {
    var total = 0.0;
    for (final match in RegExp(r'(\d+) (hr|min|sec)').allMatches(time)) {
      final value = double.parse(match[1]!);
      total += switch (match[2]) {
        'hr' => value * 60,
        'min' => value,
        _ => value / 60,
      };
    }
    return total;
  }
}

class RouteWarningView extends StatelessWidget {
  const RouteWarningView({super.key, required this.warning});

  final RouteWarning warning;

  /// Builds the card with the arc, then one card with the stops that could be
  /// removed.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final needed = RouteWarning.minutes(warning.needed);
    final available = RouteWarning.minutes(warning.available);

    /// Builds one figure below the arc with its colour.
    Widget figure(String label, String value, BoxDecoration mark, bool end) =>
        MergeSemantics(
          child: Column(
            crossAxisAlignment: end
                ? CrossAxisAlignment.end
                : CrossAxisAlignment.start,
            children: [
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Container(width: 10, height: 10, decoration: mark),
                  const SizedBox(width: 7),
                  Text(label, style: text.bodySmall),
                ],
              ),
              Text(value, style: text.titleMedium),
            ],
          ),
        );

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        TripCard(
          padding: const EdgeInsets.all(20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const TripStatusLabel(AppStatus.warning, 'Warning'),
              const SizedBox(height: 18),
              Center(
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 308),
                  child: AspectRatio(
                    aspectRatio: 308 / 122,
                    child: Stack(
                      alignment: Alignment.bottomCenter,
                      children: [
                        Positioned.fill(
                          child: ShareArc(
                            share: needed <= 0 ? 1 : available / needed,
                            width: 11,
                            gap: 22,
                            rest: AppColors.warning,
                          ),
                        ),
                        Padding(
                          padding: const EdgeInsets.fromLTRB(44, 0, 44, 8),
                          child: FittedBox(
                            fit: BoxFit.scaleDown,
                            child: Text(
                              'You need\n${warning.more} more.',
                              textAlign: TextAlign.center,
                              style: text.headlineMedium,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
              const SizedBox(height: 18),
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  figure(
                    'Available',
                    warning.available,
                    const BoxDecoration(
                      color: AppColors.primary,
                      shape: BoxShape.circle,
                    ),
                    false,
                  ),
                  figure(
                    'Needed',
                    warning.needed,
                    BoxDecoration(
                      color: AppColors.warning,
                      borderRadius: BorderRadius.circular(3),
                    ),
                    true,
                  ),
                ],
              ),
              const SizedBox(height: 12),
              Text(warning.explanation, style: text.bodySmall),
            ],
          ),
        ),
        if (warning.options.isNotEmpty) ...[
          const SizedBox(height: 26),
          const TripSectionTitle('Removal options'),
          const SizedBox(height: 14),
          TripCard(
            padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 4),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                for (final (index, option) in warning.options.indexed) ...[
                  if (index > 0) const Divider(),
                  MergeSemantics(
                    child: Padding(
                      padding: const EdgeInsets.symmetric(vertical: 14),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text('Remove ${option.name}', style: text.titleSmall),
                          const SizedBox(height: 2),
                          Text(option.effect, style: text.bodySmall),
                          const SizedBox(height: 8),
                          TripStatusLine(
                            'Saves ${option.saves}',
                            status: AppStatus.success,
                            markSize: 15,
                          ),
                        ],
                      ),
                    ),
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
