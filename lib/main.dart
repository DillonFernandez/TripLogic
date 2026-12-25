// Starts the app and shows the right first screen for the signed-in state.

import 'package:firebase_auth/firebase_auth.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:phone_form_field/phone_form_field.dart';
import 'package:trip_logic/pages/main/home.dart';
import 'package:trip_logic/pages/start/splash.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/widgets/trip_ui.dart';

import 'firebase_options.dart';

/// Loads Firebase, the screen orientation and the saved theme at the same time,
/// so the first screen appears sooner.
Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final themeMode = loadThemeModePreference();
  await Future.wait([
    Firebase.initializeApp(options: DefaultFirebaseOptions.currentPlatform),
    SystemChrome.setPreferredOrientations([
      DeviceOrientation.portraitUp,
      DeviceOrientation.portraitDown,
    ]),
    themeMode,
  ]);

  appThemeModeNotifier.value = await themeMode;

  runApp(const MyApp());
}

class MyApp extends StatelessWidget {
  const MyApp({super.key});

  /// Rebuilds the whole app when the traveller switches between the light, dark
  /// and system theme.
  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder<ThemeMode>(
      valueListenable: appThemeModeNotifier,
      builder: (context, themeMode, _) {
        return MaterialApp(
          title: 'Trip Logic',
          debugShowCheckedModeBanner: false,
          theme: AppTheme.lightTheme,
          darkTheme: AppTheme.darkTheme,
          themeMode: themeMode,
          localizationsDelegates: PhoneFieldLocalization.delegates,
          supportedLocales: const [Locale('en')],
          home: const AuthGate(),
        );
      },
    );
  }
}

class AuthGate extends StatelessWidget {
  const AuthGate({super.key});

  /// Re-establishes the auth-aware root even when a previous route replaced it.
  /// Removing the old stack also prevents Back from reopening private screens.
  static void resetNavigation(BuildContext context) {
    Navigator.of(context).pushAndRemoveUntil<void>(
      PageRouteBuilder<void>(
        pageBuilder: (_, _, _) => const AuthGate(),
        transitionDuration: Duration.zero,
        reverseTransitionDuration: Duration.zero,
      ),
      (_) => false,
    );
  }

  /// Shows the chat to a signed-in traveller and the welcome screen to everyone
  /// else. The key gives each account its own chat page.
  @override
  Widget build(BuildContext context) {
    return StreamBuilder<User?>(
      stream: FirebaseAuth.instance.authStateChanges(),
      builder: (context, snapshot) {
        if (snapshot.connectionState == ConnectionState.waiting) {
          return Scaffold(
            backgroundColor: Theme.of(context).colorScheme.surface,
            body: const Center(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  TripBrandMark(size: 72),
                  SizedBox(height: 24),
                  SizedBox.square(
                    dimension: 26,
                    child: CircularProgressIndicator(strokeWidth: 2.6),
                  ),
                ],
              ),
            ),
          );
        }

        if (snapshot.hasData) {
          return HomePage(key: ValueKey(snapshot.data!.uid));
        }

        return const SplashIntroPage();
      },
    );
  }
}
