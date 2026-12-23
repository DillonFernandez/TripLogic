// Exercise the real pages against in-memory Firebase platform implementations.
// These interfaces are supplied by the application's existing Firebase plugins.
// ignore_for_file: depend_on_referenced_packages

import 'dart:async';

import 'package:cloud_firestore_platform_interface/cloud_firestore_platform_interface.dart';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:firebase_auth_platform_interface/firebase_auth_platform_interface.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_core_platform_interface/test.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:phone_form_field/phone_form_field.dart';
import 'package:shared_preferences_platform_interface/in_memory_shared_preferences_async.dart';
import 'package:shared_preferences_platform_interface/shared_preferences_async_platform_interface.dart';
import 'package:trip_logic/main.dart';
import 'package:trip_logic/pages/main/home.dart';
import 'package:trip_logic/pages/main/profile.dart';
import 'package:trip_logic/pages/start/login.dart';
import 'package:trip_logic/pages/start/register.dart';
import 'package:trip_logic/pages/start/splash.dart';

class _Auth extends FirebaseAuthPlatform {
  final changes = StreamController<UserPlatform?>.broadcast();
  UserPlatform? user;
  bool failSignOut = false;
  int signOutCalls = 0;

  @override
  FirebaseAuthPlatform delegateFor({required FirebaseApp app}) => this;
  @override
  FirebaseAuthPlatform setInitialValues({
    InternalUserDetails? currentUser,
    String? languageCode,
  }) => this;
  @override
  UserPlatform? get currentUser => user;
  @override
  Stream<UserPlatform?> authStateChanges() async* {
    yield user;
    yield* changes.stream;
  }

  Future<UserCredentialPlatform> _signIn() async {
    user = _User(this);
    changes.add(user);
    return _Credential(this, user!);
  }

  @override
  Future<UserCredentialPlatform> signInWithEmailAndPassword(
    String email,
    String password,
  ) => _signIn();
  @override
  Future<UserCredentialPlatform> createUserWithEmailAndPassword(
    String email,
    String password,
  ) => _signIn();
  @override
  Future<void> signOut() async {
    signOutCalls++;
    if (failSignOut) {
      throw FirebaseAuthException(code: 'network-request-failed');
    }
    user = null;
    changes.add(null);
  }
}

class _Factors extends MultiFactorPlatform {
  _Factors(super.auth);
}

class _User extends UserPlatform {
  _User(FirebaseAuthPlatform auth)
    : super(
        auth,
        _Factors(auth),
        InternalUserDetails(
          userInfo: InternalUserInfo(
            uid: 'logout-test',
            email: 'logout@example.invalid',
            displayName: 'Logout Test',
            isAnonymous: false,
            isEmailVerified: false,
          ),
          providerData: [],
        ),
      );
  @override
  Future<String?> getIdToken(bool forceRefresh) async => 'test-token';
  @override
  Future<void> reload() async {}
  @override
  Future<void> updateProfile(Map<String, String?> profile) async {}
  @override
  Future<void> sendEmailVerification([ActionCodeSettings? settings]) async {}
}

class _Credential extends UserCredentialPlatform {
  _Credential(FirebaseAuthPlatform auth, UserPlatform user)
    : super(auth: auth, user: user);
}

class _Store extends FirebaseFirestorePlatform {
  @override
  FirebaseFirestorePlatform delegateFor({
    required FirebaseApp app,
    required String databaseId,
  }) => this;
  @override
  CollectionReferencePlatform collection(String path) =>
      _Collection(this, path);
  @override
  DocumentReferencePlatform doc(String path) => _Document(this, path);
}

class _Collection extends CollectionReferencePlatform {
  _Collection(super.firestore, super.path) {
    parameters.addAll({
      'where': <List<dynamic>>[],
      'orderBy': <List<dynamic>>[],
      'startAt': null,
      'startAfter': null,
      'endAt': null,
      'endBefore': null,
      'limit': null,
      'limitToLast': null,
    });
  }
  @override
  DocumentReferencePlatform doc([String? path]) =>
      _Document(firestore, '${this.path}/$path');
  @override
  QueryPlatform orderBy(Iterable<List<dynamic>> orders) => this;
  @override
  Stream<QuerySnapshotPlatform> snapshots({
    bool includeMetadataChanges = false,
    required ListenSource listenSource,
  }) => Stream.value(
    QuerySnapshotPlatform([], [], SnapshotMetadataPlatform(false, false)),
  );
}

class _Document extends DocumentReferencePlatform {
  _Document(super.firestore, super.path);
  @override
  Future<void> set(Map<String, dynamic> data, [SetOptions? options]) async {}
  @override
  Future<DocumentSnapshotPlatform> get([
    GetOptions options = const GetOptions(),
  ]) async => DocumentSnapshotPlatform(firestore, path, {
    'fullName': 'Logout Test',
    'email': 'logout@example.invalid',
  }, InternalSnapshotMetadata(hasPendingWrites: false, isFromCache: false));
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late _Auth auth;
  final nav = GlobalKey<NavigatorState>();

