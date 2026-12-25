// Lets the traveller review and change saved preferences.

import 'package:flutter/material.dart';
import 'package:trip_logic/services/api_service.dart';
import 'package:trip_logic/theme/app_theme.dart';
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
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) {
        final colors = Theme.of(context).colorScheme;
        return AlertDialog(
          title: TripDialogHeader(
            icon: Icons.restart_alt_rounded,
            title: 'Reset travel preferences?',
            accentColor: colors.error,
          ),
          content: const Text(
            'This clears your manual and learned preferences. Your chats and learning setting are kept.',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('Cancel'),
            ),
            FilledButton(
              style: FilledButton.styleFrom(
                backgroundColor: colors.error,
                foregroundColor: colors.onError,
              ),
              onPressed: () => Navigator.pop(context, true),
              child: const Text('Reset preferences'),
            ),
          ],
        );
      },
    );
    if (mounted && confirmed == true) {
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
    var facet = available.first['id'] as String;
    var value = manual[facet] == 'avoid' ? 'avoid' : 'like';
    final change = await showDialog<Map<String, dynamic>>(
      context: context,
      builder: (context) => StatefulBuilder(
        builder: (context, setDialogState) => AlertDialog(
          title: TripDialogHeader(
            icon: existing == null ? Icons.add_rounded : Icons.tune_rounded,
            title: existing == null ? 'Add preference' : 'Edit preference',
          ),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              DropdownButtonFormField<String>(
                initialValue: facet,
                isExpanded: true,
                decoration: const InputDecoration(labelText: 'Place type'),
                items: [
                  for (final choice in available)
                    DropdownMenuItem(
                      value: choice['id'] as String,
                      child: Text(choice['label'] as String),
                    ),
                ],
                onChanged: existing == null
                    ? (next) => setDialogState(() => facet = next!)
                    : null,
              ),
              const SizedBox(height: 14),
              DropdownButtonFormField<String>(
                initialValue: value,
                decoration: const InputDecoration(labelText: 'Preference'),
                items: const [
                  DropdownMenuItem(value: 'like', child: Text('Prefer')),
                  DropdownMenuItem(value: 'avoid', child: Text('Avoid')),
                ],
                onChanged: (next) => setDialogState(() => value = next!),
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('Cancel'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(context, {
                'action': 'setManual',
                'facet': facet,
                'value': value,
              }),
              child: const Text('Save preference'),
            ),
          ],
        ),
      ),
    );
    if (mounted && change != null) await _save(change);
  }

  /// Builds the page with the manual choices, the learned ones and
  /// the learning switch.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final profile = _profile;
    final choices = (profile?['choices'] as List? ?? const [])
        .cast<Map<String, dynamic>>();
    final manual = (profile?['manual'] as Map<String, dynamic>?) ?? {};
    final learned = (profile?['learned'] as Map<String, dynamic>?) ?? {};
    final labels = {
      for (final choice in choices) choice['id']: choice['label'],
    };
    /// The word for a choice in the list.
    String actionLabel(dynamic value) => value == 'avoid' ? 'Avoid' : 'Prefer';
    /// Builds a heart for something to prefer and a stop sign for
    /// something to avoid.
    Widget preferenceIcon(dynamic value) => TripIconTile(
      icon: value == 'avoid'
          ? Icons.do_not_disturb_on_outlined
          : Icons.favorite_border_rounded,
      size: 40,
      color: value == 'avoid' ? colors.error : AppTheme.onAccentSoft(colors),
      background: value == 'avoid'
          ? colors.error.withValues(alpha: .12)
          : AppTheme.accentSoft(colors),
    );
    /// Builds the text for a list that has no entries yet.
    Widget emptyLine(String text) => Padding(
      padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 10),
      child: Text(text, style: theme.textTheme.bodySmall),
    );

    return Scaffold(
      appBar: AppBar(
        title: const Text('Travel preferences'),
        leadingWidth: 72,
        leading: Navigator.of(context).canPop()
            ? Padding(
                padding: const EdgeInsets.only(left: 16),
                child: Center(
                  child: TripCircleButton(
                    icon: Icons.arrow_back_ios_new_rounded,
                    iconSize: 17,
                    size: 44,
                    tooltip: 'Back',
                    onPressed: () => Navigator.of(context).maybePop(),
                  ),
                ),
              )
            : null,
      ),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(20, 8, 20, 32),
        children: [
          if (_busy)
            const Padding(
              padding: EdgeInsets.only(bottom: 16),
              child: ClipRRect(
                borderRadius: AppRadii.pillAll,
                child: LinearProgressIndicator(minHeight: 5),
              ),
            ),
          if (_error case final error?) ...[
            TripCard(
              color: Color.alphaBlend(
                colors.error.withValues(alpha: .08),
                AppTheme.card(colors),
              ),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(Icons.error_outline_rounded, color: colors.error),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          error,
                          style: theme.textTheme.bodyMedium?.copyWith(
                            color: colors.error,
                          ),
                        ),
                        const SizedBox(height: 4),
                        TextButton(
                          onPressed: _busy ? null : _load,
                          child: const Text('Reload preferences'),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 20),
          ],
          if (profile != null) ...[
            const TripSectionTitle(title: 'Manual preferences'),
            const SizedBox(height: 12),
            TripCard(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (manual.isEmpty) emptyLine('No manual preferences yet.'),
                  for (final choice in manual.entries)
                    ListTile(
                      contentPadding: const EdgeInsets.symmetric(
                        horizontal: 4,
                      ),
                      leading: preferenceIcon(choice.value),
                      title: Text('${labels[choice.key] ?? choice.key}'),
                      subtitle: Text(actionLabel(choice.value)),
                      trailing: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          IconButton(
                            tooltip: 'Edit ${labels[choice.key]}',
                            onPressed: _busy
                                ? null
                                : () => _edit(
                                    choices,
                                    manual,
                                    existing: choice.key,
                                  ),
                            icon: const Icon(Icons.edit_outlined),
                          ),
                          IconButton(
                            tooltip: 'Remove ${labels[choice.key]}',
                            onPressed: _busy
                                ? null
                                : () => _save({
                                    'action': 'removeManual',
                                    'facet': choice.key,
                                  }),
                            icon: const Icon(Icons.delete_outline),
                          ),
                        ],
                      ),
                    ),
                ],
              ),
            ),
            const SizedBox(height: 12),
            OutlinedButton.icon(
              onPressed: _busy || choices.length == manual.length
                  ? null
                  : () => _edit(choices, manual),
              icon: const Icon(Icons.add),
              label: const Text('Add preference'),
            ),
            const SizedBox(height: 28),
            TripCard(
              padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 4),
              child: SwitchListTile(
                contentPadding: const EdgeInsets.symmetric(horizontal: 12),
                secondary: const TripIconTile(
                  icon: Icons.auto_awesome_rounded,
                  size: 40,
                ),
                title: const Text('Learn from my choices'),
                subtitle: const Text(
                  'Use repeated selections, acceptances and rejections.',
                ),
                value: profile['learningEnabled'] == true,
                onChanged: _busy
                    ? null
                    : (enabled) =>
                          _save({'action': 'setLearning', 'enabled': enabled}),
              ),
            ),
            const SizedBox(height: 28),
            const TripSectionTitle(title: 'Learned preferences'),
            const SizedBox(height: 12),
            TripCard(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (learned.isEmpty) emptyLine('No learned preferences yet.'),
                  for (final choice in learned.entries)
                    ListTile(
                      contentPadding: const EdgeInsets.symmetric(
                        horizontal: 4,
                      ),
                      leading: preferenceIcon(choice.value),
                      title: Text('${labels[choice.key] ?? choice.key}'),
                      subtitle: Text(
                        '${actionLabel(choice.value)}${profile['learningEnabled'] != true ? ' · Paused' : ''}',
                      ),
                    ),
                ],
              ),
            ),
            const SizedBox(height: 24),
            Center(
              child: TextButton.icon(
                style: TextButton.styleFrom(foregroundColor: colors.error),
                onPressed: _busy ? null : _confirmReset,
                icon: const Icon(Icons.restart_alt_rounded),
                label: const Text('Reset travel preferences'),
              ),
            ),
          ],
        ],
      ),
    );
  }
}
