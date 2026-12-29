// Shows the traveller's profile, settings and account actions.

import 'dart:async';
import 'dart:ui' show ImageFilter;

import 'package:cloud_firestore/cloud_firestore.dart';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:phone_form_field/phone_form_field.dart';
import 'package:trip_logic/main.dart';
import 'package:trip_logic/pages/main/travel_preferences.dart';
import 'package:trip_logic/services/api_service.dart';
import 'package:trip_logic/services/conversation_store_service.dart';
import 'package:trip_logic/services/failure_log.dart';
import 'package:trip_logic/theme/app_colors.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/trip_icons.dart';
import 'package:trip_logic/theme/trip_photos.dart';
import 'package:trip_logic/widgets/auth_shell.dart' show emailPattern;
import 'package:trip_logic/widgets/change_name_dialog.dart';
import 'package:trip_logic/widgets/date_of_birth_dialog.dart';
import 'package:trip_logic/widgets/delete_account_dialog.dart';
import 'package:trip_logic/widgets/phone_number_field.dart';
import 'package:trip_logic/widgets/profile_header.dart';
import 'package:trip_logic/widgets/trip_dialog.dart';
import 'package:trip_logic/widgets/trip_fields.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

class ProfilePage extends StatefulWidget {
  const ProfilePage({super.key});

  /// Creates the state that holds the profile form and account actions.
  @override
  State<ProfilePage> createState() => _ProfilePageState();
}

class _ProfilePageState extends State<ProfilePage> with WidgetsBindingObserver {
  /// Opens the travel preferences. The page closes its content if another
  /// account signs in, and the chips here refresh afterwards.
  Future<void> _openTravelPreferences() async {
    final uid = FirebaseAuth.instance.currentUser?.uid;
    if (uid == null) return;
    final api = ApiService();
    try {
      await Navigator.of(context).push<void>(
        MaterialPageRoute(
          builder: (_) => StreamBuilder<User?>(
            stream: FirebaseAuth.instance.authStateChanges(),
            initialData: FirebaseAuth.instance.currentUser,
            builder: (_, snapshot) => snapshot.data?.uid == uid
                ? TravelPreferencesPage(
                    load: () => api.loadTravelPreferences(uid),
                    change: (change) =>
                        api.changeTravelPreferences(uid, change),
                  )
                : const SignedOutPreferences(),
          ),
        ),
      );
    } finally {
      api.close();
    }
    if (mounted) unawaited(_loadPreferenceLabels());
  }

  /// Loads the preference chips, where a manual choice wins over a
  /// learned one. They are optional, so a failure is ignored and the page
  /// works without them.
  Future<void> _loadPreferenceLabels() async {
    final uid = FirebaseAuth.instance.currentUser?.uid;
    if (uid == null) return;
    ApiService? api;
    try {
      api = ApiService();
      final result = await api.loadTravelPreferences(uid);
      final names = <Object?, Object?>{
        for (final choice in result['choices'] as List? ?? const [])
          (choice as Map)['id']: choice['label'],
      };
      final manual = result['manual'] as Map? ?? const {};
      final learned = result['learningEnabled'] == true
          ? result['learned'] as Map? ?? const {}
          : const {};
      final saved = <Object?, Object?>{
        ...manual,
        for (final entry in learned.entries)
          if (!manual.containsKey(entry.key)) entry.key: entry.value,
      };
      if (!mounted || FirebaseAuth.instance.currentUser?.uid != uid) return;
      setState(() {
        _preferenceLabels = [
          for (final entry in saved.entries)
            if (entry.value == 'like') '${names[entry.key] ?? entry.key}',
        ];
        _avoidedLabels = [
          for (final entry in saved.entries)
            if (entry.value == 'avoid') '${names[entry.key] ?? entry.key}',
        ];
      });
    } catch (error) {
      logFailure('Unable to load preference chips', error);
    } finally {
      api?.close();
    }
  }

  List<String> _preferenceLabels = const [];
  List<String> _avoidedLabels = const [];
  Stream<List<StoredConversationSummary>>? _recentChats;

  static final _whitespacePattern = RegExp(r'\s+');

  final GlobalKey<FormState> _profileFormKey = GlobalKey<FormState>();
  final ScrollController _scrollController = ScrollController();

  bool _isSendingReset = false;
  bool _isSigningOut = false;
  late final PhoneController _phoneController;

  DateTime? _dateOfBirth;

  String? _phoneProblem;
  bool _hasSavedPhone = false;
  bool _hasSavedDateOfBirth = false;

  String _fullName = '';
  String _profileEmail = '';

  Timer? _emailChangeCheckTimer;
  Timer? _emailChangeExpiryTimer;

  String? _pendingNewEmail;
  String? _pendingEmailPassword;

  bool _isCheckingEmailChange = false;
  bool _isLoadingProfile = true;
  bool _isSavingProfile = false;
  ThemeMode _selectedThemeMode = ThemeMode.system;

  /// Guesses the phone field's country from the phone's region, or uses the
  /// United States when it is not known.
  static IsoCode _deviceIsoCode() {
    final countryCode = WidgetsBinding
        .instance
        .platformDispatcher
        .locale
        .countryCode
        ?.toUpperCase();

    if (countryCode == null || countryCode.isEmpty) {
      return IsoCode.US;
    }

    return IsoCode.values.firstWhere(
      (isoCode) => isoCode.name == countryCode,
      orElse: () => IsoCode.US,
    );
  }

