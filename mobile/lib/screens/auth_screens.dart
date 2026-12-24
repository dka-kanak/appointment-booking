import 'dart:async';

import 'package:flutter/material.dart';

import '../core/api_client.dart';
import '../core/session_store.dart';
import '../data/repositories.dart';
import 'home_screens.dart';

/// Shared helpers for auth screens.
Future<bool> ensureLoggedIn(
    BuildContext context, SessionStore session) async {
  if (await session.accessToken != null) return true;
  if (!context.mounted) return false;
  await Navigator.of(context).push(
    MaterialPageRoute(builder: (_) => const SessionExpiredScreen()),
  );
  return false;
}

class OnboardingScreen extends StatefulWidget {
  final SessionStore session;
  final VoidCallback onDone;
  const OnboardingScreen({super.key, required this.session, required this.onDone});

  @override
  State<OnboardingScreen> createState() => _OnboardingScreenState();
}

class _OnboardingScreenState extends State<OnboardingScreen> {
  final _pages = const [
    ('Find trusted local care', 'Discover verified businesses and services near you.'),
    ('Pick a time that suits you', 'Real availability, straight from each business.'),
    ('Book in seconds', 'Choose staff, answer a few questions, confirm.'),
    ('Stay on top of appointments', 'Track bookings and in-app notifications.'),
  ];
  int _index = 0;

  Future<void> _finish() async {
    await widget.session.setOnboardingCompleted();
    widget.onDone();
  }

  @override
  Widget build(BuildContext context) {
    final (title, body) = _pages[_index];
    return Scaffold(
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Align(
                alignment: Alignment.centerRight,
                child: TextButton(
                    onPressed: _finish, child: const Text('Skip')),
              ),
              const Spacer(),
              Icon(Icons.calendar_month,
                  size: 72, color: Theme.of(context).colorScheme.primary),
              const SizedBox(height: 24),
              Text(title,
                  style: Theme.of(context).textTheme.headlineSmall,
                  textAlign: TextAlign.center),
              const SizedBox(height: 12),
              Text(body, textAlign: TextAlign.center),
              const Spacer(),
              Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  for (var i = 0; i < _pages.length; i++)
                    Container(
                      margin: const EdgeInsets.symmetric(horizontal: 4),
                      width: i == _index ? 20 : 8,
                      height: 8,
                      decoration: BoxDecoration(
                        color: i == _index
                            ? Theme.of(context).colorScheme.primary
                            : Colors.grey.shade300,
                        borderRadius: BorderRadius.circular(4),
                      ),
                    ),
                ],
              ),
              const SizedBox(height: 24),
              FilledButton(
                onPressed: () {
                  if (_index < _pages.length - 1) {
                    setState(() => _index++);
                  } else {
                    _finish();
                  }
                },
                child: Text(_index < _pages.length - 1 ? 'Next' : 'Get Started'),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// COM-03: enter an E.164 mobile number and request an OTP.
class LoginScreen extends StatefulWidget {
  final CustomerRepository repo;
  final SessionStore session;
  const LoginScreen({super.key, required this.repo, required this.session});

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _mobile = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _mobile.dispose();
    super.dispose();
  }

  String _normalize(String raw) {
    final digits = raw.replaceAll(RegExp(r'[\s-]'), '');
    if (digits.startsWith('+')) return digits;
    if (digits.length == 10) return '+91$digits';
    return digits;
  }

  Future<void> _request() async {
    final mobile = _normalize(_mobile.text);
    if (!RegExp(r'^\+\d{10,15}$').hasMatch(mobile)) {
      setState(() => _error = 'Enter a valid mobile number with country code (e.g. +91…).');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final expires = await widget.repo.requestOtp(mobile);
      if (!mounted) return;
      Navigator.of(context).push(MaterialPageRoute(
        builder: (_) => OtpScreen(
          repo: widget.repo,
          session: widget.session,
          mobileNumber: mobile,
          expiresInSeconds: expires,
        ),
      ));
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() => _error = e.code == 'RATE_LIMITED'
          ? 'Too many attempts. ${e.retryAfterSeconds != null ? 'Retry in ${e.retryAfterSeconds}s.' : 'Please wait and retry.'}'
          : e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Sign in')),
      body: ListView(
        padding: const EdgeInsets.all(24),
        children: [
          const SizedBox(height: 24),
          Text('Welcome', style: Theme.of(context).textTheme.headlineMedium),
          const SizedBox(height: 8),
          const Text('Sign in with your mobile number. We will send a one-time passcode.'),
          const SizedBox(height: 32),
          TextField(
            controller: _mobile,
            keyboardType: TextInputType.phone,
            decoration: const InputDecoration(
              labelText: 'Mobile number',
              hintText: '+919876543210',
              prefixIcon: Icon(Icons.phone_android),
            ),
          ),
          if (_error != null) ...[
            const SizedBox(height: 12),
            Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ],
          const SizedBox(height: 24),
          FilledButton(
            onPressed: _busy ? null : _request,
            child: _busy
                ? const SizedBox(
                    height: 20, width: 20,
                    child: CircularProgressIndicator(strokeWidth: 2))
                : const Text('Send OTP'),
          ),
          const SizedBox(height: 12),
          TextButton(
            onPressed: _busy
                ? null
                : () => goHome(context, widget.repo, widget.session),
            child: const Text('Continue browsing as guest'),
          ),
        ],
      ),
    );
  }
}

/// COM-04: verify the 6-digit OTP; collects name for first-time customers
/// (name is required by the backend only for new customers, ignored otherwise).
class OtpScreen extends StatefulWidget {
  final CustomerRepository repo;
  final SessionStore session;
  final String mobileNumber;
  final int expiresInSeconds;
  const OtpScreen({
    super.key,
    required this.repo,
    required this.session,
    required this.mobileNumber,
    required this.expiresInSeconds,
  });

