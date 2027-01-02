// Lets the traveller review and change saved preferences.

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:trip_logic/services/api_service.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/theme/trip_photos.dart';
import 'package:trip_logic/widgets/place_photo.dart';
import 'package:trip_logic/widgets/trip_dialog.dart';
import 'package:trip_logic/widgets/trip_fields.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class TravelPreferencesPage extends StatefulWidget {
  const TravelPreferencesPage({
    super.key,
    required this.load,
    required this.change,
  });

  final Future<Map<String, dynamic>> Function() load;
  final Future<Map<String, dynamic>> Function(Map<String, dynamic>) change;

  /// Creates the state that holds the loaded preferences.
  @override
  State<TravelPreferencesPage> createState() => _TravelPreferencesPageState();
}

class _TravelPreferencesPageState extends State<TravelPreferencesPage> {
  Map<String, dynamic>? _profile;
  bool _busy = true;
  String? _error;

  /// Loads the preferences as soon as the page opens.
  @override
  void initState() {
    super.initState();
    _load();
  }

  /// Loads the preferences again from the server.
  Future<void> _load() => _run(widget.load);

  /// Saves one change together with the version it is based on, so the server
  /// can refuse it if another device changed the preferences first.
  Future<void> _save(Map<String, dynamic> change) async {
    if (_busy || _profile == null) return;
    final version = _profile!['revision'];
    await _run(() => widget.change({...change, 'revision': version}));
  }