  /// Loads the saved details, recent chats and preferences, and follows theme
  /// changes made elsewhere.
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);

    _phoneController = PhoneController(
      initialValue: PhoneNumber(isoCode: _deviceIsoCode(), nsn: ''),
    );

    _selectedThemeMode = appThemeModeNotifier.value;
    appThemeModeNotifier.addListener(_handleThemeModeChanged);

    unawaited(_loadProfileDetails());

    final uid = FirebaseAuth.instance.currentUser?.uid;
    if (uid != null) {
      _recentChats = ConversationStoreService().watchChats(uid: uid);
      unawaited(_loadPreferenceLabels());
    }
  }

  /// Checks every five seconds whether the traveller has opened the link sent
  /// to the new address. It gives up after 15 minutes, so the password is not
  /// kept longer than needed.
  void _startEmailChangeWatcher({
    required String newEmail,
    required String currentPassword,
  }) {
    _emailChangeCheckTimer?.cancel();
    _emailChangeExpiryTimer?.cancel();

    _pendingNewEmail = newEmail.trim().toLowerCase();
    _pendingEmailPassword = currentPassword;

    unawaited(_checkPendingEmailChange());

    _emailChangeCheckTimer = Timer.periodic(
      const Duration(seconds: 5),
      (_) => unawaited(_checkPendingEmailChange()),
    );

    _emailChangeExpiryTimer = Timer(
      const Duration(minutes: 15),
      _stopEmailChangeWatcher,
    );
  }

  /// Stops checking for the new address and forgets the typed password.
  void _stopEmailChangeWatcher() {
    _emailChangeCheckTimer?.cancel();
    _emailChangeExpiryTimer?.cancel();

    _emailChangeCheckTimer = null;
    _emailChangeExpiryTimer = null;

    _pendingNewEmail = null;
    _pendingEmailPassword = null;
  }

  /// Whether Firebase ended the session, which it also does when an email
  /// change is completed.
  static bool _isExpiredSessionError(String code) =>
      code == 'user-token-expired' ||
      code == 'invalid-user-token' ||
      code == 'user-not-found';

  /// Finishes an email change once the link has been opened. Firebase ends the
  /// old session then, so this signs in again with the new address.
  Future<void> _checkPendingEmailChange() async {
    if (_isCheckingEmailChange) return;

    final newEmail = _pendingNewEmail;
    final password = _pendingEmailPassword;

    if (newEmail == null || password == null) return;

    _isCheckingEmailChange = true;

    try {
      User? user = FirebaseAuth.instance.currentUser;

      if (user != null) {
        try {
          await user.reload();
          user = FirebaseAuth.instance.currentUser;

          final refreshedEmail = user?.email?.trim().toLowerCase();

          if (refreshedEmail != newEmail) {
            return;
          }
        } on FirebaseAuthException catch (error) {
          if (!_isExpiredSessionError(error.code)) {
            rethrow;
          }
        }
      }

      final credential = await FirebaseAuth.instance.signInWithEmailAndPassword(
        email: newEmail,
        password: password,
      );

      user = credential.user;

      if (user == null) return;

      final signedInEmail = user.email?.trim().toLowerCase();

      if (signedInEmail != newEmail) return;

      await user.getIdToken(true);

      await FirebaseFirestore.instance.collection('users').doc(user.uid).update(
        {'email': newEmail, 'updatedAt': FieldValue.serverTimestamp()},
      );

      _stopEmailChangeWatcher();

      if (!mounted) return;

      setState(() {
        _profileEmail = newEmail;
      });

      _showMessage('Your email has been verified and updated successfully.');
    } on FirebaseAuthException catch (error) {
      if (error.code == 'invalid-credential' ||
          error.code == 'wrong-password' ||
          error.code == 'user-not-found') {
        return;
      }

      if (error.code == 'network-request-failed') {
        return;
      }

      if (error.code == 'too-many-requests') {
        _stopEmailChangeWatcher();

        if (mounted) {
          _showMessage(
            'Too many verification checks. Please wait and try again.',
            isError: true,
          );
        }

        return;
      }

      _stopEmailChangeWatcher();

      if (mounted) {
        _showMessage('Unable to finish changing your email.', isError: true);
      }
    } on FirebaseException catch (error) {
      if (error.code == 'unavailable') return;

      _stopEmailChangeWatcher();

      if (mounted) {
        _showMessage('Unable to update your profile.', isError: true);
      }
    } finally {
      _isCheckingEmailChange = false;
    }
  }

  /// Copies a newly verified email address into the saved profile, which
  /// Firebase Auth does not do by itself.
  Future<void> _syncVerifiedEmail() async {
    final existingUser = FirebaseAuth.instance.currentUser;

    if (existingUser == null) return;

    try {
      await existingUser.reload();

      final refreshedUser = FirebaseAuth.instance.currentUser;
      final refreshedEmail = refreshedUser?.email?.trim();

      if (refreshedUser == null ||
          refreshedEmail == null ||
          refreshedEmail.isEmpty) {
        return;
      }

      await refreshedUser.getIdToken(true);

      final userDocument = FirebaseFirestore.instance
          .collection('users')
          .doc(refreshedUser.uid);

      final snapshot = await userDocument.get();
      final storedEmail = snapshot.data()?['email'];
      final firestoreEmail = storedEmail is String ? storedEmail.trim() : '';

      if (firestoreEmail != refreshedEmail) {
        await userDocument.update({
          'email': refreshedEmail,
          'updatedAt': FieldValue.serverTimestamp(),
        });

        if (!mounted) return;

        setState(() {
          _profileEmail = refreshedEmail;
        });

        _showMessage('Your new email address has been verified and updated.');
        return;
      }

      if (!mounted || _profileEmail == refreshedEmail) return;

      setState(() {
        _profileEmail = refreshedEmail;
      });
    } on FirebaseException {
      // Ignore profile sync failures; the UI can still load existing data.
    }
  }

  /// Loads the saved profile. Checking for a changed email takes several trips
  /// to the server, so the profile does not wait for it and keeps a newer
  /// address that the check has already found.
  Future<void> _loadProfileDetails() async {
    final user = FirebaseAuth.instance.currentUser;

    if (user == null) {
      if (!mounted) return;

      setState(() {
        _isLoadingProfile = false;
      });

      return;
    }

    unawaited(_syncVerifiedEmail());

    try {
      final snapshot = await FirebaseFirestore.instance
          .collection('users')
          .doc(user.uid)
          .get();

      final data = snapshot.data();
      final storedFullName = data?['fullName'];
      final storedEmail = data?['email'];
      final storedPhoneNumber = data?['phoneNumber'];
      final storedDateOfBirth = data?['dateOfBirth'];

      PhoneNumber? parsedPhoneNumber;

      if (storedPhoneNumber is String && storedPhoneNumber.trim().isNotEmpty) {
        try {
          parsedPhoneNumber = PhoneNumber.parse(storedPhoneNumber.trim());
        } catch (_) {
          parsedPhoneNumber = null;
        }
      }

      DateTime? parsedDateOfBirth;

      if (storedDateOfBirth is Timestamp) {
        final storedDate = storedDateOfBirth.toDate().toUtc();

        parsedDateOfBirth = DateTime(
          storedDate.year,
          storedDate.month,
          storedDate.day,
        );
      }

      if (!mounted) return;

      if (parsedPhoneNumber != null) {
        _phoneController.value = parsedPhoneNumber;
      }

      setState(() {
        _fullName = storedFullName is String
            ? storedFullName.trim()
            : (user.displayName?.trim() ?? '');

        if (_profileEmail.isEmpty) {
          _profileEmail = storedEmail is String
              ? storedEmail.trim()
              : (user.email?.trim() ?? '');
        }

        _dateOfBirth = parsedDateOfBirth;
        _hasSavedPhone = parsedPhoneNumber != null;
        _hasSavedDateOfBirth = parsedDateOfBirth != null;
        _isLoadingProfile = false;
      });
    } catch (error) {
      if (!mounted) return;

      setState(() {
        _isLoadingProfile = false;
      });

      _showMessage('Unable to load your profile information.', isError: true);
    }
  }

  /// Releases the form, the timers and the listeners.
  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _phoneController.dispose();
    _scrollController.dispose();
    appThemeModeNotifier.removeListener(_handleThemeModeChanged);
    _stopEmailChangeWatcher();
    super.dispose();
  }

  /// Checks for a verified email when the traveller returns, often straight
  /// from the mail app.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      unawaited(_checkPendingEmailChange());
      unawaited(_syncVerifiedEmail());
    }
  }

  /// Keeps the theme switch on this page in step with the app's theme.
  void _handleThemeModeChanged() {
    final mode = appThemeModeNotifier.value;
    if (!mounted || mode == _selectedThemeMode) return;

    setState(() {
      _selectedThemeMode = mode;
    });
  }

  /// One or two letters for the avatar, taken from the name or else from
  /// the email address.
  String get _profileInitials {
    final name = _fullName.trim();
    if (name.isNotEmpty) {
      final parts = name.split(_whitespacePattern);
      if (parts.length >= 2) {
        return '${parts.first[0]}${parts.last[0]}'.toUpperCase();
      }
      return parts.first.substring(0, 1).toUpperCase();
    }

    final email = _profileEmail.trim();
    if (email.isNotEmpty) {
      return email[0].toUpperCase();
    }

    return 'U';
  }

  /// How complete the profile is, with a quarter each for name, email, phone
  /// and date of birth. It counts what is stored, so it only changes once the
  /// form is saved.
  int get _profileCompletionPercent =>
      25 *
      ((_fullName.trim().isNotEmpty ? 1 : 0) +
          (_profileEmail.trim().isNotEmpty ? 1 : 0) +
          (_hasSavedPhone ? 1 : 0) +
          (_hasSavedDateOfBirth ? 1 : 0));

  /// Applies the chosen theme at once and remembers it for the next start.
  Future<void> _setThemeMode(ThemeMode mode) async {
    if (mode == _selectedThemeMode) return;

    setState(() {
      _selectedThemeMode = mode;
    });

    appThemeModeNotifier.value = mode;
    await saveThemeModePreference(mode);
  }

  /// Lets the traveller choose a date of birth, starting 18 years ago when
  /// none is set.
  Future<void> _pickDateOfBirth() async {
    if (_isSavingProfile) return;

    final now = DateTime.now();
    final defaultDate = DateTime(now.year - 18, now.month, now.day);

    final selectedDate = await showDialog<DateTime>(
      context: context,
      builder: (_) => DateOfBirthDialog(
        initial: _dateOfBirth ?? defaultDate,
        first: DateTime(1900),
        last: DateTime(now.year, now.month, now.day),
      ),
    );

    if (selectedDate == null || !mounted) return;

    setState(() {
      _dateOfBirth = DateTime(
        selectedDate.year,
        selectedDate.month,
        selectedDate.day,
      );
    });
  }

  /// The date of birth in the phone's date style, or a prompt to choose one.
  String _formattedDateOfBirth(BuildContext context) {
    final dateOfBirth = _dateOfBirth;

    if (dateOfBirth == null) {
      return 'Select your date of birth';
    }

    return MaterialLocalizations.of(context).formatShortDate(dateOfBirth);
  }

  /// Accepts an empty phone number, because it is optional, but not
  /// an invalid one.
  String? _validatePhoneNumber(PhoneNumber? phoneNumber) {
    final number = phoneNumber ?? _phoneController.value;

    if (number.nsn.trim().isEmpty) return null;

    return number.isValid() ? null : 'Enter a valid phone number.';
  }

  /// Returns to the chat page.
  void _goBack() => Navigator.pop(context);

  /// Saves the phone number and date of birth. The data is merged, so this
  /// also works for an account whose profile was never created, and other
  /// fields are kept.
  Future<void> _saveProfileDetails() async {
    if (_isSavingProfile) return;

    FocusScope.of(context, createDependency: false).unfocus();

    if (!(_profileFormKey.currentState?.validate() ?? false)) return;

    final user = FirebaseAuth.instance.currentUser;

    if (user == null) {
      _showMessage(
        'You must be logged in to update your profile.',
        isError: true,
      );
      return;
    }

    final phoneNumber = _phoneController.value;
    final internationalPhoneNumber = phoneNumber.nsn.trim().isEmpty
        ? ''
        : phoneNumber.international;

    setState(() {
      _isSavingProfile = true;
    });

    try {
      final updates = <String, dynamic>{
        'phoneNumber': internationalPhoneNumber,
        'updatedAt': FieldValue.serverTimestamp(),
      };

      final dateOfBirth = _dateOfBirth;

      if (dateOfBirth == null) {
        updates['dateOfBirth'] = FieldValue.delete();
      } else {
        updates['dateOfBirth'] = Timestamp.fromDate(
          DateTime.utc(dateOfBirth.year, dateOfBirth.month, dateOfBirth.day),
        );
      }

      await FirebaseFirestore.instance
          .collection('users')
          .doc(user.uid)
          .set(updates, SetOptions(merge: true));

      if (!mounted) return;

      setState(() {
        _isSavingProfile = false;
        _hasSavedPhone = internationalPhoneNumber.isNotEmpty;
        _hasSavedDateOfBirth = dateOfBirth != null;
      });

      _showMessage('Your profile was saved successfully.');
    } catch (error) {
      if (!mounted) return;

      setState(() {
        _isSavingProfile = false;
      });

      _showMessage('Unable to save your profile.', isError: true);
    }
  }

  /// Asks for a new email address and the current password, then sends a
  /// verification link to the new address.
  Future<void> _showChangeEmailDialog() async {
    if (_isSavingProfile) return;

    final user = FirebaseAuth.instance.currentUser;
    final currentEmail = user?.email?.trim();

    if (user == null || currentEmail == null || currentEmail.isEmpty) {
      _showMessage(
        'No email address is connected to this account.',
        isError: true,
      );
      return;
    }

    final formKey = GlobalKey<FormState>();

    String newEmail = '';
    String currentPassword = '';
    String? requestError;

    bool isSubmitting = false;

    await showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (dialogContext) {
        return StatefulBuilder(
          builder: (dialogContext, setDialogState) {
            /// Confirms the password and sends the verification link. The email
            /// only changes after the link is opened.
            Future<void> submitEmailChange() async {
              if (isSubmitting) return;

              if (!(formKey.currentState?.validate() ?? false)) return;

              final normalizedNewEmail = newEmail.trim().toLowerCase();

              if (normalizedNewEmail == currentEmail.toLowerCase()) {
                setDialogState(() {
                  requestError =
                      'Enter an email different from your current email.';
                });
                return;
              }

              setDialogState(() {
                isSubmitting = true;
                requestError = null;
              });

              try {
                final credential = EmailAuthProvider.credential(
                  email: currentEmail,
                  password: currentPassword,
                );

                await user.reauthenticateWithCredential(credential);
                await user.verifyBeforeUpdateEmail(normalizedNewEmail);

                _startEmailChangeWatcher(
                  newEmail: normalizedNewEmail,
                  currentPassword: currentPassword,
                );

                if (!dialogContext.mounted) return;

                Navigator.pop(dialogContext);

                if (!mounted) return;

                _showMessage(
                  'Verification sent to $normalizedNewEmail. Open the link to complete the email change.',
                );
              } on FirebaseAuthException catch (error) {
                if (!dialogContext.mounted) return;

                setDialogState(() {
                  isSubmitting = false;
                  requestError = _changeEmailErrorMessage(error);
                });
              } catch (_) {
                if (!dialogContext.mounted) return;

                setDialogState(() {
                  isSubmitting = false;
                  requestError = 'Something went wrong. Please try again.';
                });
              }
            }

            return TripDialog(
              photo: TripPhoto.lighthouse,
              icon: TripIcons.email,
              title: 'Change email',
              message:
                  'Enter your new email and current password. The email changes only after you verify the new address.',
              busy: isSubmitting,
              actionLabel: 'Send verification',
              onAction: submitEmailChange,
              child: Form(
                key: formKey,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    TripFieldGroup(
                      onPopup: true,
                      children: [
                        TripField(
                          label: 'Current email',
                          initialValue: currentEmail,
                          enabled: false,
                        ),
                        TripField(
                          label: 'New email',
                          hint: 'new@example.com',
                          enabled: !isSubmitting,
                          keyboardType: TextInputType.emailAddress,
                          textInputAction: TextInputAction.next,
                          autofillHints: const [AutofillHints.email],
                          onChanged: (value) => newEmail = value,
                          validator: (value) {
                            final email = value?.trim() ?? '';

                            if (email.isEmpty) {
                              return 'Enter your new email address.';
                            }

                            if (!emailPattern.hasMatch(email)) {
                              return 'Enter a valid email address.';
                            }

                            return null;
                          },
                        ),
                        TripField(
                          label: 'Current password',
                          password: true,
                          enabled: !isSubmitting,
                          textInputAction: TextInputAction.done,
                          autofillHints: const [AutofillHints.password],
                          onChanged: (value) => currentPassword = value,
                          onSubmitted: (_) => submitEmailChange(),
                          validator: (value) => value == null || value.isEmpty
                              ? 'Enter your current password.'
                              : null,
                        ),
                      ],
                    ),
                    if (requestError case final error?) ...[
                      const SizedBox(height: 12),
                      TripStatusLine(error),
                    ],
                  ],
                ),
              ),
            );
          },
        );
      },
    );
  }

  /// Turns a Firebase error during an email change into plain words.
  static String _changeEmailErrorMessage(FirebaseAuthException error) =>
      switch (error.code) {
        'invalid-email' => 'Enter a valid new email address.',
        'email-already-in-use' =>
          'This email is already connected to another account.',
        'wrong-password' ||
        'invalid-credential' => 'Your current password is incorrect.',
        'requires-recent-login' => 'Please log out, log in again, and retry.',
        'too-many-requests' =>
          'Too many attempts. Please wait and try again later.',
        'network-request-failed' =>
          'Check your internet connection and try again.',
        'operation-not-allowed' => 'Email changes are not currently available.',
        _ => 'Unable to change your email.',
      };

  /// Asks before sending a password reset link to the account's own address.
  Future<void> _showPasswordResetDialog() async {
    final email = FirebaseAuth.instance.currentUser?.email;

    if (email == null || email.isEmpty) {
      _showMessage(
        'No email address is connected to this account.',
        isError: true,
      );
      return;
    }

    final shouldSend = await showDialog<bool>(
      context: context,
      builder: (dialogContext) {
        final text = Theme.of(dialogContext).textTheme;
        return TripDialog(
          photo: TripPhoto.palms,
          icon: TripIcons.key,
          title: 'Reset password',
          message: 'A password reset link will be sent to:',
          actionLabel: 'Send reset link',
          onCancel: () => Navigator.pop(dialogContext, false),
          onAction: () => Navigator.pop(dialogContext, true),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              TripCard(
                color: TripColors.of(dialogContext).popupField,
                radius: AppRadii.fieldAll,
                padding: const EdgeInsets.symmetric(
                  horizontal: 18,
                  vertical: 20,
                ),
                child: Text(email, style: text.titleSmall),
              ),
              const SizedBox(height: 12),
              Text(
                'Check your inbox and spam folder after sending.',
                style: text.bodySmall,
              ),
            ],
          ),
        );
      },
    );

    if (shouldSend != true || !mounted) return;

    await _sendPasswordResetEmail(email);
  }

  /// Sends the reset link and says where to look for it.
  Future<void> _sendPasswordResetEmail(String email) async {
    if (_isSendingReset) return;

    setState(() => _isSendingReset = true);

    try {
      await FirebaseAuth.instance.sendPasswordResetEmail(email: email);

      if (!mounted) return;

      setState(() => _isSendingReset = false);

      _showMessage(
        'Password reset email sent to $email. Check your inbox and spam folder.',
      );
    } catch (error) {
      if (!mounted) return;

      setState(() => _isSendingReset = false);

      _showMessage(
        error is FirebaseAuthException
            ? _passwordResetErrorMessage(error)
            : 'Something went wrong. Please try again.',
        isError: true,
      );
    }
  }

  /// Turns a Firebase error during a password reset into plain words.
  static String _passwordResetErrorMessage(FirebaseAuthException error) =>
      switch (error.code) {
        'invalid-email' => 'The account email address is invalid.',
        'user-not-found' => 'No account was found for this email address.',
        'too-many-requests' =>
          'Too many requests. Please wait and try again later.',
        'network-request-failed' =>
          'Check your internet connection and try again.',
        'operation-not-allowed' => 'Password reset is not currently available.',
        _ => 'Unable to send the password reset email.',
      };

  /// Asks for confirmation, then signs out and returns to the welcome screen.
  Future<void> _showLogoutDialog() async {
    final shouldLogout = await confirmTripAction(
      context,
      photo: TripPhoto.lighthouse,
      icon: TripIcons.logout,
      title: 'Log out?',
      message: 'You will need to log in again to access your account.',
      actionLabel: 'Log out',
      danger: true,
    );

    if (!shouldLogout || !mounted) return;

    setState(() => _isSigningOut = true);

    try {
      await FirebaseAuth.instance.signOut();

      if (!mounted) return;

      AuthGate.resetNavigation(context);
    } catch (_) {
      if (!mounted) return;

      setState(() => _isSigningOut = false);

      _showMessage('Unable to log out. Please try again.', isError: true);
    }
  }

  /// Lets the traveller change their name and shows the new one at once.
  Future<void> _showChangeNameDialog() async {
    final name = await showDialog<String>(
      context: context,
      barrierDismissible: false,
      builder: (_) => ChangeNameDialog(currentName: _fullName),
    );
    if (name == null || !mounted) return;
    setState(() => _fullName = name);
    _showMessage('Your name was updated.');
  }

  /// Warns that deletion is permanent, asks for the password and signs out
  /// afterwards. A sign-out error is ignored, because the account no longer
  /// exists and has no session left to keep.
  Future<void> _showDeleteAccountDialog() async {
    final confirmed = await confirmTripAction(
      context,
      photo: TripPhoto.sigiriya,
      icon: TripIcons.delete,
      title: 'Delete account?',
      message:
          'Your account, profile, chats and travel preferences will be '
          'permanently deleted. This cannot be undone.',
      actionLabel: 'Continue',
      danger: true,
    );

    if (!confirmed || !mounted) return;

    final deleted = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => const DeleteAccountDialog(),
    );

    if (deleted != true || !mounted) return;

    _stopEmailChangeWatcher();
    try {
      await FirebaseAuth.instance.signOut();
    } catch (_) {}

    if (mounted) AuthGate.resetNavigation(context);
  }

  /// Shows a short success or error message.
  void _showMessage(String message, {bool isError = false}) => showTripMessage(
    context,
    message,
    status: isError ? AppStatus.error : AppStatus.success,
  );

  /// Builds the page with the header, the personal details, the account actions
  /// and the theme choice.
  @override
  Widget build(BuildContext context) {
    final top = MediaQuery.paddingOf(context).top;
    final signedIn = FirebaseAuth.instance.currentUser != null;
    final accountEmail = _profileEmail.isNotEmpty
        ? _profileEmail
        : FirebaseAuth.instance.currentUser?.email ?? 'No email available';

    return Scaffold(
      body: AnnotatedRegion<SystemUiOverlayStyle>(
        value: AppTheme.overlayStyle(context),
        child: Stack(
          children: [
            SingleChildScrollView(
              controller: _scrollController,
              keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
              padding: EdgeInsets.only(
                bottom: 32 + MediaQuery.paddingOf(context).bottom,
              ),
              child: Column(
                children: [
                  ProfileHeaderArt(
                    uid: FirebaseAuth.instance.currentUser?.uid,
                    initials: _profileInitials,
                    loading: _isLoadingProfile,
                    completion: _profileCompletionPercent / 100,
                  ),
                  ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 560),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Padding(
                          padding: const EdgeInsets.fromLTRB(20, 14, 20, 0),
                          child: _ProfileSummary(
                            loading: _isLoadingProfile,
                            name: _fullName.isNotEmpty
                                ? _fullName
                                : 'Your profile',
                            email: accountEmail,
                            completionPercent: _profileCompletionPercent,
                            detailsAdded:
                                (_hasSavedPhone ? 1 : 0) +
                                (_hasSavedDateOfBirth ? 1 : 0),
                            detailsTotal: 2,
                          ),
                        ),
                        if (!_isLoadingProfile)
                          Padding(
                            padding: const EdgeInsets.fromLTRB(20, 18, 20, 0),
                            child: ProfilePreferenceChips(
                              labels: _preferenceLabels,
                              avoided: _avoidedLabels,
                              onTap: signedIn ? _openTravelPreferences : null,
                            ),
                          ),
                        _buildRecentTrips(),
                        Padding(
                          padding: const EdgeInsets.fromLTRB(20, 36, 20, 0),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [
                              const _ProfileSectionLabel(
                                'Personal details',
                                subtitle: 'Add your phone number and birthday.',
                              ),
                              const SizedBox(height: 14),
                              if (_isLoadingProfile)
                                const _ProfileDetailsSkeleton()
                              else
                                _buildDetails(context),
                              const SizedBox(height: 36),
                              ProfileTravelCard(
                                onTap: signedIn ? _openTravelPreferences : null,
                              ),
                              const SizedBox(height: 36),
                              const _ProfileSectionLabel('Account'),
                              const SizedBox(height: 12),
                              _buildAccount(),
                              const SizedBox(height: 36),
                              const _ProfileSectionLabel(
                                'App theme',
                                subtitle:
                                    'Use your device setting or choose a mode.',
                              ),
                              const SizedBox(height: 12),
                              ProfileThemeChoice(
                                selected: _selectedThemeMode,
                                onSelected: _setThemeMode,
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
            _ProfileBar(
              controller: _scrollController,
              top: top,
              onBack: _goBack,
              signingOut: _isSigningOut,
              onLogout: !_isSigningOut && !_isSendingReset
                  ? _showLogoutDialog
                  : null,
            ),
          ],
        ),
      ),
    );
  }

  /// Builds the three latest chats, or nothing before the first one.
  Widget _buildRecentTrips() => StreamBuilder<List<StoredConversationSummary>>(
    stream: _recentChats,
    builder: (context, snapshot) {
      final chats = [...?snapshot.data?.where((chat) => chat.lastSequence >= 0)]
        ..sort((a, b) => b.updatedAt.compareTo(a.updatedAt));
      if (chats.isEmpty) return const SizedBox.shrink();
      return Padding(
        padding: const EdgeInsets.only(top: 36),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Padding(
              padding: EdgeInsets.symmetric(horizontal: 20),
              child: _ProfileSectionLabel(
                'Recent trips',
                subtitle: 'Pick up a plan where you left off',
              ),
            ),
            const SizedBox(height: 14),
            ProfileRecentTrips(
              chats: chats.take(3).toList(),
              onOpen: (id) => Navigator.pop(context, id),
            ),
          ],
        ),
      );
    },
  );

  /// Builds the form for the phone number and the date of birth.
  Widget _buildDetails(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final colors = TripColors.of(context);
    final date = _formattedDateOfBirth(context);

    return Form(
      key: _profileFormKey,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          TripFieldGroup(
            children: [
              PhoneNumberField(
                controller: _phoneController,
                enabled: !_isSavingProfile,
                validator: _validatePhoneNumber,
                onProblem: (problem) => setState(() => _phoneProblem = problem),
              ),
              Semantics(
                button: true,
                enabled: !_isSavingProfile,
                label: 'Date of birth',
                value: date,
                onTap: _isSavingProfile ? null : _pickDateOfBirth,
                excludeSemantics: true,
                child: InkWell(
                  onTap: _isSavingProfile ? null : _pickDateOfBirth,
                  borderRadius: AppRadii.fieldAll,
                  child: Padding(
                    padding: const EdgeInsets.fromLTRB(18, 11, 18, 13),
                    child: Row(
                      children: [
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text('Date of birth', style: text.labelSmall),
                              const SizedBox(height: 2),
                              Text(
                                date,
                                style: text.bodyLarge?.copyWith(
                                  color: _dateOfBirth == null
                                      ? colors.secondaryText
                                      : null,
                                ),
                              ),
                            ],
                          ),
                        ),
                        const _ProfileChevron(),
                      ],
                    ),
                  ),
                ),
              ),
            ],
          ),
          if (_phoneProblem case final problem?) ...[
            const SizedBox(height: 10),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 6),
              child: TripStatusLine(problem),
            ),
          ],
          const SizedBox(height: 14),
          FilledButton.icon(
            onPressed: _isSavingProfile ? null : _saveProfileDetails,
            icon: _isSavingProfile ? const TripSpinner() : null,
            label: Text(
              _isSavingProfile ? 'Saving profile...' : 'Save changes',
            ),
          ),
        ],
      ),
    );
  }

  /// Builds the list with the name, email, password and delete actions.
  Widget _buildAccount() {
    final free = !_isSavingProfile && !_isSendingReset && !_isSigningOut;
    final rows = [
      _ProfileActionRow(
        icon: TripIcons.name,
        title: 'Change name',
        enabled: !_isLoadingProfile && !_isSavingProfile && !_isSigningOut,
        onTap: _showChangeNameDialog,
      ),
      _ProfileActionRow(
        icon: TripIcons.email,
        title: 'Change email',
        enabled: free,
        onTap: _showChangeEmailDialog,
      ),
      _ProfileActionRow(
        icon: TripIcons.key,
        title: 'Reset password',
        enabled: !_isSendingReset && !_isSigningOut,
        isLoading: _isSendingReset,
        onTap: _showPasswordResetDialog,
      ),
      _ProfileActionRow(
        icon: TripIcons.delete,
        title: 'Delete account',
        enabled: free,
        destructive: true,
        onTap: _showDeleteAccountDialog,
      ),
    ];
    return TripCard(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Column(
        children: [
          for (final (index, row) in rows.indexed) ...[
            if (index > 0) const Divider(indent: 53, endIndent: 18),
            row,
          ],
        ],
      ),
    );
  }
}

