// Shows the account registration form.

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:trip_logic/main.dart';
import 'package:trip_logic/pages/start/login.dart';
import 'package:trip_logic/pages/start/splash.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/widgets/auth_shell.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class RegisterPage extends StatefulWidget {
  const RegisterPage({super.key});

  @override
  State<RegisterPage> createState() => _RegisterPageState();
}

class _RegisterPageState extends State<RegisterPage> {
  static final _emailPattern = RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$');

  final TextEditingController _nameController = TextEditingController();
  final TextEditingController _emailController = TextEditingController();
  final TextEditingController _passwordController = TextEditingController();
  final TextEditingController _confirmPasswordController =
      TextEditingController();

  final _showPassword = ValueNotifier(false);
  final _showConfirmPassword = ValueNotifier(false);
  final _isLoading = ValueNotifier(false);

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

    if (!_emailPattern.hasMatch(email)) {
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

  void _showError(String message) {
    _showSnackBar(message, AppStatus.error, Icons.error_outline_rounded);
  }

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

  static PageRouteBuilder<T> _noTransitionRoute<T>(Widget page) =>
      PageRouteBuilder<T>(
        pageBuilder: (_, _, _) => page,
        transitionDuration: Duration.zero,
        reverseTransitionDuration: Duration.zero,
      );

  void _goBack() {
    Navigator.of(context).pushAndRemoveUntil(
      _noTransitionRoute(const SplashIntroPage()),
      (route) => false,
    );
  }

  void _openLogin() {
    Navigator.of(context).push(_noTransitionRoute(const LoginPage()));
  }

  void _togglePasswordVisibility() {
    _showPassword.value = !_showPassword.value;
  }

  void _toggleConfirmPasswordVisibility() {
    _showConfirmPassword.value = !_showConfirmPassword.value;
  }

  void _submitConfirmPassword(String _) {
    _register();
  }

  @override
  Widget build(BuildContext context) {
    final colorScheme = Theme.of(context).colorScheme;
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

    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: startupOverlayStyle(colorScheme),
      child: Builder(
        builder: (keyboardContext) {
          final keyboardVisible =
              MediaQuery.viewInsetsOf(keyboardContext).bottom > 0;
          final topPadding = MediaQuery.paddingOf(keyboardContext).top;

          return Scaffold(
            backgroundColor: AppTheme.card(colorScheme),
            body: LayoutBuilder(
              builder: (_, constraints) {
                final screenHeight = constraints.maxHeight;
                final preferredHeroHeight = keyboardVisible
                    ? topPadding + 102
                    : (screenHeight * 0.38).clamp(250.0, 310.0).toDouble();
                final heroHeight = preferredHeroHeight
                    .clamp(0.0, screenHeight)
                    .toDouble();
                final panelTop = (heroHeight - 34).clamp(0.0, screenHeight);

                return Stack(
                  children: [
                    Positioned(
                      top: 0,
                      left: 0,
                      right: 0,
                      height: heroHeight,
                      child: AuthHero(
                        compact: keyboardVisible,
                        onBack: _goBack,
                        badgeLabel: 'REGISTER',
                        badgeIcon: Icons.person_add_alt_1_rounded,
                        badgeSemanticsLabel: 'Trip Logic registration',
                        titleLead: 'Create your\n',
                        titleAccent: 'account.',
                        subtitle:
                            'Create an account and start planning your next trip.',
                      ),
                    ),
                    Positioned.fill(top: panelTop, child: panel),
                  ],
                );
              },
            ),
          );
        },
      ),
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
