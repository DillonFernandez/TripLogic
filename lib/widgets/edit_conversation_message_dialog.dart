import 'package:flutter/material.dart';
import 'package:trip_logic/models/conversation_message.dart';

class TravellerMessageActions extends StatelessWidget {
  const TravellerMessageActions({super.key, required this.child, this.onEdit});

  final Widget child;
  final VoidCallback? onEdit;

  @override
  Widget build(BuildContext context) {
    if (onEdit == null) return child;
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onLongPress: () async {
        final edit = await showModalBottomSheet<bool>(
          context: context,
          builder: (context) => SafeArea(
            child: ListTile(
              title: const Text('Edit message'),
              onTap: () => Navigator.pop(context, true),
            ),
          ),
        );
        if (edit == true && context.mounted) onEdit!();
      },
      child: child,
    );
  }
}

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

  @override
  State<_EditConversationMessageDialog> createState() =>
      _EditConversationMessageDialogState();
}

class _EditConversationMessageDialogState
    extends State<_EditConversationMessageDialog> {
  final _form = GlobalKey<FormState>();
  late final _controller = TextEditingController(text: widget.original);

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  void _save() {
    if (!_form.currentState!.validate()) return;
    Navigator.of(context).pop(_controller.text.trim());
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Edit message'),
    scrollable: true,
    content: Form(
      key: _form,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text(
            'Saving replaces this message and removes all later messages.',
          ),
          const SizedBox(height: 12),
          TextFormField(
            controller: _controller,
            decoration: const InputDecoration(labelText: 'Message'),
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
