// Shows the sign-in form.

import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/material.dart';
import 'package:trip_logic/main.dart';
import 'package:trip_logic/pages/start/register.dart';
import 'package:trip_logic/pages/start/splash.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/widgets/auth_shell.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/theme/trip_photos.dart';
import 'package:trip_logic/widgets/trip_dialog.dart';
import 'package:trip_logic/widgets/trip_fields.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class LoginPage extends StatefulWidget {
  const LoginPage({super.key});

  /// Creates the state that holds the typed sign-in details.
  @override
  State<LoginPage> createState() => _LoginPageState();
}

class _LoginPageState extends State<LoginPage> {
  final TextEditingController _emailController = TextEditingController();
  final TextEditingController _passwordController = TextEditingController();
  final _isLoading = ValueNotifier(false);

  /// Releases the text fields and the notifiers.
  @override
  void dispose() {
    _emailController.dispose();
    _passwordController.dispose();
    _isLoading.dispose();
    super.dispose();
  }

  /// Checks the form, signs in and replaces the start pages with the chat.
  Future<void> _login() async {
    FocusScope.of(context, createDependency: false).unfocus();

    final email = _emailController.text.trim();
    final password = _passwordController.text;

    if (email.isEmpty) {
      _showMessage('Enter your email address.');
      return;
    }

    if (!emailPattern.hasMatch(email)) {
      _showMessage('Enter a valid email address.');
      return;
    }

    if (password.isEmpty) {
      _showMessage('Enter your password.');
      return;
    }

    _isLoading.value = true;

    try {
      await FirebaseAuth.instance.signInWithEmailAndPassword(
        email: email,
        password: password,
      );

      if (!mounted) return;

      _isLoading.value = false;
      _showSuccessMessage(
        'Login successful. Welcome back!',
        const Duration(seconds: 3),
      );
      AuthGate.resetNavigation(context);
    } catch (error) {
      if (!mounted) return;

      _isLoading.value = false;
      _showMessage(
        error is FirebaseAuthException
            ? _firebaseErrorMessage(error)
            : 'Something went wrong. Please try again.',
      );
    }
  }