/// The page title with the back and log out buttons. It lies on the photo and
/// gets a blurred background once the page is scrolled.
class _ProfileBar extends StatelessWidget {
  const _ProfileBar({
    required this.controller,
    required this.top,
    required this.onBack,
    required this.signingOut,
    required this.onLogout,
  });

  final ScrollController controller;
  final double top;
  final VoidCallback onBack;
  final bool signingOut;
  final VoidCallback? onLogout;

  /// Builds the bar and redraws it as the page scrolls.
  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: controller,
    builder: (context, _) {
      final scrolled = controller.hasClients && controller.offset > 120;
      final style = scrolled ? TripCircleStyle.surface : TripCircleStyle.glass;
      final bar = Padding(
        padding: EdgeInsets.fromLTRB(14, top + 10, 14, 8),
        child: Row(
          children: [
            TripCircleButton(
              icon: TripIcons.back,
              tooltip: 'Back',
              style: style,
              onPressed: onBack,
            ),
            Expanded(
              child: Semantics(
                header: true,
                child: Text(
                  'Profile',
                  textAlign: TextAlign.center,
                  style: Theme.of(context).textTheme.titleMedium,
                ),
              ),
            ),
            TripCircleButton(
              icon: TripIcons.logout,
              tooltip: 'Log out',
              style: style,
              onPressed: onLogout,
              child: signingOut ? const TripSpinner() : null,
            ),
          ],
        ),
      );
      if (!scrolled) return bar;
      return ClipRect(
        child: BackdropFilter(
          filter: ImageFilter.blur(sigmaX: 18, sigmaY: 18),
          child: ColoredBox(
            color: TripColors.of(context).background.withValues(alpha: .84),
            child: bar,
          ),
        ),
      );
    },
  );
}

