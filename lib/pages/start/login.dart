// Shows the sign-in form.

import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/material.dart';
import 'package:trip_logic/main.dart';
import 'package:trip_logic/pages/start/register.dart';
import 'package:trip_logic/pages/start/splash.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/widgets/auth_shell.dart';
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
  final _isPasswordVisible = ValueNotifier(false);
  final _isLoading = ValueNotifier(false);

  /// Releases the text fields and the notifiers.
  @override
  void dispose() {
    _emailController.dispose();
    _passwordController.dispose();
    _isPasswordVisible.dispose();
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

              formState.save();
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

            final theme = Theme.of(statefulDialogContext);
            final colorScheme = theme.colorScheme;

            return AlertDialog(
              scrollable: true,
              titlePadding: const EdgeInsets.fromLTRB(24, 24, 24, 0),
              contentPadding: const EdgeInsets.fromLTRB(24, 16, 24, 8),
              actionsPadding: const EdgeInsets.fromLTRB(18, 8, 18, 18),
              title: const TripDialogHeader(
                icon: Icons.lock_reset_rounded,
                title: 'Reset password',
              ),
              content: Form(
                key: formKey,
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Enter the email address related to your account. '
                      'We will send you a link to create a new password.',
                      style: theme.textTheme.bodyMedium?.copyWith(
                        color: colorScheme.onSurfaceVariant,
                      ),
                    ),
                    const SizedBox(height: 20),
                    TextFormField(
                      initialValue: resetEmail,
                      enabled: !isSending,
                      autofocus: true,
                      keyboardType: TextInputType.emailAddress,
                      textInputAction: TextInputAction.done,
                      autocorrect: false,
                      enableSuggestions: false,
                      onSaved: (value) => resetEmail = value?.trim() ?? '',
                      onFieldSubmitted: (_) => sendResetEmail(),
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
                      decoration: const InputDecoration(
                        labelText: 'Account email',
                        hintText: 'you@example.com',
                        prefixIcon: Icon(Icons.mail_outline_rounded),
                      ),
                    ),
                    if (requestError != null) ...[
                      const SizedBox(height: 12),
                      Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Icon(
                            Icons.error_outline_rounded,
                            size: 19,
                            color: colorScheme.error,
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              requestError!,
                              style: theme.textTheme.bodySmall?.copyWith(
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ],
                  ],
                ),
              ),
              actions: [
                TextButton(
                  onPressed: isSending
                      ? null
                      : () => Navigator.of(dialogContext).pop(),
                  child: const Text('Cancel'),
                ),
                FilledButton(
                  onPressed: isSending ? null : sendResetEmail,
                  child: isSending
                      ? SizedBox.square(
                          dimension: 19,
                          child: CircularProgressIndicator(
                            strokeWidth: 2.3,
                            color: colorScheme.onSurfaceVariant,
                          ),
                        )
                      : const Text('Send reset link'),
                ),
              ],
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

  /// Shows a short message at the bottom and replaces the previous one.
  void _showSnackBar(
    String message,
    AppStatus status,
    IconData icon, [
    Duration duration = const Duration(seconds: 4),
  ]) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(
        tripStatusSnackBar(
          context,
          message: message,
          status: status,
          icon: icon,
          duration: duration,
        ),
      );
  }

  /// Shows an error message.
  void _showMessage(String message) {
    _showSnackBar(message, AppStatus.error, Icons.error_outline_rounded);
  }

  /// Shows a success message.
  void _showSuccessMessage(
    String message, [
    Duration duration = const Duration(seconds: 4),
  ]) {
    _showSnackBar(
      message,
      AppStatus.success,
      Icons.mark_email_read_rounded,
      duration,
    );
  }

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

  /// Shows or hides the typed password.
  void _togglePasswordVisibility() {
    _isPasswordVisible.value = !_isPasswordVisible.value;
  }

  /// Signs in when the traveller presses Done on the keyboard, unless a sign-in
  /// is already running.
  void _submitPassword(String _) {
    if (!_isLoading.value) _login();
  }

  /// Builds the page from the photo header and the sign-in panel.
  @override
  Widget build(BuildContext context) {
    final panel = _LoginPanel(
      emailController: _emailController,
      passwordController: _passwordController,
      passwordVisibility: _isPasswordVisible,
      loading: _isLoading,
      onTogglePasswordVisibility: _togglePasswordVisibility,
      onPasswordSubmitted: _submitPassword,
      onForgotPassword: _showPasswordResetDialog,
      onLogin: _login,
      onRegister: _openRegister,
    );

    return AuthFormLayout(
      heroBuilder: (compact) => AuthHero(
        compact: compact,
        onBack: _goBack,
        badgeLabel: 'SIGN IN',
        badgeIcon: Icons.login_rounded,
        badgeSemanticsLabel: 'Trip Logic sign in',
        titleLead: 'Welcome\n',
        titleAccent: 'back.',
        subtitle: 'Sign in to continue planning your next trip.',
      ),
      panel: panel,
    );
  }
}