  /// Runs one request at a time while showing progress, and keeps the current
  /// preferences on screen if it fails.
  Future<void> _run(Future<Map<String, dynamic>> Function() action) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final result = await action();
      if (mounted) setState(() => _profile = result);
    } on ApiException catch (error) {
      if (mounted) setState(() => _error = error.message);
    } catch (_) {
      if (mounted) {
        setState(
          () => _error = 'Travel preferences are unavailable. Try again.',
        );
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// Asks for confirmation, then clears the manual and learned preferences.
  Future<void> _confirmReset() async {
    final confirmed = await confirmTripAction(
      context,
      photo: TripPhoto.harbour,
      icon: TripIcons.reset,
      title: 'Reset travel preferences?',
      message:
          'This clears your manual and learned preferences. Your chats and the switches are kept.',
      actionLabel: 'Reset preferences',
    );
    if (mounted && confirmed) {
      await _save({'action': 'reset', 'confirmed': true});
    }
  }

  /// Lets the traveller add a preference or change one. When adding, it only
  /// offers types that have no manual choice yet.
  Future<void> _edit(
    List<Map<String, dynamic>> choices,
    Map<String, dynamic> manual, {
    String? existing,
  }) async {
    final available = choices
        .where(
          (choice) => existing == null
              ? !manual.containsKey(choice['id'])
              : choice['id'] == existing,
        )
        .toList();
    if (available.isEmpty) return;
    final change = await showDialog<Map<String, dynamic>>(
      context: context,
      builder: (_) => _PreferenceDialog(
        choices: available,
        value: manual[existing] == 'avoid' ? 'avoid' : 'like',
        editing: existing != null,
      ),
    );
    if (mounted && change != null) await _save(change);
  }

  /// Builds the page with the manual choices, the learned ones and
  /// the switches.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final top = MediaQuery.paddingOf(context).top;
    final dark = Theme.of(context).brightness == Brightness.dark;
    final profile = _profile;

    return Scaffold(
      body: AnnotatedRegion<SystemUiOverlayStyle>(
        value: AppTheme.overlayStyle(context),
        child: Stack(
          children: [
            LayoutBuilder(
              builder: (context, constraints) => TripStatusVeil(
                child: SingleChildScrollView(
                  child: ConstrainedBox(
                    constraints: BoxConstraints(
                      minHeight: constraints.maxHeight,
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Stack(
                          children: [
                            SizedBox(
                              height: top + 320,
                              width: double.infinity,
                              child: Stack(
                                fit: StackFit.expand,
                                children: [
                                  const TripHeadlinePhoto(
                                    TripPhoto.sigiriyaGarden,
                                    alignment: Alignment(0, -.6),
                                  ),
                                  TripPhotoFade(from: dark ? .5 : .58),
                                ],
                              ),
                            ),
                            Center(
                              child: ConstrainedBox(
                                constraints: const BoxConstraints(
                                  maxWidth: 560,
                                ),
                                child: Padding(
                                  padding: EdgeInsets.fromLTRB(
                                    20,
                                    top + 10,
                                    20,
                                    28 + MediaQuery.paddingOf(context).bottom,
                                  ),
                                  child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.stretch,
                                    children: [
                                      const SizedBox(height: 64),
                                      Semantics(
                                        header: true,
                                        child: Text(
                                          'Travel\npreferences',
                                          style: text.displaySmall,
                                        ),
                                      ),
                                      const SizedBox(height: 118),
                                      if (profile != null)
                                        _buildContent(profile)
                                      else if (_busy)
                                        const _PreferencesSkeleton()
                                      else
                                        _buildUnavailable(),
                                    ],
                                  ),
                                ),
                              ),
                            ),
                          ],
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
            if (Navigator.of(context).canPop())
              Positioned(
                left: 14,
                top: top + 10,
                child: TripCircleButton(
                  icon: TripIcons.back,
                  tooltip: 'Back',
                  style: TripCircleStyle.glass,
                  onPressed: () => Navigator.of(context).maybePop(),
                ),
              ),
          ],
        ),
      ),
    );
  }

  /// Builds the button that loads the preferences again.
  Widget _reloadButton() => FilledButton.icon(
    style: FilledButton.styleFrom(
      minimumSize: const Size.fromHeight(54),
      iconSize: 17,
    ),
    onPressed: _busy ? null : _load,
    icon: const Icon(TripIcons.reset),
    label: const Text('Reload preferences'),
  );

  /// Builds the message for when nothing could be loaded.
  Widget _buildUnavailable() => Padding(
    padding: const EdgeInsets.fromLTRB(28, 110, 28, 0),
    child: Semantics(
      liveRegion: true,
      child: Column(
        children: [
          TripEmptyState(
            icon: TripIcons.offline,
            title: _error ?? 'Travel preferences are unavailable. Try again.',
          ),
          const SizedBox(height: 22),
          _reloadButton(),
        ],
      ),
    ),
  );

  /// Builds both lists and the switches. While a change is saved, the
  /// lists show placeholders.
  Widget _buildContent(Map<String, dynamic> profile) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final choices = (profile['choices'] as List? ?? const [])
        .cast<Map<String, dynamic>>();
    final manual = (profile['manual'] as Map<String, dynamic>?) ?? {};
    final learned = (profile['learned'] as Map<String, dynamic>?) ?? {};
    final labels = {
      for (final choice in choices) choice['id']: choice['label'],
    };
    final learning = profile['learningEnabled'] == true;
    final alwaysUse = profile['alwaysUse'] == true;
    final sharing = profile['sharing'];

    /// Builds the text for a list that has no entries yet.
    Widget emptyLine(String words) => TripCard(
      radius: AppRadii.fieldAll,
      padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 20),
      child: Text(
        words,
        textAlign: TextAlign.center,
        style: text.bodyMedium?.copyWith(color: colors.secondaryText),
      ),
    );

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (_error case final error?) ...[
          TripCard(
            color: colors.errorTint,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                TripStatusLine(error),
                const SizedBox(height: 14),
                _reloadButton(),
              ],
            ),
          ),
          const SizedBox(height: 26),
        ],
        const TripSectionTitle('Manual preferences'),
        const SizedBox(height: 14),
        if (_busy)
          const _RowBones()
        else if (manual.isEmpty)
          emptyLine('No manual preferences yet.')
        else
          for (final (index, choice) in manual.entries.indexed) ...[
            if (index > 0) const Divider(indent: 70),
            _ManualRow(
              label: '${labels[choice.key] ?? choice.key}',
              avoid: choice.value == 'avoid',
              onEdit: () => _edit(choices, manual, existing: choice.key),
              onRemove: () =>
                  _save({'action': 'removeManual', 'facet': choice.key}),
            ),
          ],
        const SizedBox(height: 12),
        FilledButton.icon(
          style: tripQuietButton(context, height: 48),
          onPressed: _busy || choices.length == manual.length
              ? null
              : () => _edit(choices, manual),
          icon: const Icon(TripIcons.add, size: 18),
          label: const Text('Add preference'),
        ),
        const SizedBox(height: 32),
        TripCard(
          padding: EdgeInsets.zero,
          child: SwitchListTile(
            contentPadding: const EdgeInsets.fromLTRB(20, 12, 18, 12),
            title: const Text('Always use my preferences'),
            subtitle: Text(
              'Use them without asking. When off, Trip Logic asks first.',
              style: text.bodySmall,
            ),
            value: alwaysUse,
            onChanged: _busy
                ? null
                : (enabled) =>
                      _save({'action': 'setAlwaysUse', 'enabled': enabled}),
          ),
        ),
        const SizedBox(height: 14),
        TripCard(
          padding: EdgeInsets.zero,
          child: SwitchListTile(
            contentPadding: const EdgeInsets.fromLTRB(20, 12, 18, 12),
            title: const Text('Learn from my choices'),
            subtitle: Text(
              'Use repeated selections, acceptances and rejections.',
              style: text.bodySmall,
            ),
            value: learning,
            onChanged: _busy
                ? null
                : (enabled) =>
                      _save({'action': 'setLearning', 'enabled': enabled}),
          ),
        ),
        if (sharing is bool) ...[
          const SizedBox(height: 14),
          TripCard(
            padding: EdgeInsets.zero,
            child: SwitchListTile(
              contentPadding: const EdgeInsets.fromLTRB(20, 12, 18, 12),
              title: const Text('Share my choices'),
              subtitle: Text(
                'Help train better suggestions with the kinds of attraction you choose or turn down. No name, places or location. Turning this off deletes them.',
                style: text.bodySmall,
              ),
              value: sharing,
              onChanged: _busy
                  ? null
                  : (enabled) =>
                        _save({'action': 'setSharing', 'enabled': enabled}),
            ),
          ),
        ],
        const SizedBox(height: 32),
        const TripSectionTitle('Learned preferences'),
        const SizedBox(height: 14),
        if (_busy)
          const _TileBones()
        else if (learned.isEmpty)
          emptyLine('No learned preferences yet.')
        else
          LayoutBuilder(
            builder: (context, constraints) => Wrap(
              spacing: 14,
              runSpacing: 18,
              children: [
                for (final choice in learned.entries)
                  SizedBox(
                    width: (constraints.maxWidth - 14) / 2,
                    child: _LearnedTile(
                      label: '${labels[choice.key] ?? choice.key}',
                      avoid: choice.value == 'avoid',
                      paused: !learning,
                    ),
                  ),
              ],
            ),
          ),
        const SizedBox(height: 22),
        Center(
          child: TextButton.icon(
            style: TextButton.styleFrom(
              foregroundColor: colors.text,
              iconColor: AppColors.error,
            ),
            onPressed: _busy ? null : _confirmReset,
            icon: const Icon(TripIcons.reset, size: 19),
            label: const Text('Reset travel preferences'),
          ),
        ),
      ],
    );
  }
}