class _ProfileSectionLabel extends StatelessWidget {
  const _ProfileSectionLabel(this.title, {this.subtitle});

  final String title;
  final String? subtitle;

  /// Builds a section title, slightly further in than the cards below it.
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(horizontal: 4),
    child: TripSectionTitle(title, subtitle: subtitle),
  );
}

class _ProfileChevron extends StatelessWidget {
  const _ProfileChevron();

  /// Builds the arrow that marks a row which opens something.
  @override
  Widget build(BuildContext context) => Icon(
    TripIcons.chevronRight,
    size: 17,
    color: TripColors.of(context).secondaryText,
  );
}

class _ProfileSummary extends StatelessWidget {
  const _ProfileSummary({
    required this.loading,
    required this.name,
    required this.email,
    required this.completionPercent,
    required this.detailsAdded,
    required this.detailsTotal,
  });

  final bool loading;
  final String name;
  final String email;
  final int completionPercent;
  final int detailsAdded;
  final int detailsTotal;

  /// Shows the name, email and profile progress, or placeholders
  /// while they load.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;

    if (loading) {
      return Semantics(
        liveRegion: true,
        label: 'Loading profile',
        excludeSemantics: true,
        child: const Column(
          children: [
            SizedBox(height: 6),
            TripBone(width: 190, height: 26),
            SizedBox(height: 12),
            TripBone(width: 236, height: 14),
          ],
        ),
      );
    }

