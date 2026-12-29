// Lets the traveller enter a phone number and choose its country.

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_country_selector/flutter_country_selector.dart'
    show
        CountrySelectorLocalization,
        CountrySelectorLocalizationEn,
        DynamicLocalization;
import 'package:phone_form_field/phone_form_field.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/widgets/trip_fields.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class PhoneNumberField extends StatefulWidget {
  const PhoneNumberField({
    super.key,
    required this.controller,
    required this.enabled,
    required this.validator,
    required this.onProblem,
  });

  final PhoneController controller;
  final bool enabled;
  final String? Function(PhoneNumber?) validator;

  /// Receives the problem with the number, or null when it is fine.
  final ValueChanged<String?> onProblem;

  /// Creates the state that knows whether the field is being edited.
  @override
  State<PhoneNumberField> createState() => _PhoneNumberFieldState();
}

class _PhoneNumberFieldState extends State<PhoneNumberField> {
  final _focus = FocusNode();
  String? _problem;

  /// Redraws the outline when the focus changes.
  @override
  void initState() {
    super.initState();
    _focus.addListener(() => setState(() {}));
  }

  /// Releases the focus.
  @override
  void dispose() {
    _focus.dispose();
    super.dispose();
  }

  /// Checks the number and reports the result, which is shown below the whole
  /// group of fields. It waits for the current frame to end first.
  String? _validate(PhoneNumber? number) {
    final problem = widget.validator(number);
    if (problem != _problem) {
      _problem = problem;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted) return;
        setState(() {});
        widget.onProblem(problem);
      });
    }
    return problem;
  }

  /// Opens the list of countries and takes the chosen one.
  Future<void> _chooseCountry() async {
    final chosen = await Navigator.of(context).push<IsoCode>(
      MaterialPageRoute(
        builder: (_) => _CountryPage(selected: widget.controller.value.isoCode),
      ),
    );
    if (!mounted || chosen == null) return;
    widget.controller.changeCountry(chosen);
  }

  /// Builds the country button next to the number. The field is made new for
  /// each country, because it only then knows how long a number can be.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    return Container(
      foregroundDecoration: tripFieldOutline(
        context,
        focused: _focus.hasFocus,
        failed: _problem != null,
      ),
      padding: const EdgeInsets.fromLTRB(18, 10, 18, 4),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Phone number', style: text.labelSmall),
          ListenableBuilder(
            listenable: widget.controller,
            builder: (context, _) {
              final country = widget.controller.value.isoCode;
              return Row(
                children: [
                  Semantics(
                    button: true,
                    enabled: widget.enabled,
                    label:
                        '${countryName(context, country)} +${dialCode(country)}',
                    onTap: widget.enabled ? _chooseCountry : null,
                    excludeSemantics: true,
                    child: InkWell(
                      onTap: widget.enabled ? _chooseCountry : null,
                      borderRadius: AppRadii.thumbAll,
                      child: ConstrainedBox(
                        constraints: const BoxConstraints(minHeight: 40),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Text(
                              flagOf(country),
                              textScaler: TextScaler.noScaling,
                              style: const TextStyle(fontSize: 19),
                            ),
                            const SizedBox(width: 8),
                            Text(
                              '+${dialCode(country)}',
                              style: text.bodyLarge,
                            ),
                            const SizedBox(width: 9),
                            Icon(
                              TripIcons.chevronDown,
                              size: 12,
                              color: colors.secondaryText,
                            ),
                            const SizedBox(width: 12),
                          ],
                        ),
                      ),
                    ),
                  ),
                  Expanded(
                    child: PhoneFormField(
                      key: ValueKey(country),
                      controller: widget.controller,
                      focusNode: _focus,
                      enabled: widget.enabled,
                      autofillHints: const [AutofillHints.telephoneNumber],
                      shouldLimitLengthByCountry: true,
                      isCountrySelectionEnabled: false,
                      countryButtonStyle: const CountryButtonStyle(
                        padding: EdgeInsets.zero,
                        showFlag: false,
                        showDialCode: false,
                        showDropdownIcon: false,
                      ),
                      style: text.bodyLarge,
                      decoration: const InputDecoration(
                        hintText: 'Add phone number',
                        prefixIconConstraints: BoxConstraints(),
                        contentPadding: EdgeInsets.symmetric(vertical: 8),
                        errorStyle: TextStyle(fontSize: 0, height: 0),
                      ),
                      validator: _validate,
                    ),
                  ),
                ],
              );
            },
          ),
        ],
      ),
    );
  }
}

