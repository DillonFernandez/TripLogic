// Shows the traveller's profile, settings and account actions.

import 'dart:async';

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
import 'package:trip_logic/widgets/auth_shell.dart' show emailPattern;
import 'package:trip_logic/widgets/change_name_dialog.dart';
import 'package:trip_logic/widgets/delete_account_dialog.dart';
import 'package:trip_logic/widgets/profile_header.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

const _profileDialogShape = RoundedRectangleBorder(
  borderRadius: AppRadii.extraLargeAll,
);

const _profileFieldBorder = OutlineInputBorder(
  borderRadius: AppRadii.mediumAll,
  borderSide: BorderSide.none,
);

/// Theme for the phone field and the country search page it opens. The search
/// box there only takes its look from the theme, so it gets a compact, pill
/// shaped field with body sized text.
ThemeData _phoneFieldTheme(ThemeData theme) {
  const searchBorder = OutlineInputBorder(
    borderRadius: AppRadii.pillAll,
    borderSide: BorderSide.none,
  );
  return theme.copyWith(
    textTheme: theme.textTheme.copyWith(titleLarge: theme.textTheme.bodyLarge),
    inputDecorationTheme: theme.inputDecorationTheme.copyWith(
      isDense: true,
      contentPadding: const EdgeInsets.symmetric(horizontal: 18, vertical: 12),
      border: searchBorder,
      enabledBorder: searchBorder,
      focusedBorder: searchBorder,
      disabledBorder: searchBorder,
    ),
  );
}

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
                : const Scaffold(
                    body: Center(
                      child: Text('Sign in to view travel preferences.'),
                    ),
                  ),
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
        _showMessage(
          'Unable to finish changing your email.',
          isError: true,
        );
      }
    } on FirebaseException catch (error) {
      if (error.code == 'unavailable') return;

      _stopEmailChangeWatcher();

      if (mounted) {
        _showMessage(
          'Unable to update your profile.',
          isError: true,
        );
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

      _showMessage(
        'Unable to load your profile information.',
        isError: true,
      );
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

    final selectedDate = await showDatePicker(
      context: context,
      initialDate: _dateOfBirth ?? defaultDate,
      firstDate: DateTime(1900),
      lastDate: DateTime(now.year, now.month, now.day),
      initialDatePickerMode: DatePickerMode.year,
      helpText: 'Select date of birth',
      cancelText: 'Cancel',
      confirmText: 'Select',
      builder: (pickerContext, child) {
        final pickerTheme = Theme.of(pickerContext);
        final pickerColorScheme = pickerTheme.colorScheme;

        return Theme(
          data: pickerTheme.copyWith(
            datePickerTheme: pickerTheme.datePickerTheme.copyWith(
              backgroundColor: AppTheme.card(pickerColorScheme),
              surfaceTintColor: AppColors.transparent,
              todayBorder: BorderSide.none,
              shape: _profileDialogShape,
            ),
          ),
          child: child!,
        );
      },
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

    return MaterialLocalizations.of(context).formatMediumDate(dateOfBirth);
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

      _showMessage(
        'Unable to save your profile.',
        isError: true,
      );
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
    bool showPassword = false;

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

            final theme = Theme.of(dialogContext);
            final colorScheme = theme.colorScheme;

            return AlertDialog(
              scrollable: true,
              shape: _profileDialogShape,
              titlePadding: const EdgeInsets.fromLTRB(24, 24, 24, 0),
              contentPadding: const EdgeInsets.fromLTRB(24, 18, 24, 8),
              actionsPadding: const EdgeInsets.fromLTRB(18, 8, 18, 18),
              title: const TripDialogHeader(
                icon: Icons.alternate_email_rounded,
                title: 'Change email',
              ),
              content: Form(
                key: formKey,
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Enter your new email and current password. The email changes only after you verify the new address.',
                      style: theme.textTheme.bodyMedium?.copyWith(height: 1.45),
                    ),
                    const SizedBox(height: 20),
                    TextFormField(
                      initialValue: currentEmail,
                      enabled: false,
                      decoration: InputDecoration(
                        labelText: 'Current email',
                        prefixIcon: const Icon(Icons.mail_outline_rounded),
                        filled: true,
                        fillColor: AppTheme.inputFill(colorScheme),
                        border: _profileFieldBorder,
                        disabledBorder: _profileFieldBorder,
                      ),
                    ),
                    const SizedBox(height: 14),
                    TextFormField(
                      enabled: !isSubmitting,
                      autofocus: true,
                      keyboardType: TextInputType.emailAddress,
                      textInputAction: TextInputAction.next,
                      autocorrect: false,
                      enableSuggestions: false,
                      autofillHints: const [AutofillHints.email],
                      onChanged: (value) {
                        newEmail = value;
                      },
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
                      decoration: InputDecoration(
                        labelText: 'New email',
                        hintText: 'new@example.com',
                        prefixIcon: const Icon(
                          Icons.mark_email_unread_outlined,
                        ),
                        filled: true,
                        fillColor: AppTheme.inputFill(colorScheme),
                        border: _profileFieldBorder,
                      ),
                    ),
                    const SizedBox(height: 14),
                    TextFormField(
                      enabled: !isSubmitting,
                      obscureText: !showPassword,
                      textInputAction: TextInputAction.done,
                      autofillHints: const [AutofillHints.password],
                      onChanged: (value) {
                        currentPassword = value;
                      },
                      onFieldSubmitted: (_) {
                        submitEmailChange();
                      },
                      validator: (value) {
                        if (value == null || value.isEmpty) {
                          return 'Enter your current password.';
                        }

                        return null;
                      },
                      decoration: InputDecoration(
                        labelText: 'Current password',
                        prefixIcon: const Icon(Icons.lock_outline_rounded),
                        suffixIcon: IconButton(
                          tooltip: showPassword
                              ? 'Hide password'
                              : 'Show password',
                          onPressed: isSubmitting
                              ? null
                              : () {
                                  setDialogState(() {
                                    showPassword = !showPassword;
                                  });
                                },
                          icon: Icon(
                            showPassword
                                ? Icons.visibility_outlined
                                : Icons.visibility_off_outlined,
                          ),
                        ),
                        filled: true,
                        fillColor: AppTheme.inputFill(colorScheme),
                        border: _profileFieldBorder,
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
                  onPressed: isSubmitting
                      ? null
                      : () => Navigator.pop(dialogContext),
                  child: const Text('Cancel'),
                ),
                FilledButton(
                  onPressed: isSubmitting ? null : submitEmailChange,
                  child: isSubmitting
                      ? SizedBox.square(
                          dimension: 19,
                          child: CircularProgressIndicator(
                            strokeWidth: 2.3,
                            color: colorScheme.onSurfaceVariant,
                          ),
                        )
                      : const Text('Send verification'),
                ),
              ],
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
        final theme = Theme.of(dialogContext);
        final colorScheme = theme.colorScheme;

        return AlertDialog(
          scrollable: true,
          shape: _profileDialogShape,
          titlePadding: const EdgeInsets.fromLTRB(24, 24, 24, 0),
          contentPadding: const EdgeInsets.fromLTRB(24, 18, 24, 8),
          actionsPadding: const EdgeInsets.fromLTRB(18, 8, 18, 18),
          title: const TripDialogHeader(
            icon: Icons.lock_reset_rounded,
            title: 'Reset password',
          ),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'A password reset link will be sent to:',
                style: theme.textTheme.bodyMedium?.copyWith(height: 1.45),
              ),
              const SizedBox(height: 20),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.symmetric(
                  horizontal: 14,
                  vertical: 13,
                ),
                decoration: BoxDecoration(
                  color: colorScheme.surfaceContainerLow,
                  borderRadius: const BorderRadius.all(Radius.circular(16)),
                ),
                child: Row(
                  children: [
                    Icon(
                      Icons.mail_outline_rounded,
                      size: 20,
                      color: AppTheme.brandText(colorScheme),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        email,
                        style: theme.textTheme.bodyMedium?.copyWith(
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 12),
              Text(
                'Check your inbox and spam folder after sending.',
                style: theme.textTheme.bodySmall,
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialogContext, false),
              child: const Text('Cancel'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(dialogContext, true),
              child: const Text('Send reset link'),
            ),
          ],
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
    final shouldLogout = await showDialog<bool>(
      context: context,
      builder: (dialogContext) {
        final theme = Theme.of(dialogContext);

        return AlertDialog(
          scrollable: true,
          shape: _profileDialogShape,
          titlePadding: const EdgeInsets.fromLTRB(24, 24, 24, 0),
          contentPadding: const EdgeInsets.fromLTRB(24, 18, 24, 8),
          actionsPadding: const EdgeInsets.fromLTRB(18, 8, 18, 18),
          title: TripDialogHeader(
            icon: Icons.logout_rounded,
            title: 'Log out?',
            accentColor: theme.colorScheme.error,
          ),
          content: Text(
            'You will need to log in again to access your account.',
            style: theme.textTheme.bodyMedium?.copyWith(height: 1.45),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialogContext, false),
              child: const Text('Cancel'),
            ),
            FilledButton(
              style: FilledButton.styleFrom(
                backgroundColor: theme.colorScheme.error,
                foregroundColor: theme.colorScheme.onError,
              ),
              onPressed: () => Navigator.pop(dialogContext, true),
              child: const Text('Log out'),
            ),
          ],
        );
      },
    );

    if (shouldLogout != true || !mounted) return;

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
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) {
        final colors = Theme.of(dialogContext).colorScheme;

        return AlertDialog(
          scrollable: true,
          shape: _profileDialogShape,
          title: TripDialogHeader(
            icon: Icons.delete_forever_rounded,
            title: 'Delete account?',
            accentColor: colors.error,
          ),
          content: const Text(
            'Your account, profile, chats and travel preferences will be '
            'permanently deleted. This cannot be undone.',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialogContext, false),
              child: const Text('Cancel'),
            ),
            FilledButton(
              style: FilledButton.styleFrom(
                backgroundColor: colors.error,
                foregroundColor: colors.onError,
              ),
              onPressed: () => Navigator.pop(dialogContext, true),
              child: const Text('Continue'),
            ),
          ],
        );
      },
    );

    if (confirmed != true || !mounted) return;

    final deleted = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => const DeleteAccountDialog(),
    );

    if (deleted != true || !mounted) return;

    _stopEmailChangeWatcher();
    try {
      await FirebaseAuth.instance.signOut();
    } catch (_) {
    }

    if (mounted) AuthGate.resetNavigation(context);
  }

  /// Shows a short success or error message.
  void _showMessage(String message, {bool isError = false}) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(
        tripStatusSnackBar(
          context,
          message: message,
          status: isError ? AppStatus.error : AppStatus.success,
          icon: isError
              ? Icons.error_outline_rounded
              : Icons.mark_email_read_rounded,
        ),
      );
  }

  /// Builds the page with the header, the personal details, the account actions
  /// and the theme choice.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;
    final accountEmail = _profileEmail.isNotEmpty
        ? _profileEmail
        : FirebaseAuth.instance.currentUser?.email ?? 'No email available';
    final profileCompletionPercent = _profileCompletionPercent;
    final screenWidth = MediaQuery.sizeOf(context).width;
    final horizontalPadding = screenWidth < 360 ? 16.0 : 20.0;
    final formattedDateOfBirth = _formattedDateOfBirth(context);

    return Scaffold(
      backgroundColor: colorScheme.surface,
      body: CustomScrollView(
        controller: _scrollController,
        keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
        slivers: [
          SliverAppBar(
            pinned: true,
            toolbarHeight: 64,
            expandedHeight: 320,
            automaticallyImplyLeading: false,
            backgroundColor: colorScheme.primary,
            foregroundColor: colorScheme.onPrimary,
            systemOverlayStyle: SystemUiOverlayStyle.light.copyWith(
              statusBarColor: AppColors.transparent,
            ),
            flexibleSpace: FlexibleSpaceBar(
              collapseMode: CollapseMode.pin,
              background: ProfileHeaderArt(
                uid: FirebaseAuth.instance.currentUser?.uid,
                initials: _profileInitials,
                loading: _isLoadingProfile,
              ),
            ),
            surfaceTintColor: AppColors.transparent,
            elevation: 0,
            scrolledUnderElevation: 0,
            centerTitle: true,
            leadingWidth: 72,
            leading: Padding(
              padding: const EdgeInsets.only(left: 16),
              child: Align(
                alignment: Alignment.centerLeft,
                child: _ProfileBackButton(onPressed: _goBack),
              ),
            ),
            title: Text(
              'Profile',
              style: theme.textTheme.titleLarge?.copyWith(
                color: colorScheme.onPrimary,
              ),
            ),
            actions: [
              Padding(
                padding: const EdgeInsets.only(right: 16),
                child: _ProfileLogoutButton(
                  busy: _isSigningOut,
                  onPressed: !_isSigningOut && !_isSendingReset
                      ? _showLogoutDialog
                      : null,
                ),
              ),
            ],
          ),
          SliverToBoxAdapter(
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 520),
                child: _ProfileSafePadding(
                  padding: EdgeInsets.fromLTRB(
                    horizontalPadding,
                    8,
                    horizontalPadding,
                    32,
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      _ProfileSummary(
                        loading: _isLoadingProfile,
                        name: _fullName.isNotEmpty ? _fullName : 'Your profile',
                        email: accountEmail,
                        completionPercent: profileCompletionPercent,
                        detailsAdded:
                            (_hasSavedPhone ? 1 : 0) +
                            (_hasSavedDateOfBirth ? 1 : 0),
                        detailsTotal: 2,
                      ),
                      const SizedBox(height: 14),
                      Center(
                        child: ProfilePreferenceChips(
                          labels: _preferenceLabels,
                          avoided: _avoidedLabels,
                          onTap: FirebaseAuth.instance.currentUser != null
                              ? _openTravelPreferences
                              : null,
                        ),
                      ),
                      StreamBuilder<List<StoredConversationSummary>>(
                        stream: _recentChats,
                        builder: (context, snapshot) {
                          final chats = [
                            ...?snapshot.data?.where(
                              (chat) => chat.lastSequence >= 0,
                            ),
                          ]..sort((a, b) => b.updatedAt.compareTo(a.updatedAt));
                          if (chats.isEmpty) return const SizedBox.shrink();
                          return Padding(
                            padding: const EdgeInsets.only(top: 26),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                const _ProfileSectionLabel(
                                  'Recent trips',
                                  subtitle: 'Pick up a plan where you left off',
                                ),
                                const SizedBox(height: 10),
                                ProfileRecentTrips(
                                  chats: chats.take(3).toList(),
                                  onOpen: (id) => Navigator.pop(context, id),
                                ),
                              ],
                            ),
                          );
                        },
                      ),
                      const SizedBox(height: 24),
                      const _ProfileSectionLabel(
                        'Personal details',
                        subtitle: 'Add your phone number and birthday.',
                      ),
                      const SizedBox(height: 14),
                      if (_isLoadingProfile)
                        _ProfileSectionCard(
                          child: _ProfileDetailsSkeleton(
                            colorScheme: colorScheme,
                          ),
                        )
                      else
                        Form(
                          key: _profileFormKey,
                          child: Column(
                            children: [
                              _ProfileSectionCard(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 16,
                                  vertical: 6,
                                ),
                                child: Column(
                                  children: [
                                    Padding(
                                      padding: const EdgeInsets.only(top: 10),
                                      child: Row(
                                        crossAxisAlignment:
                                            CrossAxisAlignment.start,
                                        children: [
                                          const Padding(
                                            padding: EdgeInsets.only(top: 29),
                                            child: _ProfileLeadingIcon(
                                              icon: Icons.phone_outlined,
                                            ),
                                          ),
                                          const SizedBox(width: 12),
                                          Expanded(
                                            child: Column(
                                              crossAxisAlignment:
                                                  CrossAxisAlignment.start,
                                              children: [
                                                Text(
                                                  'Phone number',
                                                  style: theme
                                                      .textTheme
                                                      .bodySmall,
                                                ),
                                                const SizedBox(height: 6),
                                                Theme(
                                                  data: _phoneFieldTheme(theme),
                                                  child: PhoneFormField(
                                                    controller: _phoneController,
                                                    enabled: !_isSavingProfile,
                                                    autofillHints: const [
                                                      AutofillHints
                                                          .telephoneNumber,
                                                    ],
                                                    shouldLimitLengthByCountry:
                                                        true,
                                                    countryButtonStyle:
                                                        CountryButtonStyle(
                                                          padding:
                                                              const EdgeInsets.only(
                                                                left: 12,
                                                                right: 4,
                                                              ),
                                                          borderRadius:
                                                              AppRadii.smallAll,
                                                          textStyle: theme
                                                              .textTheme
                                                              .bodyLarge,
                                                        ),
                                                    style: theme
                                                        .textTheme
                                                        .bodyLarge,
                                                    decoration: InputDecoration(
                                                      hintText:
                                                          'Add phone number',
                                                      contentPadding:
                                                          const EdgeInsets.fromLTRB(
                                                            4,
                                                            16,
                                                            16,
                                                            16,
                                                          ),
                                                      border: _profileFieldBorder,
                                                      enabledBorder:
                                                          _profileFieldBorder,
                                                      disabledBorder:
                                                          _profileFieldBorder,
                                                      focusedBorder:
                                                          OutlineInputBorder(
                                                            borderRadius:
                                                                AppRadii
                                                                    .mediumAll,
                                                            borderSide: BorderSide(
                                                              color:
                                                                  AppTheme.brandText(
                                                                    colorScheme,
                                                                  ),
                                                              width: 1.4,
                                                            ),
                                                          ),
                                                      errorBorder:
                                                          OutlineInputBorder(
                                                            borderRadius:
                                                                AppRadii
                                                                    .mediumAll,
                                                            borderSide: BorderSide(
                                                              color: colorScheme
                                                                  .error,
                                                              width: 1.2,
                                                            ),
                                                          ),
                                                      focusedErrorBorder:
                                                          OutlineInputBorder(
                                                            borderRadius:
                                                                AppRadii
                                                                    .mediumAll,
                                                            borderSide: BorderSide(
                                                              color: colorScheme
                                                                  .error,
                                                              width: 1.6,
                                                            ),
                                                          ),
                                                    ),
                                                    validator:
                                                        _validatePhoneNumber,
                                                  ),
                                                ),
                                              ],
                                            ),
                                          ),
                                        ],
                                      ),
                                    ),
                                    const SizedBox(height: 10),
                                    const Divider(indent: 52, endIndent: 0),
                                    Semantics(
                                      button: true,
                                      enabled: !_isSavingProfile,
                                      label: 'Date of birth',
                                      value: formattedDateOfBirth,
                                      excludeSemantics: true,
                                      child: InkWell(
                                        onTap: _isSavingProfile
                                            ? null
                                            : _pickDateOfBirth,
                                        borderRadius: AppRadii.mediumAll,
                                        child: Padding(
                                          padding: const EdgeInsets.symmetric(
                                            vertical: 14,
                                          ),
                                          child: Row(
                                            children: [
                                              const _ProfileLeadingIcon(
                                                icon: Icons
                                                    .calendar_today_outlined,
                                              ),
                                              const SizedBox(width: 12),
                                              Expanded(
                                                child: Column(
                                                  crossAxisAlignment:
                                                      CrossAxisAlignment.start,
                                                  children: [
                                                    Text(
                                                      'Date of birth',
                                                      style: theme
                                                          .textTheme
                                                          .bodySmall,
                                                    ),
                                                    const SizedBox(height: 3),
                                                    Text(
                                                      formattedDateOfBirth,
                                                      style: theme
                                                          .textTheme
                                                          .bodyLarge
                                                          ?.copyWith(
                                                            color:
                                                                _dateOfBirth ==
                                                                    null
                                                                ? colorScheme
                                                                      .onSurfaceVariant
                                                                : colorScheme
                                                                      .onSurface,
                                                            fontWeight:
                                                                FontWeight.w700,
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
                              ),
                              const SizedBox(height: 14),
                              FilledButton.icon(
                                onPressed: _isSavingProfile
                                    ? null
                                    : _saveProfileDetails,
                                icon: _isSavingProfile
                                    ? SizedBox.square(
                                        dimension: 20,
                                        child: CircularProgressIndicator(
                                          strokeWidth: 2.3,
                                          color: colorScheme.onSurfaceVariant,
                                        ),
                                      )
                                    : const Icon(Icons.check_rounded),
                                label: Text(
                                  _isSavingProfile
                                      ? 'Saving profile...'
                                      : 'Save changes',
                                ),
                                style: FilledButton.styleFrom(
                                  minimumSize: const Size.fromHeight(52),
                                ),
                              ),
                            ],
                          ),
                        ),
                      const SizedBox(height: 20),
                      IntrinsicHeight(
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            Expanded(
                              child: _ProfileTravelCard(
                                enabled:
                                    FirebaseAuth.instance.currentUser != null,
                                onTap: _openTravelPreferences,
                              ),
                            ),
                            const SizedBox(width: 12),
                            Expanded(
                              child: _ProfileAccountCard(
                                nameEnabled:
                                    !_isLoadingProfile &&
                                    !_isSavingProfile &&
                                    !_isSigningOut,
                                onChangeName: _showChangeNameDialog,
                                emailEnabled:
                                    !_isSavingProfile &&
                                    !_isSendingReset &&
                                    !_isSigningOut,
                                resetEnabled:
                                    !_isSendingReset && !_isSigningOut,
                                resetLoading: _isSendingReset,
                                onChangeEmail: _showChangeEmailDialog,
                                onResetPassword: _showPasswordResetDialog,
                                deleteEnabled:
                                    !_isSavingProfile &&
                                    !_isSendingReset &&
                                    !_isSigningOut,
                                onDeleteAccount: _showDeleteAccountDialog,
                              ),
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(height: 28),
                      const _ProfileSectionLabel('Appearance'),
                      const SizedBox(height: 12),
                      _ProfileSectionCard(
                        padding: const EdgeInsets.all(16),
                        child: Column(
                          children: [
                            const Row(
                              children: [
                                _ProfileLeadingIcon(
                                  icon: Icons.palette_outlined,
                                ),
                                SizedBox(width: 12),
                                Expanded(
                                  child: _ProfileSettingSummary(
                                    title: 'App theme',
                                    subtitle:
                                        'Use your device setting or choose a mode.',
                                  ),
                                ),
                              ],
                            ),
                            const SizedBox(height: 16),
                            _ThemeModePillSelector(
                              selectedMode: _selectedThemeMode,
                              onSelected: _setThemeMode,
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _ProfileSafePadding extends StatelessWidget {
  const _ProfileSafePadding({required this.padding, required this.child});

  final EdgeInsets padding;
  final Widget child;

  /// Adds the height of the phone's navigation bar below the content, so
  /// nothing is hidden behind it.
  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: padding.copyWith(
        bottom: padding.bottom + MediaQuery.paddingOf(context).bottom,
      ),
      child: child,
    );
  }
}

class _ProfileBackButton extends StatelessWidget {
  const _ProfileBackButton({required this.onPressed});

  final VoidCallback onPressed;

  /// Builds the round back button.
  @override
  Widget build(BuildContext context) {
    return TripCircleButton(
      icon: Icons.arrow_back_ios_new_rounded,
      iconSize: 17,
      size: 44,
      tooltip: 'Back',
      onPressed: onPressed,
    );
  }
}

class _ProfileSectionLabel extends StatelessWidget {
  const _ProfileSectionLabel(this.title, {this.subtitle});

  final String title;
  final String? subtitle;

  /// Builds a section title that screen readers announce as a heading.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(left: 2),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Semantics(
            header: true,
            child: Text(
              title,
              style: theme.textTheme.titleLarge?.copyWith(fontSize: 19),
            ),
          ),
          if (subtitle != null) ...[
            const SizedBox(height: 4),
            Text(subtitle!, style: theme.textTheme.bodySmall),
          ],
        ],
      ),
    );
  }
}

class _ProfileLogoutButton extends StatelessWidget {
  const _ProfileLogoutButton({required this.busy, required this.onPressed});

  final bool busy;
  final VoidCallback? onPressed;

  /// Builds the log out button, which shows progress while signing out.
  @override
  Widget build(BuildContext context) {
    return TripCircleButton(
      icon: Icons.logout_rounded,
      iconSize: 19,
      size: 44,
      tooltip: 'Log out',
      onPressed: onPressed,
      child: busy
          ? SizedBox.square(
              dimension: 20,
              child: CircularProgressIndicator(
                strokeWidth: 2.2,
                color: Theme.of(context).colorScheme.error,
              ),
            )
          : null,
    );
  }
}

class _ProfileLeadingIcon extends StatelessWidget {
  const _ProfileLeadingIcon({required this.icon});

  final IconData icon;

  /// Builds the icon tile at the start of a settings row.
  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return TripIconTile(
      icon: icon,
      size: 40,
      iconSize: 20,
      color: AppTheme.brandText(colors),
      background: AppTheme.controlSurface(colors),
    );
  }
}

class _ProfileChevron extends StatelessWidget {
  const _ProfileChevron();

  /// Builds the arrow that marks a row which opens something.
  @override
  Widget build(BuildContext context) {
    return Icon(
      Icons.chevron_right_rounded,
      size: 22,
      color: Theme.of(context).colorScheme.onSurfaceVariant,
    );
  }
}

class _ProfileSettingSummary extends StatelessWidget {
  const _ProfileSettingSummary({required this.title, required this.subtitle});

  final String title;
  final String subtitle;

  /// Builds the title and explanation of a setting.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(title, style: theme.textTheme.titleSmall),
        const SizedBox(height: 3),
        Text(subtitle, style: theme.textTheme.bodySmall),
      ],
    );
  }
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
    final theme = Theme.of(context);
    final colors = theme.colorScheme;

    /// Draws one grey placeholder line.
    Widget bar(double width, double height) => Container(
      width: width,
      height: height,
      decoration: BoxDecoration(
        color: AppTheme.controlSurface(colors),
        borderRadius: AppRadii.pillAll,
      ),
    );

    /// Builds one figure with its label, such as "75% Complete".
    Widget stat(String value, String label) => Text.rich(
      TextSpan(
        children: [
          TextSpan(
            text: '$value ',
            style: TextStyle(
              color: colors.onSurface,
              fontWeight: FontWeight.w800,
            ),
          ),
          TextSpan(text: label),
        ],
      ),
      style: theme.textTheme.bodyMedium?.copyWith(
        color: colors.onSurfaceVariant,
      ),
    );

    if (loading) {
      return Semantics(
        liveRegion: true,
        label: 'Loading profile',
        excludeSemantics: true,
        child: Center(
          child: Column(
            children: [
              bar(190, 28),
              const SizedBox(height: 12),
              bar(230, 14),
            ],
          ),
        ),
      );
    }

    return SizedBox(
      width: double.infinity,
      child: Column(
        children: [
          Text(
            name,
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            textAlign: TextAlign.center,
            style: theme.textTheme.headlineLarge,
          ),
          const SizedBox(height: 8),
          Wrap(
            alignment: WrapAlignment.center,
            spacing: 20,
            children: [
              stat('$completionPercent%', 'Complete'),
              stat('$detailsAdded of $detailsTotal', 'Details added'),
            ],
          ),
          const SizedBox(height: 6),
          Text(
            'Traveller profile | $email',
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            textAlign: TextAlign.center,
            style: theme.textTheme.bodySmall,
          ),
        ],
      ),
    );
  }
}

class _ProfileTravelCard extends StatelessWidget {
  const _ProfileTravelCard({required this.enabled, required this.onTap});

  final bool enabled;
  final VoidCallback onTap;

  /// Builds the card that opens the travel preferences.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return TripCard(
      radius: AppRadii.large,
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const _ProfileLeadingIcon(icon: Icons.tune_rounded),
          const SizedBox(height: 14),
          Text('Travel preferences', style: theme.textTheme.titleSmall),
          const SizedBox(height: 4),
          Text(
            'Manage your choices and preference learning.',
            style: theme.textTheme.bodySmall,
          ),
          const Spacer(),
          const SizedBox(height: 14),
          SizedBox(
            width: double.infinity,
            child: FilledButton.icon(
              onPressed: enabled ? onTap : null,
              icon: const Icon(Icons.arrow_forward_rounded, size: 18),
              iconAlignment: IconAlignment.end,
              label: const Text('Open'),
              style: FilledButton.styleFrom(
                minimumSize: const Size.fromHeight(44),
                padding: const EdgeInsets.symmetric(horizontal: 12),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _ProfileAccountCard extends StatelessWidget {
  const _ProfileAccountCard({
    required this.nameEnabled,
    required this.onChangeName,
    required this.emailEnabled,
    required this.resetEnabled,
    required this.resetLoading,
    required this.onChangeEmail,
    required this.onResetPassword,
    required this.deleteEnabled,
    required this.onDeleteAccount,
  });

  final bool nameEnabled;
  final VoidCallback onChangeName;
  final bool emailEnabled;
  final bool resetEnabled;
  final bool resetLoading;
  final VoidCallback onChangeEmail;
  final VoidCallback onResetPassword;
  final bool deleteEnabled;
  final VoidCallback onDeleteAccount;

  /// Builds the card with the name, email, password and delete actions.
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return TripCard(
      radius: AppRadii.large,
      padding: const EdgeInsets.fromLTRB(14, 16, 14, 10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(
            padding: const EdgeInsets.only(left: 2),
            child: Text('Account', style: theme.textTheme.titleSmall),
          ),
          const SizedBox(height: 6),
          _ProfileMiniRow(
            icon: Icons.badge_outlined,
            title: 'Change name',
            enabled: nameEnabled,
            onTap: onChangeName,
          ),
          _ProfileMiniRow(
            icon: Icons.alternate_email_rounded,
            title: 'Change email',
            enabled: emailEnabled,
            onTap: onChangeEmail,
          ),
          _ProfileMiniRow(
            icon: Icons.lock_reset_rounded,
            title: 'Reset password',
            enabled: resetEnabled,
            isLoading: resetLoading,
            onTap: onResetPassword,
          ),
          _ProfileMiniRow(
            icon: Icons.delete_forever_rounded,
            title: 'Delete account',
            enabled: deleteEnabled,
            destructive: true,
            onTap: onDeleteAccount,
          ),
        ],
      ),
    );
  }
}

class _ProfileMiniRow extends StatelessWidget {
  const _ProfileMiniRow({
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
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;

    return Semantics(
      button: true,
      enabled: enabled,
      label: title,
      excludeSemantics: true,
      child: Opacity(
        opacity: enabled || isLoading ? 1 : 0.55,
        child: InkWell(
          onTap: enabled ? onTap : null,
          borderRadius: AppRadii.smallAll,
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: 48),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 2, vertical: 6),
              child: Row(
                children: [
                  TripIconTile(
                    icon: icon,
                    size: 32,
                    iconSize: 17,
                    color: destructive ? colors.error : AppTheme.brandText(colors),
                    background: AppTheme.controlSurface(colors),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      title,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.bodyMedium?.copyWith(
                        fontWeight: FontWeight.w600,
                        color: destructive ? colors.error : null,
                      ),
                    ),
                  ),
                  if (isLoading)
                    Padding(
                      padding: const EdgeInsets.only(left: 6),
                      child: SizedBox.square(
                        dimension: 16,
                        child: CircularProgressIndicator(
                          strokeWidth: 2,
                          color: colors.primary,
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _ProfileSectionCard extends StatelessWidget {
  const _ProfileSectionCard({required this.child, this.padding});

  final Widget child;
  final EdgeInsetsGeometry? padding;

  /// Builds a card that fills the width of the page.
  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: double.infinity,
      child: TripCard(
        padding: padding ?? const EdgeInsets.all(16),
        child: child,
      ),
    );
  }
}

class _ThemeModePillSelector extends StatelessWidget {
  const _ThemeModePillSelector({
    required this.selectedMode,
    required this.onSelected,
  });

  final ThemeMode selectedMode;
  final ValueChanged<ThemeMode> onSelected;

  /// Builds the choice between the device, light and dark theme.
  @override
  Widget build(BuildContext context) {
    return TripSegmentedControl<ThemeMode>(
      selected: selectedMode,
      onSelected: onSelected,
      segments: const [
        TripSegment(
          value: ThemeMode.system,
          label: 'Device',
          icon: Icons.phone_android_rounded,
        ),
        TripSegment(
          value: ThemeMode.light,
          label: 'Light',
          icon: Icons.light_mode_outlined,
        ),
        TripSegment(
          value: ThemeMode.dark,
          label: 'Dark',
          icon: Icons.dark_mode_outlined,
        ),
      ],
    );
  }
}

class _ProfileDetailsSkeleton extends StatelessWidget {
  const _ProfileDetailsSkeleton({required this.colorScheme});

  final ColorScheme colorScheme;

  /// Shows placeholder rows while the personal details load.
  @override
  Widget build(BuildContext context) {
    final baseColor = colorScheme.surfaceContainerHigh;

    /// Draws one grey placeholder line.
    Widget bar(double width, double height) => Container(
      height: height,
      width: width,
      decoration: BoxDecoration(color: baseColor, borderRadius: AppRadii.pillAll),
    );

    /// Builds a placeholder for one detail with its icon and two lines.
    Widget row(double first, double second) => Row(
      children: [
        Container(
          width: 42,
          height: 42,
          decoration: BoxDecoration(
            color: baseColor,
            borderRadius: AppRadii.smallAll,
          ),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              bar(first, 14),
              const SizedBox(height: 8),
              bar(second, 12),
            ],
          ),
        ),
      ],
    );

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        row(120, 190),
        const SizedBox(height: 16),
        const Divider(),
        const SizedBox(height: 16),
        row(110, 150),
      ],
    );
  }
}
