// Shows the account registration form.

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/material.dart';
import 'package:trip_logic/main.dart';
import 'package:trip_logic/pages/start/login.dart';
import 'package:trip_logic/pages/start/splash.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/widgets/auth_shell.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class RegisterPage extends StatefulWidget {
  const RegisterPage({super.key});

  /// Creates the state that holds the typed account details.
  @override
  State<RegisterPage> createState() => _RegisterPageState();
}

class _RegisterPageState extends State<RegisterPage> {
  final TextEditingController _nameController = TextEditingController();
  final TextEditingController _emailController = TextEditingController();
  final TextEditingController _passwordController = TextEditingController();
  final TextEditingController _confirmPasswordController =
      TextEditingController();

  final _showPassword = ValueNotifier(false);
  final _showConfirmPassword = ValueNotifier(false);
  final _isLoading = ValueNotifier(false);

  /// Releases the text fields and the notifiers.
  @override
  void dispose() {
    _nameController.dispose();
    _emailController.dispose();
    _passwordController.dispose();
    _confirmPasswordController.dispose();
    _showPassword.dispose();
    _showConfirmPassword.dispose();
    _isLoading.dispose();
    super.dispose();
  }

  /// Checks the form, creates the account and saves the profile. If the profile
  /// cannot be saved, the new account is removed so the traveller can register
  /// again with the same email.
  Future<void> _register() async {
    if (_isLoading.value) return;

    FocusScope.of(context, createDependency: false).unfocus();

    final fullName = _nameController.text.trim();
    final email = _emailController.text.trim();
    final password = _passwordController.text;
    final confirmPassword = _confirmPasswordController.text;

    if (fullName.length < 2) {
      _showError('Enter your full name.');
      return;
    }

    if (!emailPattern.hasMatch(email)) {
      _showError('Enter a valid email address.');
      return;
    }

    if (password.length < 6) {
      _showError('Your password must contain at least 6 characters.');
      return;
    }

    if (password != confirmPassword) {
      _showError('The passwords do not match.');
      return;
    }

    _isLoading.value = true;

    try {
      final credential = await FirebaseAuth.instance
          .createUserWithEmailAndPassword(email: email, password: password);

      final user = credential.user;

      if (user == null) {
        throw Exception('Firebase did not create the account.');
      }

      try {
        await user.updateDisplayName(fullName);
        await user.getIdToken(true);
      } catch (_) {}

      try {
        await FirebaseFirestore.instance.collection('users').doc(user.uid).set({
          'uid': user.uid,
          'fullName': fullName,
          'email': user.email ?? email,
          'createdAt': FieldValue.serverTimestamp(),
          'updatedAt': FieldValue.serverTimestamp(),
        });
      } on FirebaseException {
        try {
          await user.delete();
        } catch (_) {}
        rethrow;
      }

      bool verificationSent = false;
      try {
        await user.sendEmailVerification();
        verificationSent = true;
      } catch (_) {}

      if (!mounted) return;

      _isLoading.value = false;
      _showVerificationMessage(verificationSent, email);
      AuthGate.resetNavigation(context);
    } catch (error) {
      if (!mounted) return;

      _isLoading.value = false;

      if (error is FirebaseAuthException) {
        _showError(_firebaseErrorMessage(error));
      } else if (error is FirebaseException) {
        _showError(
          error.plugin == 'cloud_firestore'
              ? 'Your account profile could not be saved. Please try registering again.'
              : 'Unable to create your account. Please try again.',
        );
      } else {
        _showError('Something went wrong. Please try again.');
      }
    }
  }

  /// Turns a Firebase registration error into plain words.
  static String _firebaseErrorMessage(
    FirebaseAuthException error,
  ) => switch (error.code) {
    'email-already-in-use' => 'An account already exists with this email.',
    'invalid-email' => 'Enter a valid email address.',
    'weak-password' => 'Choose a stronger password.',
    'operation-not-allowed' => 'Email registration is not currently available.',
    'network-request-failed' => 'Check your internet connection and try again.',
    'too-many-requests' => 'Too many attempts. Please try again later.',
    _ => 'Unable to create your account.',
  };