  /// Asks for the address that should receive a password reset link.
  Future<void> _showPasswordResetDialog() {
    var resetEmail = _emailController.text.trim();
    final formKey = GlobalKey<FormState>();
    bool isSending = false;
    String? requestError;

    return showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (dialogContext) {
        return StatefulBuilder(
          builder: (statefulDialogContext, setDialogState) {
            /// Sends the reset link. For an unknown address it still
            /// reports success in general words, so nobody can find out who
            /// has an account.
            Future<void> sendResetEmail() async {
              if (isSending) return;

              final formState = formKey.currentState;
              if (formState == null || !formState.validate()) return;

              final email = resetEmail;

              setDialogState(() {
                isSending = true;
                requestError = null;
              });

              var successMessage =
                  'Password reset email sent. Check your inbox and spam folder.';

              try {
                await FirebaseAuth.instance.sendPasswordResetEmail(
                  email: email,
                );
              } on FirebaseAuthException catch (error) {
                if (error.code == 'user-not-found') {
                  successMessage =
                      'If an account is connected to this email, a password reset link has been sent.';
                } else {
                  if (!dialogContext.mounted) return;

                  setDialogState(() {
                    isSending = false;
                    requestError = _passwordResetErrorMessage(error);
                  });
                  return;
                }
              } catch (_) {
                if (!dialogContext.mounted) return;

                setDialogState(() {
                  isSending = false;
                  requestError = 'Something went wrong. Please try again.';
                });
                return;
              }

              if (!dialogContext.mounted) return;

              Navigator.of(dialogContext).pop();

              if (!mounted) return;

              _emailController.text = email;
              _showSuccessMessage(successMessage);
            }

            return TripDialog(
              photo: TripPhoto.palms,
              icon: TripIcons.key,
              title: 'Reset password',
              message:
                  'Enter the email address related to your account. '
                  'We will send you a link to create a new password.',
              canCancel: false,
              busy: isSending,
              actionLabel: 'Send reset link',
              onAction: sendResetEmail,
              child: Form(
                key: formKey,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    TripFieldGroup(
                      onPopup: true,
                      children: [
                        TripField(
                          label: 'Account email',
                          hint: 'you@example.com',
                          initialValue: resetEmail,
                          enabled: !isSending,
                          keyboardType: TextInputType.emailAddress,
                          textInputAction: TextInputAction.done,
                          onChanged: (value) => resetEmail = value.trim(),
                          onSubmitted: (_) => sendResetEmail(),
                          validator: (value) {
                            final email = value?.trim() ?? '';

                            if (email.isEmpty) {
                              return 'Enter your email address.';
                            }

                            if (!emailPattern.hasMatch(email)) {
                              return 'Enter a valid email address.';
                            }

                            return null;
                          },
                        ),
                      ],
                    ),
                    if (requestError != null)
                      Padding(
                        padding: const EdgeInsets.fromLTRB(6, 12, 6, 0),
                        child: TripStatusLine(requestError!),
                      ),
                  ],
                ),
              ),
            );
          },
        );
      },
    );
  }

  /// Turns a Firebase sign-in error into plain words. A wrong email and a wrong
  /// password get the same text, so nobody can test for accounts.
  static String _firebaseErrorMessage(
    FirebaseAuthException error,
  ) => switch (error.code) {
    'invalid-email' => 'Enter a valid email address.',
    'invalid-credential' ||
    'user-not-found' ||
    'wrong-password' => 'The email or password is incorrect.',
    'user-disabled' => 'This account has been disabled.',
    'too-many-requests' => 'Too many login attempts. Please try again later.',
    'network-request-failed' => 'Check your internet connection and try again.',
    _ => 'Unable to log in. Please try again.',
  };

  /// Turns a Firebase error during a password reset into plain words.
  static String _passwordResetErrorMessage(FirebaseAuthException error) =>
      switch (error.code) {
        'invalid-email' => 'Enter a valid email address.',
        'missing-email' => 'Enter your email address.',
        'too-many-requests' =>
          'Too many requests. Please wait and try again later.',
        'network-request-failed' =>
          'Check your internet connection and try again.',
        'operation-not-allowed' => 'Password reset is not currently available.',
        _ => 'Unable to send the password reset email.',
      };

  /// Shows an error message.
  void _showMessage(String message) => showTripMessage(context, message);

  /// Shows a success message.
  void _showSuccessMessage(
    String message, [
    Duration duration = const Duration(seconds: 4),
  ]) => showTripMessage(
    context,
    message,
    status: AppStatus.success,
    duration: duration,
  );

  /// Returns to the welcome screen and clears the pages opened before it.
  void _goBack() {
    Navigator.of(context).pushAndRemoveUntil(
      noTransitionRoute(const SplashIntroPage()),
      (route) => false,
    );
  }

  /// Opens the registration page.
  void _openRegister() {
    Navigator.of(context).push(noTransitionRoute(const RegisterPage()));
  }

  /// Signs in when the traveller presses Done on the keyboard, unless a sign-in
  /// is already running.
  void _submitPassword(String _) {
    if (!_isLoading.value) _login();
  }

  /// Builds the page with the fields, the actions and the other
  /// sign-in options.
  @override
  Widget build(BuildContext context) {
    final dark = Theme.of(context).brightness == Brightness.dark;

    return AuthFormLayout(
      photo: dark ? TripPhoto.lighthouseDusk : TripPhoto.lighthouse,
      alignment: dark ? const Alignment(-.55, 0) : const Alignment(-.5, 0),
      sky: dark ? null : const Color(0xFFD3DADF),
      title: 'Welcome back.',
      subtitle: 'Sign in to continue planning your next trip.',
      onBack: _goBack,
      child: ValueListenableBuilder<bool>(
        valueListenable: _isLoading,
        builder: (context, loading, _) => Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            AuthModeSwitch(loginSelected: true, onSwitch: _openRegister),
            const SizedBox(height: 14),
            TripFieldGroup(
              children: [
                TripField(
                  label: 'Enter email',
                  filledLabel: 'Email',
                  controller: _emailController,
                  keyboardType: TextInputType.emailAddress,
                  textInputAction: TextInputAction.next,
                ),
                TripField(
                  label: 'Password',
                  controller: _passwordController,
                  password: true,
                  textInputAction: TextInputAction.done,
                  onSubmitted: _submitPassword,
                ),
              ],
            ),
            const SizedBox(height: 8),
            _SessionActions(
              enabled: !loading,
              onForgotPassword: _showPasswordResetDialog,
            ),
            const SizedBox(height: 10),
            AuthPrimaryButton(
              label: 'Login',
              loading: loading,
              onPressed: _login,
            ),
            const SizedBox(height: 22),
            const AuthSocialOptions(label: 'Or login with'),
          ],
        ),
      ),
    );
  }
}

class _SessionActions extends StatelessWidget {
  const _SessionActions({
    required this.enabled,
    required this.onForgotPassword,
  });

  final bool enabled;
  final VoidCallback onForgotPassword;

  /// Builds the "Stay signed in" note and the "Forgot password" link, which
  /// move below each other when they do not fit in one line.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Wrap(
      alignment: WrapAlignment.spaceBetween,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        Padding(
          padding: const EdgeInsets.only(left: 4),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Container(
                width: 21,
                height: 21,
                decoration: const BoxDecoration(
                  color: AppColors.primary,
                  shape: BoxShape.circle,
                ),
                child: const Icon(
                  TripIcons.check,
                  size: 13,
                  color: AppColors.white,
                ),
              ),
              const SizedBox(width: 10),
              Flexible(child: Text('Stay signed in', style: text.labelMedium)),
            ],
          ),
        ),
        TextButton(
          onPressed: enabled ? onForgotPassword : null,
          style: TextButton.styleFrom(
            padding: const EdgeInsets.symmetric(horizontal: 6),
            minimumSize: const Size(48, 48),
            textStyle: text.labelMedium,
          ),
          child: const Text('Forgot password?'),
        ),
      ],
    );
  }
}
