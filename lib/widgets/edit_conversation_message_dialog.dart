// Lets the traveller edit a message they sent.

import 'package:flutter/material.dart';
import 'package:trip_logic/models/conversation_message.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/theme/trip_photos.dart';
import 'package:trip_logic/widgets/trip_dialog.dart';
import 'package:trip_logic/widgets/trip_fields.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class TravellerMessageActions extends StatelessWidget {
  const TravellerMessageActions({
    super.key,
    required this.child,
    required this.text,
    this.onEdit,
  });

  final Widget child;
  final String text;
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
              isScrollControlled: true,
              clipBehavior: Clip.antiAlias,
              builder: (context) => _MessageSheet(text),
            );
            if (edit == true && context.mounted) onEdit!();
          },
          child: child,
        ),
      ),
    );
  }
}

class _MessageSheet extends StatelessWidget {
  const _MessageSheet(this.text);

  final String text;

  /// Builds the sheet with the pressed message and the edit option.
  @override
  Widget build(BuildContext context) => SafeArea(
    top: false,
    child: SingleChildScrollView(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const TripBanner(photo: TripPhoto.bodhisattva, icon: TripIcons.chat),
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 8, 20, 20),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(
                  '“$text”',
                  maxLines: 3,
                  overflow: TextOverflow.ellipsis,
                  style: Theme.of(context).textTheme.bodySmall,
                ),
                const SizedBox(height: 12),
                TripPopupRow(
                  icon: TripIcons.edit,
                  label: 'Edit message',
                  onTap: () => Navigator.pop(context, true),
                ),
              ],
            ),
          ),
        ],
      ),
    ),
  );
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
  Widget build(BuildContext context) => TripDialog(
    photo: TripPhoto.missionHouse,
    icon: TripIcons.edit,
    title: 'Edit message',
    actionLabel: 'Save',
    onAction: _save,
    child: Form(
      key: _form,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          TripFieldGroup(
            onPopup: true,
            children: [
              TripField(
                label: 'Message',
                controller: _controller,
                keyboardType: TextInputType.multiline,
                textCapitalization: TextCapitalization.sentences,
                minLines: 1,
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
          const SizedBox(height: 14),
          const TripStatusLine(
            'Saving replaces this message and removes all later messages.',
            status: AppStatus.warning,
          ),
        ],
      ),
    ),
  );
}