  /// Shows a short message at the bottom and replaces the previous one.
  void _showSnackBar(
    String message,
    AppStatus status,
    IconData iconData, [
    Duration duration = const Duration(seconds: 4),
  ]) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(
        tripStatusSnackBar(
          context,
          message: message,
          status: status,
          icon: iconData,
          duration: duration,
        ),
      );
  }

  /// Shows an error message.
  void _showError(String message) {
    _showSnackBar(message, AppStatus.error, Icons.error_outline_rounded);
  }

  /// Confirms the new account and says whether the verification email
  /// could be sent.
  void _showVerificationMessage(bool verificationSent, String email) {
    _showSnackBar(
      verificationSent
          ? 'Account created! Check $email to verify your email.'
          : 'Account created, but the verification email could not be sent.',
      verificationSent ? AppStatus.success : AppStatus.warning,
      verificationSent
          ? Icons.mark_email_read_rounded
          : Icons.warning_amber_rounded,
      const Duration(seconds: 5),
    );
  }

  /// Returns to the welcome screen and clears the pages opened before it.
  void _goBack() {
    Navigator.of(context).pushAndRemoveUntil(
      noTransitionRoute(const SplashIntroPage()),
      (route) => false,
    );
  }

  /// Opens the sign-in page.
  void _openLogin() {
    Navigator.of(context).push(noTransitionRoute(const LoginPage()));
  }

  /// Shows or hides the password.
  void _togglePasswordVisibility() {
    _showPassword.value = !_showPassword.value;
  }

  /// Shows or hides the repeated password.
  void _toggleConfirmPasswordVisibility() {
    _showConfirmPassword.value = !_showConfirmPassword.value;
  }

  /// Registers when the traveller presses Done on the keyboard.
  void _submitConfirmPassword(String _) {
    _register();
  }

  /// Builds the page from the photo header and the registration panel.
  @override
  Widget build(BuildContext context) {
    final panel = _RegisterPanel(
      nameController: _nameController,
      emailController: _emailController,
      passwordController: _passwordController,
      confirmPasswordController: _confirmPasswordController,
      passwordVisibility: _showPassword,
      confirmPasswordVisibility: _showConfirmPassword,
      loading: _isLoading,
      onTogglePasswordVisibility: _togglePasswordVisibility,
      onToggleConfirmPasswordVisibility: _toggleConfirmPasswordVisibility,
      onConfirmPasswordSubmitted: _submitConfirmPassword,
      onRegister: _register,
      onLogin: _openLogin,
    );

    return AuthFormLayout(
      heroBuilder: (compact) => AuthHero(
        compact: compact,
        onBack: _goBack,
        badgeLabel: 'REGISTER',
        badgeIcon: Icons.person_add_alt_1_rounded,
        badgeSemanticsLabel: 'Trip Logic registration',
        titleLead: 'Create your\n',
        titleAccent: 'account.',
        subtitle: 'Create an account and start planning your next trip.',
      ),
      panel: panel,
    );
  }
}

class _RegisterPanel extends StatelessWidget {
  const _RegisterPanel({
    required this.nameController,
    required this.emailController,
    required this.passwordController,
    required this.confirmPasswordController,
    required this.passwordVisibility,
    required this.confirmPasswordVisibility,
    required this.loading,
    required this.onTogglePasswordVisibility,
    required this.onToggleConfirmPasswordVisibility,
    required this.onConfirmPasswordSubmitted,
    required this.onRegister,
    required this.onLogin,
  });

  final TextEditingController nameController;
  final TextEditingController emailController;
  final TextEditingController passwordController;
  final TextEditingController confirmPasswordController;
  final ValueNotifier<bool> passwordVisibility;
  final ValueNotifier<bool> confirmPasswordVisibility;
  final ValueNotifier<bool> loading;
  final VoidCallback onTogglePasswordVisibility;
  final VoidCallback onToggleConfirmPasswordVisibility;
  final ValueChanged<String> onConfirmPasswordSubmitted;
  final VoidCallback onRegister;
  final VoidCallback onLogin;

