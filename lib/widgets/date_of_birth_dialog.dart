// Lets the traveller choose a date of birth.

import 'package:flutter/material.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/theme/trip_photos.dart';
import 'package:trip_logic/widgets/trip_dialog.dart';

class DateOfBirthDialog extends StatefulWidget {
  const DateOfBirthDialog({
    super.key,
    required this.initial,
    required this.first,
    required this.last,
  });

  final DateTime initial;
  final DateTime first;
  final DateTime last;

  /// Creates the state that holds the chosen date.
  @override
  State<DateOfBirthDialog> createState() => _DateOfBirthDialogState();
}

class _DateOfBirthDialogState extends State<DateOfBirthDialog> {
  static const _yearRow = 50.0;

  late DateTime _date = widget.initial;
  late DateTime _month = DateTime(_date.year, _date.month);
  bool _choosingYear = true;
  late final _years = ScrollController(
    initialScrollOffset:
        (((_date.year - widget.first.year) ~/ 3 - 2) * _yearRow).clamp(
          0,
          double.infinity,
        ),
  );

  /// Releases the list of years.
  @override
  void dispose() {
    _years.dispose();
    super.dispose();
  }

  /// Takes a year and shows its days. The day moves when the new month is
  /// shorter or the date would lie outside the allowed range.
  void _pickYear(int year) {
    final days = DateUtils.getDaysInMonth(year, _date.month);
    var date = DateTime(year, _date.month, _date.day.clamp(1, days));
    if (date.isAfter(widget.last)) date = widget.last;
    if (date.isBefore(widget.first)) date = widget.first;
    setState(() {
      _date = date;
      _month = DateTime(date.year, date.month);
      _choosingYear = false;
    });
  }

  /// Whether a month has any day that can be chosen.
  bool _allowed(DateTime month) =>
      !month.isAfter(widget.last) &&
      !month.isBefore(DateTime(widget.first.year, widget.first.month));

  /// Builds the popup with the years first and the days of a month after that.
  @override
  Widget build(BuildContext context) {
    final words = MaterialLocalizations.of(context);
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final before = DateTime(_month.year, _month.month - 1);
    final after = DateTime(_month.year, _month.month + 1);

    /// Builds one arrow that moves by a month.
    Widget arrow(IconData icon, String label, DateTime month) => IconButton(
      tooltip: label,
      icon: Icon(icon, size: 18),
      onPressed: _allowed(month) ? () => setState(() => _month = month) : null,
    );

    return TripDialog(
      photo: TripPhoto.duskShore,
      icon: TripIcons.calendar,
      overline: 'Select date of birth',
      title: words.formatMediumDate(_date),
      actionLabel: 'Select',
      onAction: () => Navigator.pop(context, _date),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Semantics(
                button: true,
                child: InkWell(
                  borderRadius: AppRadii.pillAll,
                  onTap: () => setState(() => _choosingYear = !_choosingYear),
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(minHeight: 48),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(
                          words.formatMonthYear(_month),
                          style: text.titleSmall,
                        ),
                        const SizedBox(width: 8),
                        Icon(
                          _choosingYear
                              ? TripIcons.chevronUp
                              : TripIcons.chevronDown,
                          size: 14,
                          color: colors.link,
                        ),
                      ],
                    ),
                  ),
                ),
              ),
              const Spacer(),
              if (!_choosingYear) ...[
                arrow(TripIcons.back, 'Previous month', before),
                arrow(TripIcons.chevronRight, 'Next month', after),
              ],
            ],
          ),
          if (_choosingYear)
            SizedBox(height: 250, child: _buildYears())
          else
            _buildDays(text, words),
        ],
      ),
    );
  }

  /// Builds the grid of years, scrolled to the chosen one.
  Widget _buildYears() => GridView.builder(
    controller: _years,
    padding: EdgeInsets.zero,
    gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(
      crossAxisCount: 3,
      mainAxisExtent: _yearRow,
    ),
    itemCount: widget.last.year - widget.first.year + 1,
    itemBuilder: (context, index) {
      final year = widget.first.year + index;
      return Padding(
        padding: const EdgeInsets.symmetric(horizontal: 3, vertical: 2),
        child: _Choice(
          label: '$year',
          selected: year == _date.year,
          onTap: () => _pickYear(year),
        ),
      );
    },
  );

  /// Builds the days of the month below the first letters of the weekdays.
  Widget _buildDays(TextTheme text, MaterialLocalizations words) {
    final offset = DateUtils.firstDayOffset(_month.year, _month.month, words);
    final count = DateUtils.getDaysInMonth(_month.year, _month.month);
    return Column(
      children: [
        ExcludeSemantics(
          child: Row(
            children: [
              for (var day = 0; day < 7; day++)
                Expanded(
                  child: Center(
                    child: Text(
                      words.narrowWeekdays[(words.firstDayOfWeekIndex + day) %
                          7],
                      style: text.labelSmall,
                    ),
                  ),
                ),
            ],
          ),
        ),
        const SizedBox(height: 4),
        SizedBox(
          height: 45.0 * ((offset + count) / 7).ceil(),
          child: GridView(
            padding: EdgeInsets.zero,
            physics: const NeverScrollableScrollPhysics(),
            gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(
              crossAxisCount: 7,
              mainAxisExtent: 45,
            ),
            children: [
              for (var blank = 0; blank < offset; blank++)
                const SizedBox.shrink(),
              for (var day = 1; day <= count; day++) _buildDay(day, words),
            ],
          ),
        ),
      ],
    );
  }

  /// Builds one day. Days outside the allowed range are off.
  Widget _buildDay(int day, MaterialLocalizations words) {
    final date = DateTime(_month.year, _month.month, day);
    final off = date.isAfter(widget.last) || date.isBefore(widget.first);
    return _Choice(
      label: '$day',
      description: words.formatFullDate(date),
      selected: DateUtils.isSameDay(date, _date),
      round: true,
      onTap: off ? null : () => setState(() => _date = date),
    );
  }
}

class _Choice extends StatelessWidget {
  const _Choice({
    required this.label,
    required this.selected,
    required this.onTap,
    this.description,
    this.round = false,
  });

  final String label;
  final String? description;
  final bool selected;
  final bool round;
  final VoidCallback? onTap;

  /// Builds one year or day. The chosen one lies on the main colour.
  @override
  Widget build(BuildContext context) {
    final colors = TripColors.of(context);
    final ShapeBorder shape = round
        ? const CircleBorder()
        : const StadiumBorder();
    return Semantics(
      button: true,
      enabled: onTap != null,
      selected: selected,
      label: description ?? label,
      onTap: onTap,
      excludeSemantics: true,
      child: Material(
        color: selected ? AppColors.primary : AppColors.transparent,
        shape: shape,
        child: InkWell(
          customBorder: shape,
          onTap: onTap,
          child: Center(
            child: Text(
              label,
              textScaler: MediaQuery.textScalerOf(
                context,
              ).clamp(maxScaleFactor: 1.3),
              style: Theme.of(context).textTheme.bodyLarge?.copyWith(
                fontWeight: selected ? FontWeight.w600 : null,
                color: selected
                    ? AppColors.white
                    : onTap == null
                    ? colors.secondaryText.withValues(alpha: .5)
                    : null,
              ),
            ),
          ),
        ),
      ),
    );
  }
}
