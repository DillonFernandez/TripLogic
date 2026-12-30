// Shows the account registration form.

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/material.dart';
import 'package:trip_logic/main.dart';
import 'package:trip_logic/pages/start/login.dart';
import 'package:trip_logic/pages/start/splash.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/widgets/auth_shell.dart';
import 'package:trip_logic/theme/trip_photos.dart';
import 'package:trip_logic/widgets/trip_fields.dart';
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

  final _isLoading = ValueNotifier(false);

  /// Releases the text fields and the notifiers.
  @override
  void dispose() {
    _nameController.dispose();
    _emailController.dispose();
    _passwordController.dispose();
    _confirmPasswordController.dispose();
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
        await FirebaseFirestore.instance
            .collection('users')
            .doc(user.uid)
            .set({
              'uid': user.uid,
              'fullName': fullName,
              'email': user.email ?? email,
              'createdAt': FieldValue.serverTimestamp(),
              'updatedAt': FieldValue.serverTimestamp(),
            })
            .timeout(
              const Duration(seconds: 15),
              onTimeout: () => throw FirebaseException(
                plugin: 'cloud_firestore',
                code: 'deadline-exceeded',
              ),
            );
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

  /// Shows an error message.
  void _showError(String message) => showTripMessage(context, message);

  /// Confirms the new account and says whether the verification email
  /// could be sent.
  void _showVerificationMessage(bool verificationSent, String email) =>
      showTripMessage(
        context,
        verificationSent
            ? 'Account created! Check $email to verify your email.'
            : 'Account created, but the verification email could not be sent.',
        status: verificationSent ? AppStatus.success : AppStatus.warning,
        duration: const Duration(seconds: 5),
      );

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

  /// Registers when the traveller presses Done on the keyboard.
  void _submitConfirmPassword(String _) {
    _register();
  }

  /// Builds the page with the fields, the register button and the
  /// other registration options.
  @override
  Widget build(BuildContext context) {
    return AuthFormLayout(
      photo: TripPhoto.palms,
      alignment: const Alignment(-.9, 0),
      sky: const Color(0xFFCFE2F5),
      horizon: .4,
      title: 'Create your\naccount.',
      subtitle: 'Create an account and start planning your next trip.',
      onBack: _goBack,
      child: ValueListenableBuilder<bool>(
        valueListenable: _isLoading,
        builder: (context, loading, _) => Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            AuthModeSwitch(loginSelected: false, onSwitch: _openLogin),
            const SizedBox(height: 14),
            TripFieldGroup(
              children: [
                TripField(
                  label: 'Full name',
                  controller: _nameController,
                  keyboardType: TextInputType.name,
                  textInputAction: TextInputAction.next,
                  textCapitalization: TextCapitalization.words,
                  autofillHints: const [AutofillHints.name],
                ),
                TripField(
                  label: 'Email address',
                  controller: _emailController,
                  keyboardType: TextInputType.emailAddress,
                  textInputAction: TextInputAction.next,
                  autofillHints: const [AutofillHints.email],
                ),
                TripField(
                  label: 'Password',
                  controller: _passwordController,
                  password: true,
                  textInputAction: TextInputAction.next,
                  autofillHints: const [AutofillHints.newPassword],
                ),
                TripField(
                  label: 'Confirm password',
                  controller: _confirmPasswordController,
                  password: true,
                  textInputAction: TextInputAction.done,
                  onSubmitted: _submitConfirmPassword,
                ),
              ],
            ),
            const SizedBox(height: 18),
            AuthPrimaryButton(
              label: 'Register',
              loading: loading,
              onPressed: _register,
            ),
            const SizedBox(height: 22),
            const AuthSocialOptions(label: 'Or register with'),
          ],
        ),
      ),
    );
  }
}