    return Column(
      children: [
        Text(
          name,
          maxLines: 2,
          overflow: TextOverflow.ellipsis,
          textAlign: TextAlign.center,
          style: text.headlineMedium?.copyWith(fontSize: 26),
        ),
        const SizedBox(height: 5),
        Text(
          'Traveller profile | $email',
          maxLines: 2,
          overflow: TextOverflow.ellipsis,
          textAlign: TextAlign.center,
          style: text.bodySmall?.copyWith(fontSize: 14.5),
        ),
        const SizedBox(height: 3),
        Wrap(
          alignment: WrapAlignment.center,
          children: [
            Text('$completionPercent% Complete', style: text.bodySmall),
            Text(' · ', style: text.bodySmall),
            Text(
              '$detailsAdded of $detailsTotal Details added',
              style: text.bodySmall,
            ),
          ],
        ),
      ],
    );
  }
}

class _ProfileActionRow extends StatelessWidget {
  const _ProfileActionRow({
    required this.icon,
    required this.title,
    required this.enabled,
    required this.onTap,
    this.isLoading = false,
    this.destructive = false,
  });

  final IconData icon;
  final String title;
  final bool enabled;
  final bool isLoading;
  final bool destructive;
  final VoidCallback onTap;

  /// Builds one account action. It is a single button for screen readers and
  /// shows progress while its request runs.
  @override
  Widget build(BuildContext context) => Semantics(
    button: true,
    enabled: enabled,
    label: title,
    onTap: enabled ? onTap : null,
    excludeSemantics: true,
    child: Opacity(
      opacity: enabled || isLoading ? 1 : 0.55,
      child: InkWell(
        onTap: enabled ? onTap : null,
        child: ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 57),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 19),
            child: Row(
              children: [
                Icon(
                  icon,
                  size: 20,
                  color: destructive ? AppColors.error : null,
                ),
                const SizedBox(width: 14),
                Expanded(
                  child: Text(
                    title,
                    style: Theme.of(context).textTheme.bodyLarge?.copyWith(
                      fontWeight: FontWeight.w500,
                    ),
                  ),
                ),
                isLoading ? const TripSpinner() : const _ProfileChevron(),
              ],
            ),
          ),
        ),
      ),
    ),
  );
}

class _ProfileDetailsSkeleton extends StatelessWidget {
  const _ProfileDetailsSkeleton();

  /// Shows placeholder lines while the personal details load.
  @override
  Widget build(BuildContext context) => const TripCard(
    radius: AppRadii.fieldAll,
    padding: EdgeInsets.fromLTRB(18, 24, 18, 24),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        TripBone(width: 170, height: 15),
        SizedBox(height: 46),
        TripBone(width: 130, height: 15),
      ],
    ),
  );
}