  @override
  State<OtpScreen> createState() => _OtpScreenState();
}

class _OtpScreenState extends State<OtpScreen> {
  final _otp = TextEditingController();
  final _name = TextEditingController();
  bool _busy = false;
  String? _error;
  int _cooldown = 0;
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    _cooldown = 30;
    _timer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (!mounted) return;
      setState(() => _cooldown = _cooldown > 0 ? _cooldown - 1 : 0);
    });
  }

  @override
  void dispose() {
    _timer?.cancel();
    _otp.dispose();
    _name.dispose();
    super.dispose();
  }

  Future<void> _verify() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.repo.verifyOtp(
        mobileNumber: widget.mobileNumber,
        otp: _otp.text.trim(),
        name: _name.text.trim().isEmpty ? null : _name.text.trim(),
        onTokens: widget.session.saveTokens,
      );
      if (!mounted) return;
      goHome(context, widget.repo, widget.session, replace: true);
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _resend() async {
    if (_cooldown > 0) return;
    try {
      await widget.repo.requestOtp(widget.mobileNumber);
      if (!mounted) return;
      setState(() {
        _cooldown = 30;
        _error = null;
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.message;
        _cooldown = e.retryAfterSeconds ?? 30;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Verify OTP')),
      body: ListView(
        padding: const EdgeInsets.all(24),
        children: [
          Text('Enter the 6-digit code sent to ${widget.mobileNumber}'),
          const SizedBox(height: 8),
          Text('Code expires in ${widget.expiresInSeconds} seconds.'),
          const SizedBox(height: 24),
          TextField(
            controller: _otp,
            keyboardType: TextInputType.number,
            maxLength: 6,
            decoration: const InputDecoration(
              labelText: 'OTP',
              counterText: '',
              prefixIcon: Icon(Icons.lock_outline),
            ),
          ),
          const SizedBox(height: 16),
          TextField(
            controller: _name,
            decoration: const InputDecoration(
              labelText: 'Your name (required for new customers)',
              prefixIcon: Icon(Icons.person_outline),
            ),
          ),
          if (_error != null) ...[
            const SizedBox(height: 12),
            Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ],
          const SizedBox(height: 24),
          FilledButton(
            onPressed: _busy ? null : _verify,
            child: _busy
                ? const SizedBox(
                    height: 20, width: 20,
                    child: CircularProgressIndicator(strokeWidth: 2))
                : const Text('Verify & Sign In'),
          ),
          TextButton(
            onPressed: _cooldown > 0 ? null : _resend,
            child: Text(_cooldown > 0 ? 'Resend OTP in ${_cooldown}s' : 'Resend OTP'),
          ),
        ],
      ),
    );
  }
}

/// COM-08: shown when the session expired/was revoked and re-login is needed.
class SessionExpiredScreen extends StatelessWidget {
  const SessionExpiredScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Session expired')),
      body: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            const Icon(Icons.lock_clock, size: 64),
            const SizedBox(height: 16),
            const Text(
              'Your session has expired. Please sign in again.',
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: 24),
            FilledButton(
              onPressed: () => Navigator.of(context).pop(),
              child: const Text('Back'),
            ),
          ],
        ),
      ),
    );
  }
}