class SignedOutPreferences extends StatelessWidget {
  const SignedOutPreferences({super.key});

  /// Builds the page for someone who is no longer signed in.
  @override
  Widget build(BuildContext context) => Scaffold(
    body: AnnotatedRegion<SystemUiOverlayStyle>(
      value: AppTheme.overlayStyle(context),
      child: Column(
        children: [
          const Expanded(
            flex: 63,
            child: Stack(
              fit: StackFit.expand,
              children: [
                Positioned.fill(
                  bottom: 1,
                  child: TripPhotoView(
                    TripPhoto.sigiriyaGarden,
                    alignment: Alignment(0, -.25),
                  ),
                ),
                TripPhotoFade(from: .62),
              ],
            ),
          ),
          Expanded(
            flex: 37,
            child: SingleChildScrollView(
              padding: const EdgeInsets.symmetric(horizontal: 40),
              child: Column(
                children: [
                  const Icon(TripIcons.lock, size: 34),
                  const SizedBox(height: 18),
                  Text(
                    'Sign in to view travel preferences.',
                    textAlign: TextAlign.center,
                    style: Theme.of(context).textTheme.headlineSmall,
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    ),
  );
}

const _preferencePhotos = {
  'Museums': TripPhoto.preferenceMuseums,
  'Parks and gardens': TripPhoto.preferenceParks,
  'Temples': TripPhoto.preferenceTemples,
  'Art galleries': TripPhoto.preferenceGalleries,
  'Beaches': TripPhoto.preferenceBeaches,
  'Seafood': TripPhoto.preferenceSeafood,
  'Sri Lankan cuisine': TripPhoto.preferenceSriLankan,
  'Indian cuisine': TripPhoto.preferenceIndian,
  'Italian cuisine': TripPhoto.preferenceItalian,
  'Cafés': TripPhoto.preferenceCafes,
  'Resorts': TripPhoto.preferenceResorts,
  'Guest houses': TripPhoto.preferenceGuestHouses,
  'Hostels': TripPhoto.preferenceHostels,
};

/// Frames the photos whose subject is off centre, for the square and wide tiles.
const _preferenceFraming = {
  TripPhoto.preferenceMuseums: Alignment(.2, 0),
  TripPhoto.preferenceTemples: Alignment(.5, 0),
  TripPhoto.preferenceIndian: Alignment(.65, 0),
  TripPhoto.preferenceItalian: Alignment(.55, 0),
  TripPhoto.preferenceGuestHouses: Alignment(.6, 0),
  TripPhoto.preferenceHostels: Alignment(-.2, 0),
};

class _FacetPhoto extends StatelessWidget {
  const _FacetPhoto(this.label, {this.grey = false});

  final String label;
  final bool grey;

  static const _greyscale = ColorFilter.matrix([
    .2126,
    .7152,
    .0722,
    0,
    0,
    .2126,
    .7152,
    .0722,
    0,
    0,
    .2126,
    .7152,
    .0722,
    0,
    0,
    0,
    0,
    0,
    1,
    0,
  ]);

  /// Builds the photo for a type of place, or a neutral icon when there is
  /// none. Places to avoid and paused ones have no colour.
  @override
  Widget build(BuildContext context) {
    final photo = _preferencePhotos[label];
    if (photo == null) {
      final colors = TripColors.of(context);
      return ColoredBox(
        color: colors.surface2,
        child: Icon(TripIcons.food, color: colors.secondaryText),
      );
    }
    final view = TripPhotoView(
      photo,
      alignment: _preferenceFraming[photo] ?? Alignment.center,
    );
    return grey ? ColorFiltered(colorFilter: _greyscale, child: view) : view;
  }
}

class _ChoiceLine extends StatelessWidget {
  const _ChoiceLine({required this.avoid, this.paused = false});

  final bool avoid;
  final bool paused;

  /// Builds the word "Prefer" behind a heart or "Avoid" behind a stop sign.
  @override
  Widget build(BuildContext context) => Row(
    children: [
      Icon(
        avoid ? TripIcons.avoid : TripIcons.heartFill,
        size: 15,
        color: avoid ? AppColors.error : AppColors.success,
      ),
      const SizedBox(width: 7),
      Flexible(
        child: Text(
          '${avoid ? 'Avoid' : 'Prefer'}${paused ? ' · Paused' : ''}',
          style: Theme.of(context).textTheme.bodySmall,
        ),
      ),
    ],
  );
}

class _ManualRow extends StatelessWidget {
  const _ManualRow({
    required this.label,
    required this.avoid,
    required this.onEdit,
    required this.onRemove,
  });

  final String label;
  final bool avoid;
  final VoidCallback onEdit;
  final VoidCallback onRemove;

  /// Builds one choice with its photo and the buttons to change or remove it.
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 12),
    child: Row(
      children: [
        TripThumbnail(size: 56, child: _FacetPhoto(label, grey: avoid)),
        const SizedBox(width: 14),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(label, style: Theme.of(context).textTheme.titleSmall),
              const SizedBox(height: 3),
              _ChoiceLine(avoid: avoid),
            ],
          ),
        ),
        IconButton(
          tooltip: 'Edit $label',
          onPressed: onEdit,
          icon: const Icon(TripIcons.edit, size: 20),
        ),
        IconButton(
          tooltip: 'Remove $label',
          onPressed: onRemove,
          icon: const Icon(TripIcons.delete, size: 20),
        ),
      ],
    ),
  );
}

class _LearnedTile extends StatelessWidget {
  const _LearnedTile({
    required this.label,
    required this.avoid,
    required this.paused,
  });

  final String label;
  final bool avoid;
  final bool paused;

  /// Builds one learned choice below its photo.
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      ClipRRect(
        borderRadius: AppRadii.cardAll,
        child: AspectRatio(
          aspectRatio: 180 / 128,
          child: _FacetPhoto(label, grey: avoid || paused),
        ),
      ),
      Padding(
        padding: const EdgeInsets.fromLTRB(4, 11, 4, 0),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(label, style: Theme.of(context).textTheme.titleSmall),
            const SizedBox(height: 3),
            _ChoiceLine(avoid: avoid, paused: paused),
          ],
        ),
      ),
    ],
  );
}

