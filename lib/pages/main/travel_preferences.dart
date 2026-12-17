import 'package:flutter/material.dart';
import 'package:trip_logic/services/api_service.dart';

class TravelPreferencesPage extends StatefulWidget {
  const TravelPreferencesPage({
    super.key,
    required this.load,
    required this.change,
  });

  final Future<Map<String, dynamic>> Function() load;
  final Future<Map<String, dynamic>> Function(Map<String, dynamic>) change;

  @override
  State<TravelPreferencesPage> createState() => _TravelPreferencesPageState();
}

class _TravelPreferencesPageState extends State<TravelPreferencesPage> {
  Map<String, dynamic>? _profile;
  bool _busy = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() => _run(widget.load);

  Future<void> _save(Map<String, dynamic> change) async {
    if (_busy || _profile == null) return;
    final version = _profile!['revision'];
    await _run(() => widget.change({...change, 'revision': version}));
  }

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

  Future<void> _confirmReset() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) {
        final colors = Theme.of(context).colorScheme;
        return AlertDialog(
          title: const Text('Reset travel preferences?'),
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
          title: Text(existing == null ? 'Add preference' : 'Edit preference'),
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

  @override
  Widget build(BuildContext context) {
    final profile = _profile;
    final choices = (profile?['choices'] as List? ?? const [])
        .cast<Map<String, dynamic>>();
    final manual = (profile?['manual'] as Map<String, dynamic>?) ?? {};
    final learned = (profile?['learned'] as Map<String, dynamic>?) ?? {};
    final labels = {
      for (final choice in choices) choice['id']: choice['label'],
    };
    String actionLabel(dynamic value) => value == 'avoid' ? 'Avoid' : 'Prefer';
    return Scaffold(
      appBar: AppBar(title: const Text('Travel preferences')),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          if (_busy) const LinearProgressIndicator(),
          if (_error case final error?) ...[
            Text(
              error,
              style: TextStyle(color: Theme.of(context).colorScheme.error),
            ),
            TextButton(
              onPressed: _busy ? null : _load,
              child: const Text('Reload preferences'),
            ),
          ],
          if (profile != null) ...[
            Text(
              'Manual preferences',
              style: Theme.of(context).textTheme.titleLarge,
            ),
            if (manual.isEmpty) const Text('No manual preferences yet.'),
            for (final choice in manual.entries)
              ListTile(
                contentPadding: EdgeInsets.zero,
                title: Text('${labels[choice.key] ?? choice.key}'),
                subtitle: Text(actionLabel(choice.value)),
                trailing: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    IconButton(
                      tooltip: 'Edit ${labels[choice.key]}',
                      onPressed: _busy
                          ? null
                          : () => _edit(choices, manual, existing: choice.key),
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
            OutlinedButton.icon(
              onPressed: _busy || choices.length == manual.length
                  ? null
                  : () => _edit(choices, manual),
              icon: const Icon(Icons.add),
              label: const Text('Add preference'),
            ),
            const Divider(height: 32),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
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
            Text(
              'Learned preferences',
              style: Theme.of(context).textTheme.titleLarge,
            ),
            if (learned.isEmpty) const Text('No learned preferences yet.'),
            for (final choice in learned.entries)
              ListTile(
                contentPadding: EdgeInsets.zero,
                title: Text('${labels[choice.key] ?? choice.key}'),
                subtitle: Text(
                  '${actionLabel(choice.value)}${profile['learningEnabled'] != true ? ' · Paused' : ''}',
                ),
              ),
            const SizedBox(height: 24),
            TextButton(
              onPressed: _busy ? null : _confirmReset,
              child: const Text('Reset travel preferences'),
            ),
          ],
        ],
      ),
    );
  }
}
