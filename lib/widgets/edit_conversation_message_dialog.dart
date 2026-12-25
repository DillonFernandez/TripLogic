// Lets the traveller edit a message they sent.

import 'package:flutter/material.dart';
import 'package:trip_logic/models/conversation_message.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class TravellerMessageActions extends StatelessWidget {
  const TravellerMessageActions({super.key, required this.child, this.onEdit});

  final Widget child;
  final VoidCallback? onEdit;

  /// Opens the edit option after a long press on the message. Bubble and
  /// action form one element for screen readers, because TalkBack presses the
  /// centre of it.
  @override
  Widget build(BuildContext context) {
    if (onEdit == null) return child;
    return MergeSemantics(
      child: Semantics(
        onLongPressHint: 'edit message',
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onLongPress: () async {
            final edit = await showModalBottomSheet<bool>(
              context: context,
              builder: (context) => SafeArea(
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
                  child: ListTile(
                    leading: const TripIconTile(icon: Icons.edit_outlined),
                    title: const Text('Edit message'),
                    trailing: const Icon(Icons.chevron_right_rounded),
                    onTap: () => Navigator.pop(context, true),
                  ),
                ),
              ),
            );
            if (edit == true && context.mounted) onEdit!();
          },
          child: child,
        ),
      ),
    );
  }
}

/// Asks for the new text and returns null when the traveller cancels.
Future<String?> showEditConversationMessageDialog(
  BuildContext context,
  ConversationMessage message,
) => showDialog<String>(
  context: context,
  builder: (context) => _EditConversationMessageDialog(message.text),
);

class _EditConversationMessageDialog extends StatefulWidget {
  const _EditConversationMessageDialog(this.original);

  final String original;

  /// Creates the state that holds the changed text.
  @override
  State<_EditConversationMessageDialog> createState() =>
      _EditConversationMessageDialogState();
}

class _EditConversationMessageDialogState
    extends State<_EditConversationMessageDialog> {
  final _form = GlobalKey<FormState>();
  late final _controller = TextEditingController(text: widget.original);

  /// Releases the text field.
  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  /// Returns the new text once it is valid.
  void _save() {
    if (!_form.currentState!.validate()) return;
    Navigator.of(context).pop(_controller.text.trim());
  }

  /// Builds the dialog and warns that all later messages will be removed.
  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const TripDialogHeader(
      icon: Icons.edit_note_rounded,
      title: 'Edit message',
    ),
    titlePadding: const EdgeInsets.fromLTRB(24, 24, 24, 0),
    contentPadding: const EdgeInsets.fromLTRB(24, 16, 24, 8),
    actionsPadding: const EdgeInsets.fromLTRB(18, 8, 18, 18),
    scrollable: true,
    content: Form(
      key: _form,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Padding(
                padding: EdgeInsets.only(top: 2),
                child: Icon(Icons.info_outline_rounded, size: 17),
              ),
              SizedBox(width: 8),
              Expanded(
                child: Text(
                  'Saving replaces this message and removes all later messages.',
                ),
              ),
            ],
          ),
          const SizedBox(height: 16),
          TextFormField(
            controller: _controller,
            decoration: const InputDecoration(
              labelText: 'Message',
              alignLabelWithHint: true,
            ),
            minLines: 2,
            maxLines: 5,
            validator: (value) {
              final replacement = value?.trim() ?? '';
              if (replacement.isEmpty) return 'Enter a message.';
              if (replacement.runes.length > 4000) {
                return 'Use 4,000 characters or fewer.';
              }
              if (replacement == widget.original.trim()) {
                return 'Change the message before saving.';
              }
              return null;
            },
          ),
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.of(context).pop(),
        child: const Text('Cancel'),
      ),
      FilledButton(onPressed: _save, child: const Text('Save')),
    ],
  );
}