/// The dialling code of a country without the plus sign.
String dialCode(IsoCode country) =>
    PhoneNumber(isoCode: country, nsn: '').countryCode;

/// The name of a country.
String countryName(BuildContext context, IsoCode country) =>
    (CountrySelectorLocalization.of(context) ?? CountrySelectorLocalizationEn())
        .countryName(country);

/// The flag of a country as an emoji, made from the two letters of its code.
String flagOf(IsoCode country) => String.fromCharCodes([
  for (final letter in country.name.codeUnits) 0x1F1E6 + letter - 0x41,
]);

class _CountryPage extends StatefulWidget {
  const _CountryPage({required this.selected});

  final IsoCode selected;

  /// Creates the state that holds the search text.
  @override
  State<_CountryPage> createState() => _CountryPageState();
}

class _CountryPageState extends State<_CountryPage> {
  String _query = '';

  static const _plain = {
    'å': 'a', 'ã': 'a', 'á': 'a', 'ä': 'a', 'ç': 'c', //
    'é': 'e', 'è': 'e', 'í': 'i', 'ô': 'o', 'ó': 'o', 'ü': 'u',
  };

  /// Writes a name in small letters without accents, so "aland" finds "Åland".
  static String _simple(String text) => text
      .toLowerCase()
      .split('')
      .map((letter) => _plain[letter] ?? letter)
      .join();

  /// Builds the list of countries, which can be searched by name or by dialling
  /// code. Names that begin with the search text come first.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final query = _simple(_query.trim()).replaceFirst('+', '').trim();
    final byCode = int.tryParse(query) != null;
    final countries = [
      for (final country in IsoCode.values)
        (country, countryName(context, country), dialCode(country)),
    ]..sort((a, b) => a.$2.compareTo(b.$2));

    /// The part of a country that the search looks at.
    String searched((IsoCode, String, String) country) =>
        byCode ? country.$3 : _simple(country.$2);
    final found = countries
        .where((country) => searched(country).contains(query))
        .toList();
    final shown = query.isEmpty
        ? [
            ...found.where((country) => country.$1 == widget.selected),
            ...found.where((country) => country.$1 != widget.selected),
          ]
        : [
            ...found.where((country) => searched(country).startsWith(query)),
            ...found.where((country) => !searched(country).startsWith(query)),
          ];

    return Scaffold(
      body: AnnotatedRegion<SystemUiOverlayStyle>(
        value: AppTheme.overlayStyle(context),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const TripPlainHeader('Choose a country'),
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 14, 20, 8),
              child: TripSearchField(
                hint: 'Search',
                onChanged: (query) => setState(() => _query = query),
              ),
            ),
            Expanded(
              child: shown.isEmpty
                  ? const Center(
                      child: SingleChildScrollView(
                        child: TripEmptyState(
                          icon: TripIcons.search,
                          title: 'No countries found',
                        ),
                      ),
                    )
                  : ListView.separated(
                      padding: EdgeInsets.fromLTRB(
                        20,
                        4,
                        20,
                        24 + MediaQuery.paddingOf(context).bottom,
                      ),
                      itemCount: shown.length,
                      separatorBuilder: (_, _) => const Divider(indent: 42),
                      itemBuilder: (context, index) {
                        final (country, name, code) = shown[index];
                        final selected = country == widget.selected;
                        return Semantics(
                          button: true,
                          selected: selected,
                          child: InkWell(
                            onTap: () => Navigator.of(context).pop(country),
                            child: ConstrainedBox(
                              constraints: const BoxConstraints(minHeight: 57),
                              child: Row(
                                children: [
                                  const SizedBox(width: 4),
                                  SizedBox(
                                    width: 42,
                                    child: Text(
                                      country.name,
                                      style: text.labelMedium?.copyWith(
                                        color: colors.secondaryText,
                                      ),
                                    ),
                                  ),
                                  Expanded(
                                    child: Text(
                                      name,
                                      style: text.bodyLarge?.copyWith(
                                        fontWeight: selected
                                            ? FontWeight.w600
                                            : null,
                                      ),
                                    ),
                                  ),
                                  const SizedBox(width: 10),
                                  Text(
                                    '+$code',
                                    style: text.bodyLarge?.copyWith(
                                      color: colors.secondaryText,
                                    ),
                                  ),
                                  SizedBox(
                                    width: 38,
                                    child: selected
                                        ? Icon(
                                            TripIcons.check,
                                            size: 19,
                                            color: colors.link,
                                          )
                                        : null,
                                  ),
                                ],
                              ),
                            ),
                          ),
                        );
                      },
                    ),
            ),
          ],
        ),
      ),
    );
  }
}