  setUpAll(() async {
    SharedPreferencesAsyncPlatform.instance =
        InMemorySharedPreferencesAsync.empty();
    setupFirebaseCoreMocks();
    await Firebase.initializeApp();
    auth = _Auth();
    FirebaseAuthPlatform.instance = auth;
    FirebaseFirestorePlatform.instance = _Store();
  });
  setUp(() {
    auth.user = null;
    auth.failSignOut = false;
    auth.signOutCalls = 0;
  });
  tearDownAll(() => auth.changes.close());

  Future<void> launch(WidgetTester tester, Widget root) async {
    tester.view.physicalSize = const Size(1080, 2400);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(
      MaterialApp(
        navigatorKey: nav,
        localizationsDelegates: PhoneFieldLocalization.delegates,
        supportedLocales: const [Locale('en')],
        home: root,
      ),
    );
    await tester.pumpAndSettle();
  }

  Future<void> open(WidgetTester tester, Widget page) async {
    unawaited(
      nav.currentState!.push(MaterialPageRoute<void>(builder: (_) => page)),
    );
    await tester.pumpAndSettle();
  }

  Future<void> login(WidgetTester tester) async {
    await open(tester, const LoginPage());
    await tester.enterText(
      find.byType(TextField).at(0),
      'logout@example.invalid',
    );
    await tester.enterText(find.byType(TextField).at(1), 'test-password');
    await tester.tap(find.widgetWithText(FilledButton, 'Login'));
    await tester.pumpAndSettle();
    expect(FirebaseAuth.instance.currentUser, isNotNull);
    expect(find.byType(AuthGate), findsOneWidget);
    expect(find.byType(HomePage), findsOneWidget);
    expect(nav.currentState!.canPop(), isFalse);
  }

  Future<void> logout(WidgetTester tester) async {
    await open(tester, const ProfilePage());
    final button = find.byTooltip('Log out');
    await tester.ensureVisible(button);
    await tester.tap(button);
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(FilledButton, 'Log out'));
    await tester.pumpAndSettle();
  }

  void expectSignedOut() {
    expect(FirebaseAuth.instance.currentUser, isNull);
    expect(find.byType(AuthGate), findsOneWidget);
    expect(find.byType(SplashIntroPage), findsOneWidget);
    expect(find.byType(HomePage, skipOffstage: false), findsNothing);
    expect(find.byType(ProfilePage, skipOffstage: false), findsNothing);
    expect(nav.currentState!.canPop(), isFalse);
  }

  testWidgets(
    'login from a replaced splash root then logout clears private routes',
    (tester) async {
      await launch(tester, const SplashIntroPage());
      await login(tester);
      await logout(tester);
      expect(auth.signOutCalls, 1);
      expectSignedOut();
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      expectSignedOut();
    },
  );

  testWidgets('registration then logout returns to an auth-aware root', (
    tester,
  ) async {
    await launch(tester, const AuthGate());
    await open(tester, const RegisterPage());
    final fields = find.byType(TextField);
    for (final entry in [
      'Logout Test',
      'logout@example.invalid',
      'test-password',
      'test-password',
    ].asMap().entries) {
      await tester.enterText(fields.at(entry.key), entry.value);
    }
    await tester.tap(find.widgetWithText(FilledButton, 'Register'));
    await tester.pumpAndSettle();
    expect(find.byType(AuthGate), findsOneWidget);
    expect(find.byType(HomePage), findsOneWidget);
    expect(nav.currentState!.canPop(), isFalse);
    await logout(tester);
    expectSignedOut();
  });

  testWidgets('signed-out restart stays public and login works again', (
    tester,
  ) async {
    await launch(tester, const AuthGate());
    await login(tester);
    await logout(tester);
    expectSignedOut();
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpAndSettle();
    await launch(tester, const AuthGate());
    expectSignedOut();
    await login(tester);
  });

  testWidgets('failed logout preserves signed-in state and allows retry', (
    tester,
  ) async {
    await launch(tester, const AuthGate());
    await login(tester);
    auth.failSignOut = true;
    await logout(tester);
    expect(FirebaseAuth.instance.currentUser, isNotNull);
    expect(find.byType(ProfilePage), findsOneWidget);
    expect(find.text('Unable to log out. Please try again.'), findsOneWidget);
    expect(find.byType(SplashIntroPage, skipOffstage: false), findsNothing);
    auth.failSignOut = false;
    await tester.tap(find.byTooltip('Log out'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(FilledButton, 'Log out'));
    await tester.pumpAndSettle();
    expectSignedOut();
  });
}