class _PreferenceDialog extends StatefulWidget {
  const _PreferenceDialog({
    required this.choices,
    required this.value,
    required this.editing,
  });

  final List<Map<String, dynamic>> choices;
  final String value;
  final bool editing;

  /// Creates the state that holds the chosen type and preference.
  @override
  State<_PreferenceDialog> createState() => _PreferenceDialogState();
}

class _PreferenceDialogState extends State<_PreferenceDialog> {
  late String _facet = widget.choices.first['id'] as String;
  late String _value = widget.value;
  int? _open;

  /// Builds the popup with its two choices. The open list is 0 for the type and
  /// 1 for the preference.
  @override
  Widget build(BuildContext context) => TripDialog(
    photo: widget.editing ? TripPhoto.canal : TripPhoto.rockyBay,
    icon: widget.editing ? TripIcons.tune : TripIcons.add,
    title: widget.editing ? 'Edit preference' : 'Add preference',
    actionLabel: 'Save preference',
    onAction: () => Navigator.pop(context, {
      'action': 'setManual',
      'facet': _facet,
      'value': _value,
    }),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _ChoiceField(
          label: 'Place type',
          value: _facet,
          options: [
            for (final choice in widget.choices)
              (choice['id'] as String, choice['label'] as String),
          ],
          withPhotos: true,
          open: _open == 0,
          onToggle: widget.editing
              ? null
              : () => setState(() => _open = _open == 0 ? null : 0),
          onChanged: (value) => setState(() {
            _facet = value;
            _open = null;
          }),
        ),
        const SizedBox(height: 10),
        _ChoiceField(
          label: 'Preference',
          value: _value,
          options: const [('like', 'Prefer'), ('avoid', 'Avoid')],
          open: _open == 1,
          onToggle: () => setState(() => _open = _open == 1 ? null : 1),
          onChanged: (value) => setState(() {
            _value = value;
            _open = null;
          }),
        ),
      ],
    ),
  );
}

