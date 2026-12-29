// Starts the app and shows the right first screen for the signed-in state.

import 'package:firebase_auth/firebase_auth.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:phone_form_field/phone_form_field.dart';
import 'package:trip_logic/pages/main/home.dart';
import 'package:trip_logic/pages/start/splash.dart';
import 'package:trip_logic/theme/app_theme.dart';
import 'package:trip_logic/theme/trip_photos.dart';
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
          navigatorObservers: [_KeyboardCloser()],
          home: const AuthGate(),
        );
      },
    );
  }
}

/// Closes the keyboard for good when a page or popup opens, so that it does not
/// come back by itself when the traveller returns.
class _KeyboardCloser extends NavigatorObserver {
  /// Takes the focus from the text field and gives it to the new page.
  @override
  void didPush(Route<dynamic> route, Route<dynamic>? previousRoute) {
    if (route is! ModalRoute || previousRoute == null) return;
    FocusManager.instance.primaryFocus?.unfocus();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final context = route.subtreeContext;
      if (context != null && route.isCurrent) {
        FocusScope.of(context, createDependency: false).requestFocus();
      }
    });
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
          return const _StartScreen();
        }

        if (snapshot.hasData) {
          return HomePage(key: ValueKey(snapshot.data!.uid));
        }

        return const SplashIntroPage();
      },
    );
  }
}

class _StartScreen extends StatelessWidget {
  const _StartScreen();

  /// Shows the name of the app over a photo while the sign-in is checked.
  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Scaffold(
      body: AnnotatedRegion<SystemUiOverlayStyle>(
        value: AppTheme.overlayStyle(context),
        child: Stack(
          fit: StackFit.expand,
          children: [
            const TripPhotoView(
              TripPhoto.sigiriya,
              alignment: Alignment(0, .2),
            ),
            SafeArea(
              child: Column(
                children: [
                  const Spacer(flex: 13),
                  const TripBrandMark(size: 76),
                  const SizedBox(height: 14),
                  Text('Trip Logic', style: text.displayMedium),
                  const Spacer(flex: 60),
                  TripGlass(
                    child: Padding(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 20,
                        vertical: 15,
                      ),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          const TripSpinner(),
                          const SizedBox(width: 13),
                          Flexible(
                            child: Text(
                              'Getting your trips ready',
                              style: text.titleSmall,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                  const SizedBox(height: 44),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
