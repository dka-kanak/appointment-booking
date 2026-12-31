import 'package:flutter/material.dart';

import '../core/api_client.dart';
import '../core/app_image.dart';
import '../core/session_store.dart';
import '../data/repositories.dart';
import '../models/models.dart';
import '../services/payment_service.dart';
import 'account_screens.dart';
import 'auth_screens.dart';

/// CUS-05 Staff Selection: "Any Available Staff" (staff_id omitted,
/// server assigns — PRD §5.9) or a specific eligible staff member.
class StaffSelectScreen extends StatefulWidget {
  final CustomerRepository repo;
  final SessionStore session;
  final Business business;
  final ServiceItem service;
  const StaffSelectScreen({
    super.key,
    required this.repo,
    required this.session,
    required this.business,
    required this.service,
  });

  @override
  State<StaffSelectScreen> createState() => _StaffSelectScreenState();
}

class _StaffSelectScreenState extends State<StaffSelectScreen> {
  List<StaffMember>? _staff;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final staff = await widget.repo.serviceStaff(widget.service.id);
      if (mounted) setState(() => _staff = staff);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  void _continue(int? staffId) {
    Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => SlotSelectScreen(
        repo: widget.repo,
        session: widget.session,
        business: widget.business,
        service: widget.service,
        staffId: staffId,
        onSelected: (date, start) {
          Navigator.of(context).push(MaterialPageRoute(
            builder: (_) => CheckoutScreen(
              repo: widget.repo,
              session: widget.session,
              business: widget.business,
              service: widget.service,
              staffId: staffId,
              appointmentDate: date,
              startTime: start,
            ),
          ));
        },
      ),
    ));
  }

  /// Staff card subtitle: specialization/experience when present (T5.1),
  /// followed by the description; falls back to description only.
  String _staffSubtitle(StaffMember s) {
    final parts = <String>[];
    final spec = s.specialization;
    if (spec != null && spec.trim().isNotEmpty) {
      parts.add(spec.trim());
    }
    final years = s.experienceYears;
    if (years != null && years > 0) {
      parts.add('$years yrs experience');
    }
    if (parts.isNotEmpty) return parts.join(' • ');
    return s.description ?? '';
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Choose staff')),
      body: _error != null
          ? Center(child: Text(_error!))
          : _staff == null
              ? const Center(child: CircularProgressIndicator())
              : ListView(
                  padding: const EdgeInsets.all(16),
                  children: [
                    Card(
                      child: ListTile(
                        leading: const Icon(Icons.groups_outlined),
                        title: const Text('Any Available Staff'),
                        subtitle: const Text(
                            'We will assign the best available team member.'),
                        trailing: const Icon(Icons.chevron_right),
                        onTap: () => _continue(null),
                      ),
                    ),
                    const SizedBox(height: 8),
                    ..._staff!.map((s) => Card(
                          child: ListTile(
                            leading: AppAvatar(
                              url: s.profileImageUrl,
                              fallbackChild:
                                  const Icon(Icons.person_outline),
                            ),
                            title: Text(s.name),
                            subtitle: Text(_staffSubtitle(s)),
                            trailing: const Icon(Icons.chevron_right),
                            onTap: () => _continue(s.id),
                          ),
                        )),
                    if (_staff!.isEmpty)
                      const Padding(
                        padding: EdgeInsets.all(16),
                        child: Text('No specific staff listed — choose Any Available Staff.'),
                      ),
                  ],
                ),
    );
  }
}

/// CUS-06 Date & slot selection (business-local). Reused for reschedule
/// via [onSelected] returning (date, startTime) without pushing checkout
/// when [forReschedule] is true.
class SlotSelectScreen extends StatefulWidget {
  final CustomerRepository repo;
  final SessionStore session;
  final Business business;
  final ServiceItem service;
  final int? staffId;
  final void Function(String date, String startTime)? onSelected;
  final bool forReschedule;
  const SlotSelectScreen({
    super.key,
    required this.repo,
    required this.session,
    required this.business,
    required this.service,
    this.staffId,
    this.onSelected,
    this.forReschedule = false,
  });

  @override
  State<SlotSelectScreen> createState() => _SlotSelectScreenState();
}