class _ChoiceField extends StatelessWidget {
  const _ChoiceField({
    required this.label,
    required this.value,
    required this.options,
    required this.open,
    required this.onToggle,
    required this.onChanged,
    this.withPhotos = false,
  });

  final String label;
  final String value;
  final List<(String, String)> options;
  final bool open;
  final VoidCallback? onToggle;
  final ValueChanged<String> onChanged;
  final bool withPhotos;

  /// Builds the field and, when open, its options below it.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final current = options.firstWhere((option) => option.$1 == value).$2;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        MergeSemantics(
          child: Semantics(
            button: onToggle != null,
            expanded: open,
            child: Container(
              foregroundDecoration: tripFieldOutline(
                context,
                focused: open,
                failed: false,
              ),
              child: TripCard(
                color: colors.popupField,
                radius: AppRadii.fieldAll,
                padding: const EdgeInsets.fromLTRB(18, 10, 18, 11),
                onTap: onToggle,
                child: Row(
                  children: [
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(label, style: text.labelSmall),
                          const SizedBox(height: 2),
                          Text(current, style: text.bodyLarge),
                        ],
                      ),
                    ),
                    Icon(
                      TripIcons.chevronUpDown,
                      size: 18,
                      color: onToggle == null
                          ? colors.surface3
                          : colors.secondaryText,
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
        if (open) ...[
          const SizedBox(height: 10),
          TripCard(
            color: colors.popupField,
            radius: AppRadii.fieldAll,
            padding: EdgeInsets.zero,
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxHeight: 292),
              child: ListView.separated(
                shrinkWrap: true,
                primary: false,
                padding: const EdgeInsets.symmetric(vertical: 4),
                itemCount: options.length,
                separatorBuilder: (_, _) =>
                    Divider(indent: withPhotos ? 68 : 18, endIndent: 14),
                itemBuilder: (context, index) {
                  final (id, name) = options[index];
                  final selected = id == value;
                  return Semantics(
                    button: true,
                    selected: selected,
                    child: InkWell(
                      onTap: () => onChanged(id),
                      child: ConstrainedBox(
                        constraints: const BoxConstraints(minHeight: 55),
                        child: Padding(
                          padding: const EdgeInsets.symmetric(horizontal: 14),
                          child: Row(
                            children: [
                              if (withPhotos) ...[
                                TripThumbnail(
                                  size: 40,
                                  child: _FacetPhoto(name),
                                ),
                                const SizedBox(width: 14),
                              ] else
                                const SizedBox(width: 4),
                              Expanded(
                                child: Text(
                                  name,
                                  style: selected
                                      ? text.titleSmall
                                      : text.bodyLarge,
                                ),
                              ),
                              if (selected)
                                Icon(
                                  TripIcons.check,
                                  size: 18,
                                  color: colors.link,
                                ),
                            ],
                          ),
                        ),
                      ),
                    ),
                  );
                },
              ),
            ),
          ),
        ],
      ],
    );
  }
}

