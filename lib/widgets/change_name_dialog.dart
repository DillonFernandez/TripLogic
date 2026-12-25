// Lets the traveller change their account name.

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class ChangeNameDialog extends StatefulWidget {
  const ChangeNameDialog({super.key, required this.currentName});

  final String currentName;

  /// Creates the state that holds the typed name.
  @override
  State<ChangeNameDialog> createState() => _ChangeNameDialogState();
}

class _ChangeNameDialogState extends State<ChangeNameDialog> {
  late final _name = TextEditingController(text: widget.currentName);
  bool _busy = false;
  String? _error;

  /// Releases the text field.
  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  /// Saves the new name in two places. The greeting and side menu read it from
  /// Firebase Auth, and the profile page reads it from Firestore.
  Future<void> _save() async {
    if (_busy) return;
    final name = _name.text.trim().replaceAll(RegExp(r'\s+'), ' ');
    if (name.length < 2) {
      setState(() => _error = 'Enter your full name.');
      return;
    }
    final user = FirebaseAuth.instance.currentUser;
    if (user == null) {
      setState(() => _error = 'Log in again to change your name.');
      return;
    }

    setState(() {
      _busy = true;
      _error = null;
    });

    try {
      await user.updateDisplayName(name);
      await FirebaseFirestore.instance
          .collection('users')
          .doc(user.uid)
          .set({
            'fullName': name,
            'updatedAt': FieldValue.serverTimestamp(),
          }, SetOptions(merge: true))
          .timeout(const Duration(seconds: 15));
    } on FirebaseAuthException catch (error) {
      _fail(
        error.code == 'network-request-failed'
            ? 'Check your internet connection.'
            : 'Unable to change your name.',
      );
      return;
    } catch (_) {
      _fail('Unable to change your name. Please try again.');
      return;
    }

    if (mounted) Navigator.pop(context, name);
  }

  /// Shows why the name was not saved and lets the traveller try again.
  void _fail(String message) {
    if (!mounted) return;
    setState(() {
      _busy = false;
      _error = message;
    });
  }

  /// Builds the dialog, which cannot be closed while the name is being saved.
  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: !_busy,
      child: AlertDialog(
        scrollable: true,
        title: const TripDialogHeader(
          icon: Icons.badge_outlined,
          title: 'Change name',
        ),
        content: TextField(
          controller: _name,
          enabled: !_busy,
          autofocus: true,
          keyboardType: TextInputType.name,
          textCapitalization: TextCapitalization.words,
          textInputAction: TextInputAction.done,
          autofillHints: const [AutofillHints.name],
          inputFormatters: [LengthLimitingTextInputFormatter(60)],
          onSubmitted: (_) => _save(),
          decoration: InputDecoration(
            labelText: 'Full name',
            errorText: _error,
            errorMaxLines: 3,
            prefixIcon: const Icon(Icons.person_outline_rounded),
          ),
        ),
        actions: [
          TextButton(
            onPressed: _busy ? null : () => Navigator.pop(context),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: _busy ? null : _save,
            child: _busy
                ? const SizedBox.square(
                    dimension: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Text('Save'),
          ),
        ],
      ),
    );
  }
}