class _SlotSelectScreenState extends State<SlotSelectScreen> {
  List<AvailabilityDate> _dates = const [];
  List<Slot> _slots = const [];
  String? _timezone;
  String? _date;
  String? _start;
  String? _error;
  bool _loadingSlots = false;

  @override
  void initState() {
    super.initState();
    _loadDates();
  }

  Future<void> _loadDates() async {
    try {
      final r = await widget.repo.availableDates(
        businessId: widget.business.id,
        serviceId: widget.service.id,
        staffId: widget.staffId,
      );
      if (!mounted) return;
      setState(() {
        _timezone = r.timezone;
        _dates = r.dates;
      });
      final first = r.dates.where((d) => d.available).firstOrNull;
      if (first != null) _selectDate(first.date);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  Future<void> _selectDate(String date) async {
    setState(() {
      _date = date;
      _start = null;
      _loadingSlots = true;
      _error = null;
    });
    try {
      final r = await widget.repo.availableSlots(
        businessId: widget.business.id,
        serviceId: widget.service.id,
        date: date,
        staffId: widget.staffId,
      );
      if (!mounted) return;
      setState(() {
        _timezone = r.timezone;
        _slots = r.slots.where((s) => s.available).toList();
        _loadingSlots = false;
      });
    } on ApiException catch (e) {
      if (mounted) {
        setState(() {
          _error = e.message;
          _loadingSlots = false;
        });
      }
    }
  }

  String _groupOf(String hhmm) {
    final h = int.tryParse(hhmm.split(':').first) ?? 0;
    return h < 12 ? 'Morning' : (h < 17 ? 'Afternoon' : 'Evening');
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
          title: Text(widget.forReschedule ? 'Reschedule' : 'Choose date & time')),
      body: SafeArea(
        top: false,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (_timezone != null)
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
                child: Text('All times in $_timezone',
                    style: Theme.of(context).textTheme.bodySmall),
              ),
            SizedBox(
              height: 72,
              child: _dates.isEmpty
                  ? const Center(child: Text('No dates in the booking window.'))
                  : ListView.separated(
                      scrollDirection: Axis.horizontal,
                      padding: const EdgeInsets.all(12),
                      itemCount: _dates.length,
                      separatorBuilder: (_, __) => const SizedBox(width: 8),
                      itemBuilder: (context, i) {
                        final d = _dates[i];
                        final selected = d.date == _date;
                        return ChoiceChip(
                          label: Text(d.date),
                          selected: selected,
                          onSelected:
                              d.available ? (_) => _selectDate(d.date) : null,
                        );
                      },
                    ),
            ),
            if (_error != null)
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 16),
                child: Text(_error!,
                    style: TextStyle(color: Theme.of(context).colorScheme.error)),
              ),
            Expanded(
              child: _loadingSlots
                  ? const Center(child: CircularProgressIndicator())
                  : _slots.isEmpty
                      ? const Center(child: Text('No slots on this date.'))
                      : ListView(
                          padding: const EdgeInsets.all(16),
                          children: [
                            for (final group in ['Morning', 'Afternoon', 'Evening'])
                              if (_slots.any((s) => _groupOf(s.start) == group)) ...[
                                Text(group,
                                    style: Theme.of(context).textTheme.titleSmall),
                                const SizedBox(height: 8),
                                Wrap(
                                  spacing: 8,
                                  runSpacing: 8,
                                  children: _slots
                                      .where((s) => _groupOf(s.start) == group)
                                      .map((s) => ChoiceChip(
                                            label: Text(s.start),
                                            selected: _start == s.start,
                                            onSelected: (_) =>
                                                setState(() => _start = s.start),
                                          ))
                                      .toList(),
                                ),
                                const SizedBox(height: 16),
                              ],
                          ],
                        ),
            ),
            Padding(
              padding: const EdgeInsets.all(16),
              child: FilledButton(
                onPressed: (_date == null || _start == null)
                    ? null
                    : () {
                        if (widget.forReschedule) {
                          Navigator.of(context)
                              .pop((date: _date!, start: _start!));
                        } else {
                          widget.onSelected?.call(_date!, _start!);
                        }
                      },
                child: Text(widget.forReschedule ? 'Select' : 'Continue'),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// CUS-07 Booking Summary & Checkout (+ CUS-08 online payment hand-off).
/// Pay-at-Business is the current development-verification path. Online
/// is shown only when the server reports it available, and checkout is
/// code-integrated but **not executed/tested** in development builds
/// (PO-directed; amount/status always server-authoritative, §7.9).
class CheckoutScreen extends StatefulWidget {
  final CustomerRepository repo;
  final SessionStore session;
  final Business business;
  final ServiceItem service;
  final int? staffId;
  final String appointmentDate;
  final String startTime;
  final PaymentService? paymentService;
  const CheckoutScreen({
    super.key,
    required this.repo,
    required this.session,
    required this.business,
    required this.service,
    this.staffId,
    required this.appointmentDate,
    required this.startTime,
    this.paymentService,
  });

  @override
  State<CheckoutScreen> createState() => _CheckoutScreenState();
}

class _CheckoutScreenState extends State<CheckoutScreen> {
  final _notes = TextEditingController();
  final Map<int, dynamic> _answers = {};
  List<ServiceQuestion> _questions = const [];
  List<PaymentOption> _options = const [];
  String? _selectedOption;
  String? _error;
  bool _busy = false;
  bool _loaded = false;
  // One stable key per checkout attempt; retries reuse it (safe replay).
  final String _bookingKey = ApiClient.newIdempotencyKey();

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _notes.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final questions = await widget.repo.serviceQuestions(widget.service.id);
      ServiceItem fresh = widget.service;
      try {
        fresh = await widget.repo.service(widget.service.id);
      } catch (_) {
        // Fall back to the service object carried from the detail screen.
      }
      final options = fresh.paymentOptions.isNotEmpty
          ? fresh.paymentOptions
          : widget.business.paymentOptions;
      if (!mounted) return;
      setState(() {
        _questions = questions;
        _options = options;
        final price = double.tryParse(widget.service.price ?? '') ?? 0;
        if (price > 0) {
          _selectedOption = options
              .firstWhere((o) => o.code == 'pay_at_business' && o.available,
                  orElse: () => options.firstWhere(
                      (o) => o.code == 'online' && o.available,
                      orElse: () => options.first))
              .code;
        }
        _loaded = true;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  List<Map<String, dynamic>> _buildAnswers() {
    final out = <Map<String, dynamic>>[];
    for (final q in _questions) {
      final value = _answers[q.id];
      if (value == null) continue;
      if (value is String && value.isEmpty && q.questionType != 'yesno') {
        continue;
      }
      out.add({'question_id': q.id, 'value': value});
    }
    return out;
  }

  bool get _missingRequired =>
      _questions.any((q) => q.isRequired && !_answers.containsKey(q.id));

  bool get _noAvailableOption {
    final price = double.tryParse(widget.service.price ?? '') ?? 0;
    return price > 0 && !_options.any((o) => o.available);
  }

  Future<void> _confirm() async {
    if (!await ensureLoggedIn(context, widget.session)) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final booking = await widget.repo.createBooking(
        businessId: widget.business.id,
        serviceId: widget.service.id,
        staffId: widget.staffId,
        appointmentDate: widget.appointmentDate,
        startTime: widget.startTime,
        paymentOption: _selectedOption,
        customerNotes: _notes.text,
        answers: _buildAnswers(),
        idempotencyKey: _bookingKey,
      );
      if (!mounted) return;

      Booking shown = booking;
      String? paymentNote;
      if (_selectedOption == 'online' &&
          booking.status == 'pending_payment' &&
          widget.paymentService != null) {
        final result = await widget.paymentService!
            .payForBooking(booking, businessName: widget.business.name);
        paymentNote = switch (result.outcome) {
          OnlinePaymentOutcome.paid => 'Payment verified by server.',
          OnlinePaymentOutcome.failed =>
            'Payment failed (server-confirmed). Booking not confirmed.',
          OnlinePaymentOutcome.pending =>
            'Payment is being confirmed. Please refresh shortly.',
          OnlinePaymentOutcome.reconciliation =>
            'Payment under review. Our team will reconcile manually.',
          OnlinePaymentOutcome.dismissed => 'Payment cancelled.',
          OnlinePaymentOutcome.clientFailed =>
            result.message ?? 'Payment could not be completed.',
        };
        try {
          shown = await widget.repo.booking(booking.bookingId);
        } catch (_) {
          // Keep the create response; detail refresh is best-effort.
        }
      }
      if (!mounted) return;
      Navigator.of(context).pushReplacement(MaterialPageRoute(
        builder: (_) => BookingSuccessScreen(
          repo: widget.repo,
          session: widget.session,
          booking: shown,
          paymentNote: paymentNote,
        ),
      ));
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = e.code == 'SLOT_UNAVAILABLE'
            ? 'That slot was just taken. Please choose another time.'
            : e.message;
      });
      if (e.code == 'SLOT_UNAVAILABLE') {
        Navigator.of(context).pop();
      }
    } catch (_) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = 'Network error. Retry safely reuses the same booking request.';
        });
      }
    }
  }

  /// Task 5.4 (D4a, zero-only scope): show the payable breakdown using
  /// the server-side price snapshot only. R1 has no tax or discount engine,
  /// so Discount and Tax are always displayed as 0.00; no client-supplied
  /// financial amount is ever trusted or computed.
  Widget _priceBreakdown() {
    final currency = widget.service.currency ?? '';
    final price = widget.service.price ?? '0.00';
    String row(String label, String amount) =>
        '$label: ${'$currency $amount'.trim()}';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text('Price breakdown',
            style: TextStyle(fontWeight: FontWeight.bold)),
        const SizedBox(height: 4),
        Text(row('Price', price)),
        Text(row('Discount', '0.00')),
        Text(row('Tax', '0.00')),
        Text(row('Total', price),
            style: const TextStyle(fontWeight: FontWeight.bold)),
      ],
    );
  }

  Widget _questionField(ServiceQuestion q) {
    switch (q.questionType) {
      case 'yesno':
        return SwitchListTile(
          title: Text(q.name),
          subtitle: Text(q.isRequired ? 'Required' : 'Optional'),
          value: _answers[q.id] == true,
          onChanged: (v) => setState(() => _answers[q.id] = v),
        );
      case 'dropdown':
        return Padding(
          padding: const EdgeInsets.only(bottom: 12),
          child: DropdownButtonFormField<String>(
            initialValue: _answers[q.id] as String?,
            decoration: InputDecoration(
                labelText: '${q.name}${q.isRequired ? ' *' : ''}'),
            items: q.selectionOptions
                .map((o) => DropdownMenuItem(value: o, child: Text(o)))
                .toList(),
            onChanged: (v) => setState(() => _answers[q.id] = v),
          ),
        );
      case 'multiline_text':
        return Padding(
          padding: const EdgeInsets.only(bottom: 12),
          child: TextField(
            maxLines: 3,
            decoration: InputDecoration(
                labelText: '${q.name}${q.isRequired ? ' *' : ''}'),
            onChanged: (v) => setState(() => _answers[q.id] = v),
          ),
        );
      default:
        return Padding(
          padding: const EdgeInsets.only(bottom: 12),
          child: TextField(
            decoration: InputDecoration(
                labelText: '${q.name}${q.isRequired ? ' *' : ''}'),
            onChanged: (v) => setState(() => _answers[q.id] = v),
          ),
        );
    }
  }

  @override
  Widget build(BuildContext context) {
    final price = widget.service.price;
    return Scaffold(
      appBar: AppBar(title: const Text('Confirm booking')),
      body: !_loaded
          ? const Center(child: CircularProgressIndicator())
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                Card(
                  child: ListTile(
                    title: Text(widget.service.name),
                    subtitle: Text(widget.business.name),
                    trailing: Text(
                        '${widget.service.currency ?? ''} ${price ?? ''}'.trim()),
                  ),
                ),
                const SizedBox(height: 8),
                Text(
                    '${widget.appointmentDate} at ${widget.startTime} (${widget.business.timezone ?? ''})'),
                const SizedBox(height: 12),
                _priceBreakdown(),
                const SizedBox(height: 16),
                ..._questions.map(_questionField),
                TextField(
                  controller: _notes,
                  maxLines: 2,
                  decoration: const InputDecoration(
                      labelText: 'Additional notes (optional)'),
                ),
                const SizedBox(height: 20),
                const Text('Payment',
                    style: TextStyle(fontWeight: FontWeight.bold)),
                if (_noAvailableOption)
                  const Padding(
                    padding: EdgeInsets.only(top: 8),
                    child: Text(
                        'No payment option is currently available for this booking. Please contact the business.'),
                  )
                else if (_options.isEmpty)
                  const Padding(
                    padding: EdgeInsets.only(top: 8),
                    child: Text('No payment step required for this booking.'),
                  )
                else
                  ..._options.map((o) => RadioListTile<String>(
                        title: Text(o.label),
                        subtitle: Text(o.available ? o.code : 'Unavailable'),
                        value: o.code,
                        groupValue: _selectedOption,
                        onChanged: o.available
                            ? (v) => setState(() => _selectedOption = v)
                            : null,
                      )),
                if (_missingRequired)
                  const Padding(
                    padding: EdgeInsets.only(top: 8),
                    child: Text('Please answer all required questions.'),
                  ),
                if (_error != null) ...[
                  const SizedBox(height: 12),
                  Text(_error!,
                      style: TextStyle(
                          color: Theme.of(context).colorScheme.error)),
                ],
                const SizedBox(height: 24),
                FilledButton(
                  onPressed: (_busy || _missingRequired || _noAvailableOption)
                      ? null
                      : _confirm,
                  child: _busy
                      ? const SizedBox(
                          height: 20,
                          width: 20,
                          child: CircularProgressIndicator(strokeWidth: 2))
                      : const Text('Confirm Appointment'),
                ),
              ],
            ),
    );
  }
}