class _RowBones extends StatelessWidget {
  const _RowBones();

  /// Builds three placeholder rows for the list of manual preferences.
  @override
  Widget build(BuildContext context) => Column(
    children: [
      for (final (index, width) in const [64.0, 142.0, 96.0].indexed) ...[
        if (index > 0) const Divider(indent: 70),
        Padding(
          padding: const EdgeInsets.symmetric(vertical: 12),
          child: Row(
            children: [
              const TripBone(width: 56, height: 56, radius: AppRadii.thumbAll),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    TripBone(width: width, height: 15),
                    const SizedBox(height: 10),
                    const TripBone(width: 58, height: 12),
                  ],
                ),
              ),
              for (var button = 0; button < 2; button++)
                const Padding(
                  padding: EdgeInsets.only(left: 14),
                  child: TripBone(
                    width: 20,
                    height: 20,
                    radius: BorderRadius.all(Radius.circular(7)),
                  ),
                ),
            ],
          ),
        ),
      ],
    ],
  );
}

class _TileBones extends StatelessWidget {
  const _TileBones();

  /// Builds two placeholder tiles for the learned preferences.
  @override
  Widget build(BuildContext context) => Row(
    children: [
      for (var tile = 0; tile < 2; tile++) ...[
        if (tile > 0) const SizedBox(width: 14),
        const Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              TripBone(
                width: double.infinity,
                height: 128,
                radius: AppRadii.cardAll,
              ),
              SizedBox(height: 14),
              TripBone(width: 70, height: 14),
              SizedBox(height: 10),
              TripBone(width: 52, height: 12),
            ],
          ),
        ),
      ],
    ],
  );
}

class _PreferencesSkeleton extends StatelessWidget {
  const _PreferencesSkeleton();

  /// Shows placeholders for the whole page while the preferences load.
  @override
  Widget build(BuildContext context) => Semantics(
    liveRegion: true,
    label: 'Loading travel preferences',
    child: ExcludeSemantics(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const TripBone(width: 186, height: 20),
          const SizedBox(height: 12),
          const _RowBones(),
          const SizedBox(height: 12),
          const TripBone(width: double.infinity, height: 48),
          const SizedBox(height: 32),
          for (final gap in const [14.0, 14.0, 36.0]) ...[
            TripCard(
              padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 28),
              child: const Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        TripBone(width: 158, height: 14),
                        SizedBox(height: 11),
                        TripBone(width: 206, height: 12),
                      ],
                    ),
                  ),
                  TripBone(width: 54, height: 32),
                ],
              ),
            ),
            SizedBox(height: gap),
          ],
          const TripBone(width: 196, height: 20),
          const SizedBox(height: 14),
          const _TileBones(),
        ],
      ),
    ),
  );
}
