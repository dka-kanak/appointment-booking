import 'package:flutter/material.dart';

import 'core/api_client.dart';
import 'core/authenticated_image_provider.dart';
import 'core/session_store.dart';
import 'data/repositories.dart';
import 'screens/auth_screens.dart';
import 'screens/home_screens.dart';
import 'services/payment_service.dart';

/// PRD §5.1 documented draft palette (business-configurable in future):
/// Primary #D633A6 pink/magenta, Secondary #FCE7F3, Background #FFFFFF,
/// Surface #F8F8FA, Main text #202124, Secondary text #777777.
const _primary = Color(0xFFD633A6);
const _secondary = Color(0xFFFCE7F3);
const _surface = Color(0xFFF8F8FA);
const _ink = Color(0xFF202124);
const _muted = Color(0xFF777777);

ThemeData buildTheme() {
  final scheme = ColorScheme.fromSeed(
    seedColor: _primary,
    primary: _primary,
    secondary: _secondary,
    surface: _surface,
    onSurface: _ink,
  );
  return ThemeData(
    useMaterial3: true,
    colorScheme: scheme,
    scaffoldBackgroundColor: Colors.white,
    appBarTheme: const AppBarTheme(
      backgroundColor: Colors.white,
      foregroundColor: _ink,
      elevation: 0,
    ),
    cardTheme: CardThemeData(
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
      color: _surface,
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        shape:
            RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
        minimumSize: const Size.fromHeight(50),
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: _surface,
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: BorderSide.none,
      ),
      hintStyle: const TextStyle(color: _muted),
    ),
    textTheme: const TextTheme(
      bodyMedium: TextStyle(color: _ink),
    ),
  );
}

void main() {
  runApp(const AppointmentBookingApp());
}

class AppointmentBookingApp extends StatefulWidget {
  const AppointmentBookingApp({super.key});

  @override
  State<AppointmentBookingApp> createState() => _AppointmentBookingAppState();
}

class _AppointmentBookingAppState extends State<AppointmentBookingApp> {
  late final SessionStore _session = SessionStore(SecureTokenStore());
  late final ApiClient _api = ApiClient(_session);
  late final CustomerRepository _repo = CustomerRepository(_api);
  // Retained for the online-payment path (CUS-08). Checkout is opened only
  // after a server-authoritative initiate; never during dev verification.
  late final PaymentService _payments = PaymentService(_repo);

  @override
  void initState() {
    super.initState();
    // Make the session store available to the authenticated image
    // provider (token read at request time, cache keys session-scoped).
    AuthenticatedImageProvider.setGlobalSessionStore(_session);
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Appointment Booking',
      debugShowCheckedModeBanner: false,
      theme: buildTheme(),
      home: SplashGate(
        repo: _repo,
        session: _session,
        paymentService: _payments,
      ),
    );
  }
}

/// COM-01 Splash: resolves onboarding + existing session, then routes to
/// onboarding, login, or the customer shell.
class SplashGate extends StatefulWidget {
  final CustomerRepository repo;
  final SessionStore session;
  final PaymentService paymentService;
  const SplashGate({
    super.key,
    required this.repo,
    required this.session,
    required this.paymentService,
  });

  @override
  State<SplashGate> createState() => _SplashGateState();
}

class _SplashGateState extends State<SplashGate> {
  String? _error;

  @override
  void initState() {
    super.initState();
    _resolve();
  }

  Future<void> _resolve() async {
    try {
      if (!await widget.session.onboardingCompleted) {
        if (!mounted) return;
        Navigator.of(context).pushReplacement(MaterialPageRoute(
          builder: (onboardingContext) => OnboardingScreen(
            session: widget.session,
            // Use the Onboarding route's own context: SplashGate's context
            // is disposed by the pushReplacement above, so capturing it here
            // made Navigator.of throw and silently blocked navigation.
            onDone: () => Navigator.of(onboardingContext).pushReplacement(
              MaterialPageRoute(
                builder: (_) => LoginScreen(
                    repo: widget.repo, session: widget.session),
              ),
            ),
          ),
        ));
        return;
      }
      final token = await widget.session.accessToken;
      if (token == null) {
        _goLogin();
        return;
      }
      // Validates the session (interceptor refreshes once on 401).
      await widget.repo.me();
      if (!mounted) return;
      goHome(context, widget.repo, widget.session, replace: true);
    } on ApiException catch (e) {
      if (!mounted) return;
      // Transient failures (network status 0, server 5xx) are not auth
      // verdicts: keep persisted credentials and offer an in-place retry
      // instead of dropping the user at Login. Definitive auth failures
      // keep COM-08 semantics (interceptor already cleared the session).
      if (e.statusCode == 0 || e.statusCode >= 500) {
        setState(() => _error =
            'Could not connect right now. Check your connection and retry — your sign-in is saved.');
      } else {
        _goLogin();
      }
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  void _goLogin() {
    if (!mounted) return;
    Navigator.of(context).pushReplacement(MaterialPageRoute(
      builder: (_) => LoginScreen(repo: widget.repo, session: widget.session),
    ));
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.calendar_month,
                size: 72, color: Theme.of(context).colorScheme.primary),
            const SizedBox(height: 16),
            const Text('Appointment Booking'),
            const SizedBox(height: 24),
            if (_error == null)
              const CircularProgressIndicator()
            else ...[
              Text(_error!, textAlign: TextAlign.center),
              const SizedBox(height: 16),
              FilledButton(
                onPressed: () {
                  setState(() => _error = null);
                  _resolve();
                },
                child: const Text('Retry'),
              ),
              TextButton(
                  onPressed: _goLogin,
                  child: const Text('Continue to sign in')),
            ],
          ],
        ),
      ),
    );
  }
}