/// CUS-09 Booking Success (renders server DTO only).
class BookingSuccessScreen extends StatelessWidget {
  final CustomerRepository repo;
  final SessionStore session;
  final Booking booking;
  final String? paymentNote;
  const BookingSuccessScreen({
    super.key,
    required this.repo,
    required this.session,
    required this.booking,
    this.paymentNote,
  });

  @override
  Widget build(BuildContext context) {
    final paid = booking.paymentStatus == 'paid';
    return Scaffold(
      appBar: AppBar(title: const Text('Booked')),
      body: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Icon(Icons.check_circle,
                size: 80,
                color: paid ? Colors.green : Theme.of(context).colorScheme.primary),
            const SizedBox(height: 16),
            Text('Booking ${booking.bookingNumber ?? booking.bookingId}',
                style: Theme.of(context).textTheme.headlineSmall),
            const SizedBox(height: 8),
            Text('${booking.serviceName ?? ''} · ${booking.date ?? ''} ${booking.startTime ?? ''}'),
            const SizedBox(height: 8),
            Chip(
              label: Text(
                  'Status: ${booking.status} · Payment: ${booking.paymentStatus}${booking.paymentOption == null ? '' : ' (${booking.paymentOption})'}'),
              avatar: Icon(paid ? Icons.paid : Icons.schedule,
                  color: paid ? Colors.green : Colors.orange),
            ),
            if (paymentNote != null) ...[
              const SizedBox(height: 12),
              Text(paymentNote!, textAlign: TextAlign.center),
            ],
            if (booking.reconciliationRequired) ...[
              const SizedBox(height: 12),
              const Text(
                  'Payment received — under review. No automatic refund.',
                  textAlign: TextAlign.center),
            ],
            const Spacer(),
            FilledButton(
              onPressed: () => Navigator.of(context).pushAndRemoveUntil(
                MaterialPageRoute(
                    builder: (_) =>
                        BookingDetailScreen(repo: repo, session: session, bookingId: booking.bookingId)),
                (r) => r.isFirst,
              ),
              child: const Text('View Appointment'),
            ),
            const SizedBox(height: 8),
            TextButton(
              onPressed: () => Navigator.of(context).popUntil((r) => r.isFirst),
              child: const Text('Back to Home'),
            ),
          ],
        ),
      ),
    );
  }
}
