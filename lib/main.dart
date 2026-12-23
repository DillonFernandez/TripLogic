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

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  // None of these wait for each other, so the first screen appears sooner.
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

  /// Re-establish the auth-aware root even when a previous route replaced it.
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