  /// Builds the panel with the fields, the register button and the
  /// other registration options.
  @override
  Widget build(BuildContext context) {
    return AuthSheet(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          AuthModeSwitch(loginSelected: false, onSwitch: onLogin),
          const SizedBox(height: 26),
          const AuthSheetHeading(
            title: 'Create your account',
            subtitle: 'Enter your details below to continue.',
          ),
          const SizedBox(height: 22),
          _UiInputField(
            controller: nameController,
            hintText: 'Full name',
            icon: Icons.person_outline_rounded,
            keyboardType: TextInputType.name,
            textInputAction: TextInputAction.next,
            textCapitalization: TextCapitalization.words,
            autofillHints: const [AutofillHints.name],
          ),
          const SizedBox(height: 14),
          _UiInputField(
            controller: emailController,
            hintText: 'Email address',
            icon: Icons.mail_outline_rounded,
            keyboardType: TextInputType.emailAddress,
            textInputAction: TextInputAction.next,
            autofillHints: const [AutofillHints.email],
          ),
          const SizedBox(height: 14),
          ValueListenableBuilder<bool>(
            valueListenable: passwordVisibility,
            builder: (_, isVisible, _) => _UiInputField(
              controller: passwordController,
              hintText: 'Password',
              icon: Icons.lock_outline_rounded,
              obscureText: !isVisible,
              textInputAction: TextInputAction.next,
              autofillHints: const [AutofillHints.newPassword],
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
          const SizedBox(height: 14),
          ValueListenableBuilder<bool>(
            valueListenable: confirmPasswordVisibility,
            builder: (_, isVisible, _) => _UiInputField(
              controller: confirmPasswordController,
              hintText: 'Confirm password',
              icon: Icons.lock_reset_rounded,
              obscureText: !isVisible,
              textInputAction: TextInputAction.done,
              onSubmitted: onConfirmPasswordSubmitted,
              suffixIcon: IconButton(
                tooltip: isVisible ? 'Hide password' : 'Show password',
                onPressed: onToggleConfirmPasswordVisibility,
                icon: Icon(
                  isVisible
                      ? Icons.visibility_outlined
                      : Icons.visibility_off_outlined,
                  size: 20,
                ),
              ),
            ),
          ),
          const SizedBox(height: 22),
          ValueListenableBuilder<bool>(
            valueListenable: loading,
            builder: (_, isLoading, _) => AuthPrimaryButton(
              label: 'Register',
              loading: isLoading,
              onPressed: onRegister,
            ),
          ),
          const SizedBox(height: 26),
          const AuthDividerLabel(label: 'Or register with'),
          const SizedBox(height: 18),
          const AuthSocialOptions(),
        ],
      ),
    );
  }
}

class _UiInputField extends StatelessWidget {
  const _UiInputField({
    required this.controller,
    required this.hintText,
    required this.icon,
    this.keyboardType,
    this.textInputAction,
    this.textCapitalization = TextCapitalization.none,
    this.obscureText = false,
    this.suffixIcon,
    this.onSubmitted,
    this.autofillHints,
  });

  final TextEditingController controller;
  final String hintText;
  final IconData icon;
  final TextInputType? keyboardType;
  final TextInputAction? textInputAction;
  final TextCapitalization textCapitalization;
  final bool obscureText;
  final Widget? suffixIcon;
  final ValueChanged<String>? onSubmitted;
  final Iterable<String>? autofillHints;

  /// Builds one text field. Word suggestions are off for passwords, so the
  /// keyboard does not learn them.
  @override
  Widget build(BuildContext context) {
    return TextField(
      controller: controller,
      keyboardType: keyboardType,
      textInputAction: textInputAction,
      textCapitalization: textCapitalization,
      obscureText: obscureText,
      autocorrect: false,
      enableSuggestions: !obscureText,
      autofillHints: autofillHints,
      onSubmitted: onSubmitted,
      decoration: authInputDecoration(
        context,
        hintText: hintText,
        icon: icon,
        suffixIcon: suffixIcon,
      ),
    );
  }
}
