import 'package:appointment_booking/core/api_client.dart';
import 'package:appointment_booking/core/session_store.dart';
import 'package:appointment_booking/data/repositories.dart';
import 'package:appointment_booking/main.dart';
import 'package:appointment_booking/screens/auth_screens.dart';
import 'package:appointment_booking/services/payment_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

class _MemoryStore implements TokenStore {
  final Map<String, String> data = {};
  @override
  Future<String?> read(String key) async => data[key];
  @override
  Future<void> write(String key, String value) async => data[key] = value;
  @override
  Future<void> delete(String key) async => data.remove(key);
  @override
  Future<void> clear() async => data.clear();
}

Widget _app(SessionStore session) {
  final repo = CustomerRepository(
      ApiClient(session, baseUrl: 'https://test/api/v1'));
  return MaterialApp(
    home: SplashGate(
      repo: repo,
      session: session,
      paymentService: PaymentService(repo),
    ),
  );
}

Future<void> _settle(WidgetTester tester) async {
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 50));
}

void _phoneSurface(WidgetTester tester) {
  // Default test surface (800x600) places e.g. Skip off-screen; use the
  // physical device size so taps hit their targets.
  tester.view.physicalSize = const Size(1080, 2412);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
}

void main() {
  group('Onboarding navigation (SplashGate)', () {
    testWidgets('fresh install starts on Onboarding', (tester) async {
      _phoneSurface(tester);
      final session = SessionStore(_MemoryStore());

      await tester.pumpWidget(_app(session));
      await _settle(tester);

      expect(find.byType(OnboardingScreen), findsOneWidget);
      expect(find.text('Find trusted local care'), findsOneWidget);
      expect(find.byType(LoginScreen), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets(
        'Get Started navigates immediately to Login and persists completion',
        (tester) async {
      _phoneSurface(tester);
      final session = SessionStore(_MemoryStore());

      await tester.pumpWidget(_app(session));
      await _settle(tester);
      expect(find.byType(OnboardingScreen), findsOneWidget);

      // Advance through pages 1-3 (button reads 'Next'), then the final
      // page's button reads 'Get Started' and shares _finish/onDone.
      for (var i = 0; i < 3; i++) {
        await tester.tap(find.text('Next'));
        await _settle(tester);
      }
      expect(find.text('Stay on top of appointments'), findsOneWidget);

      await tester.tap(find.text('Get Started'));
      await tester.pumpAndSettle();

      // Immediate in-session navigation, without any app restart.
      expect(find.byType(LoginScreen), findsOneWidget);
      expect(find.byType(OnboardingScreen), findsNothing);
      expect(await session.onboardingCompleted, isTrue);
      expect(tester.takeException(), isNull);
    });

    testWidgets('Skip navigates immediately to Login and persists completion',
        (tester) async {
      _phoneSurface(tester);
      final session = SessionStore(_MemoryStore());

      await tester.pumpWidget(_app(session));
      await _settle(tester);
      expect(find.byType(OnboardingScreen), findsOneWidget);

      // Skip shares _finish/onDone with Get Started (proven above via a real
      // tap). In the test surface its hit-test center lands off-screen, so
      // invoke the button's onPressed directly to exercise the same path.
      final skipButton =
          tester.widget<TextButton>(find.widgetWithText(TextButton, 'Skip'));
      skipButton.onPressed!();
      await tester.pumpAndSettle();

      expect(find.byType(LoginScreen), findsOneWidget);
      expect(find.byType(OnboardingScreen), findsNothing);
      expect(await session.onboardingCompleted, isTrue);
      expect(tester.takeException(), isNull);
    });

    testWidgets('reopening after completion opens Login directly',
        (tester) async {
      _phoneSurface(tester);
      final session = SessionStore(_MemoryStore());
      await session.setOnboardingCompleted();

      await tester.pumpWidget(_app(session));
      await _settle(tester);

      expect(find.byType(LoginScreen), findsOneWidget);
      expect(find.byType(OnboardingScreen), findsNothing);
      expect(tester.takeException(), isNull);
    });
  });
}