class _LoginPanel extends StatelessWidget {
  const _LoginPanel({
    required this.emailController,
    required this.passwordController,
    required this.passwordVisibility,
    required this.loading,
    required this.onTogglePasswordVisibility,
    required this.onPasswordSubmitted,
    required this.onForgotPassword,
    required this.onLogin,
    required this.onRegister,
  });

  final TextEditingController emailController;
  final TextEditingController passwordController;
  final ValueNotifier<bool> passwordVisibility;
  final ValueNotifier<bool> loading;
  final VoidCallback onTogglePasswordVisibility;
  final ValueChanged<String> onPasswordSubmitted;
  final VoidCallback onForgotPassword;
  final VoidCallback onLogin;
  final VoidCallback onRegister;

  /// Builds the panel with the fields, the actions and the
  /// other sign-in options.
  @override
  Widget build(BuildContext context) {
    return AuthSheet(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          AuthModeSwitch(loginSelected: true, onSwitch: onRegister),
          const SizedBox(height: 26),
          const AuthSheetHeading(
            title: 'Sign in to your account',
            subtitle: 'Enter your details below to continue.',
          ),
          const SizedBox(height: 22),
          TextField(
            controller: emailController,
            autocorrect: false,
            enableSuggestions: false,
            keyboardType: TextInputType.emailAddress,
            textInputAction: TextInputAction.next,
            decoration: authInputDecoration(
              context,
              hintText: 'Enter email',
              icon: Icons.mail_outline_rounded,
            ),
          ),
          const SizedBox(height: 14),
          ValueListenableBuilder<bool>(
            valueListenable: passwordVisibility,
            builder: (fieldContext, isVisible, _) => TextField(
              controller: passwordController,
              obscureText: !isVisible,
              autocorrect: false,
              enableSuggestions: false,
              textInputAction: TextInputAction.done,
              onSubmitted: onPasswordSubmitted,
              decoration: authInputDecoration(
                fieldContext,
                hintText: 'Password',
                icon: Icons.lock_outline_rounded,
                suffixIcon: IconButton(
                  tooltip: isVisible ? 'Hide password' : 'Show password',
                  onPressed: onTogglePasswordVisibility,
                  icon: Icon(
                    isVisible
                        ? Icons.visibility_outlined
                        : Icons.visibility_off_outlined,
                    size: 20,
                  ),
                ),
              ),
            ),
          ),
          const SizedBox(height: 10),
          ValueListenableBuilder<bool>(
            valueListenable: loading,
            builder: (_, isLoading, _) => _SessionActions(
              enabled: !isLoading,
              onForgotPassword: onForgotPassword,
            ),
          ),
          const SizedBox(height: 20),
          ValueListenableBuilder<bool>(
            valueListenable: loading,
            builder: (_, isLoading, _) => AuthPrimaryButton(
              label: 'Login',
              loading: isLoading,
              onPressed: onLogin,
            ),
          ),
          const SizedBox(height: 26),
          const AuthDividerLabel(label: 'Or login with'),
          const SizedBox(height: 18),
          const AuthSocialOptions(),
        ],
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

  /// Builds the "Stay signed in" note and the "Forgot password" link, one above
  /// the other when the screen is narrow or the text is large.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;
    final textScale = MediaQuery.textScalerOf(context).scale(1);
    final staySignedIn = Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Container(
          width: 22,
          height: 22,
          decoration: BoxDecoration(
            color: colorScheme.primary,
            shape: BoxShape.circle,
          ),
          child: Icon(
            Icons.check_rounded,
            size: 15,
            color: colorScheme.onPrimary,
          ),
        ),
        const SizedBox(width: 9),
        Flexible(
          child: Text(
            'Stay signed in',
            style: theme.textTheme.bodySmall?.copyWith(
              color: colorScheme.onSurface,
              fontWeight: FontWeight.w600,
            ),
          ),
        ),
      ],
    );
    final forgotPassword = TextButton(
      onPressed: enabled ? onForgotPassword : null,
      style: TextButton.styleFrom(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 10),
        minimumSize: const Size(48, 44),
        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
      ),
      child: const Text('Forgot password?'),
    );

    return LayoutBuilder(
      builder: (_, constraints) {
        final stackActions = constraints.maxWidth < 360 || textScale > 1.2;

        if (stackActions) {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              staySignedIn,
              const SizedBox(height: 2),
              Align(alignment: Alignment.centerRight, child: forgotPassword),
            ],
          );
        }

        return Row(
          children: [
            Expanded(child: staySignedIn),
            const SizedBox(width: 10),
            forgotPassword,
          ],
        );
      },
    );
  }
}
