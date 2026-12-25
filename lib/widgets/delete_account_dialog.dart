// Confirms the password before deleting the account.

import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:trip_logic/services/api_service.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class DeleteAccountDialog extends StatefulWidget {
  const DeleteAccountDialog({super.key});

  /// Creates the state that holds the typed password.
  @override
  State<DeleteAccountDialog> createState() => _DeleteAccountDialogState();
}

class _DeleteAccountDialogState extends State<DeleteAccountDialog> {
  final _password = TextEditingController();
  bool _hidden = true;
  bool _busy = false;
  String? _error;

  /// Releases the password field.
  @override
  void dispose() {
    _password.dispose();
    super.dispose();
  }

  /// Checks the password again, then deletes the account on the server. A
  /// failure to clear the saved avatar colour is ignored, because the account
  /// is already gone.
  Future<void> _delete() async {
    if (_busy) return;
    if (_password.text.isEmpty) {
      setState(() => _error = 'Enter your password.');
      return;
    }
    final user = FirebaseAuth.instance.currentUser;
    final email = user?.email;
    if (user == null || email == null) {
      setState(() => _error = 'Log in again to delete your account.');
      return;
    }

    setState(() {
      _busy = true;
      _error = null;
    });

    ApiService? api;
    try {
      await user.reauthenticateWithCredential(
        EmailAuthProvider.credential(email: email, password: _password.text),
      );
      await user.getIdToken(true);
      api = ApiService();
      await api.deleteAccount(user.uid);
    } on FirebaseAuthException catch (error) {
      _fail(switch (error.code) {
        'wrong-password' || 'invalid-credential' => 'Incorrect password.',
        'too-many-requests' => 'Too many attempts. Please try again later.',
        'network-request-failed' => 'Check your internet connection.',
        _ => 'Unable to check your password.',
      });
      return;
    } on ApiException catch (error) {
      _fail(error.message);
      return;
    } catch (_) {
      _fail('Unable to delete your account. Please try again.');
      return;
    } finally {
      api?.close();
    }

    try {
      final preferences = await SharedPreferences.getInstance();
      await preferences.remove('profile_colour_index:${user.uid}');
    } catch (_) {
    }
    if (mounted) Navigator.pop(context, true);
  }

  /// Shows why the account was not deleted and lets the traveller try again.
  void _fail(String message) {
    if (!mounted) return;
    setState(() {
      _busy = false;
      _error = message;
    });
  }

  /// Builds the dialog, which cannot be closed while the account
  /// is being deleted.
  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;

    return PopScope(
      canPop: !_busy,
      child: AlertDialog(
        scrollable: true,
        title: TripDialogHeader(
          icon: Icons.delete_forever_rounded,
          title: 'Enter password',
          accentColor: colors.error,
        ),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const Text('Confirm it is you by entering your account password.'),
            const SizedBox(height: 16),
            TextField(
              controller: _password,
              enabled: !_busy,
              obscureText: _hidden,
              autofillHints: const [AutofillHints.password],
              onSubmitted: (_) => _delete(),
              decoration: InputDecoration(
                labelText: 'Password',
                errorText: _error,
                errorMaxLines: 3,
                prefixIcon: const Icon(Icons.lock_outline_rounded),
                suffixIcon: IconButton(
                  tooltip: _hidden ? 'Show password' : 'Hide password',
                  icon: Icon(
                    _hidden
                        ? Icons.visibility_outlined
                        : Icons.visibility_off_outlined,
                  ),
                  onPressed: () => setState(() => _hidden = !_hidden),
                ),
              ),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: _busy ? null : () => Navigator.pop(context, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            style: FilledButton.styleFrom(
              backgroundColor: colors.error,
              foregroundColor: colors.onError,
            ),
            onPressed: _busy ? null : _delete,
            child: _busy
                ? const SizedBox.square(
                    dimension: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Text('Delete account'),
          ),
        ],
      ),
    );
  }
}
