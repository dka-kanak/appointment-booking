import 'package:flutter/material.dart';

import '../core/api_client.dart';
import '../core/authenticated_image_provider.dart';
import '../core/session_store.dart';
import '../data/repositories.dart';
import '../models/models.dart';
import '../services/payment_service.dart';
import 'auth_screens.dart';
import 'booking_flow.dart';

Widget statusChip(String status, String paymentStatus) {
  final paid = paymentStatus == 'paid';
  return Chip(
    avatar: Icon(paid ? Icons.paid : Icons.schedule,
        color: paid ? Colors.green : Colors.orange, size: 16),
    label: Text('$status · $paymentStatus'),
  );
}

/// CUS-10 My Bookings.
class MyBookingsScreen extends StatefulWidget {
  final CustomerRepository repo;
  final SessionStore session;
  const MyBookingsScreen({super.key, required this.repo, required this.session});

  @override
  State<MyBookingsScreen> createState() => MyBookingsScreenState();
}

class MyBookingsScreenState extends State<MyBookingsScreen> {
  String _tab = 'upcoming';
  List<Booking> _items = const [];
  bool _loading = true;
  String? _error;
  int _requestSeq = 0;
  String? _inFlightTab;

  @override
  void initState() {
    super.initState();
    refresh(force: true);
  }

  /// Reloads the active bookings tab. Avoids duplicate concurrent requests for
  /// the same tab unless [force] is true.
  Future<void> refresh({bool force = false}) async {
    final tab = _tab;
    if (!force && _loading && _inFlightTab == tab) return;
    final seq = ++_requestSeq;
    _inFlightTab = tab;
    if (mounted) {
      setState(() {
        _loading = true;
        _error = null;
      });
    }
    try {
      final items = tab == 'upcoming'
          ? await widget.repo.myBookings(statusGroup: 'upcoming', limit: 50)
          : await widget.repo.myBookings(status: tab, limit: 50);
      if (!mounted || seq != _requestSeq) return;
      setState(() {
        _items = items;
        _loading = false;
        _error = null;
        _inFlightTab = null;
      });
    } on ApiException catch (e) {
      if (!mounted || seq != _requestSeq) return;
      setState(() {
        _loading = false;
        _error = e.message;
        _inFlightTab = null;
      });
    } catch (_) {
      if (!mounted || seq != _requestSeq) return;
      setState(() {
        _loading = false;
        _error = 'Something went wrong.';
        _inFlightTab = null;
      });
    }
  }

  void _selectTab(String tab) {
    if (_tab == tab && !_loading && _error == null) return;
    setState(() {
      _tab = tab;
      _items = const [];
      _error = null;
    });
    refresh(force: true);
  }

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.all(12),
          child: SizedBox(
            width: double.infinity,
            child: SegmentedButton<String>(
              showSelectedIcon: false,
              style: ButtonStyle(
                visualDensity: VisualDensity.compact,
                padding: WidgetStateProperty.all(
                  const EdgeInsets.symmetric(horizontal: 8, vertical: 10),
                ),
              ),
              segments: const [
                ButtonSegment(
                  value: 'upcoming',
                  label: Text(
                    'Upcoming',
                    maxLines: 1,
                    softWrap: false,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                ButtonSegment(
                  value: 'completed',
                  label: Text(
                    'Completed',
                    maxLines: 1,
                    softWrap: false,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                ButtonSegment(
                  value: 'cancelled',
                  label: Text(
                    'Cancelled',
                    maxLines: 1,
                    softWrap: false,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
              ],
              selected: {_tab},
              onSelectionChanged: (s) => _selectTab(s.first),
            ),
          ),
        ),
        Expanded(
          child: _buildBody(),
        ),
      ],
    );
  }

  Widget _buildBody() {
    if (_loading) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_error != null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(_error!, textAlign: TextAlign.center),
              const SizedBox(height: 12),
              FilledButton(
                onPressed: () => refresh(force: true),
                child: const Text('Retry'),
              ),
            ],
          ),
        ),
      );
    }
    if (_items.isEmpty) {
      return RefreshIndicator(
        onRefresh: () => refresh(force: true),
        child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.all(24),
          children: [
            const SizedBox(height: 120),
            const Center(child: Text('No bookings yet.')),
            const SizedBox(height: 16),
            Center(
              child: OutlinedButton.icon(
                onPressed: () => refresh(force: true),
                icon: const Icon(Icons.refresh),
                label: const Text('Refresh'),
              ),
            ),
          ],
        ),
      );
    }
    return RefreshIndicator(
      onRefresh: () => refresh(force: true),
      child: ListView.builder(
        padding: const EdgeInsets.all(16),
        itemCount: _items.length,
        itemBuilder: (context, i) {
          final b = _items[i];
          return Card(
            margin: const EdgeInsets.only(bottom: 12),
            child: InkWell(
              borderRadius: BorderRadius.circular(12),
              onTap: () async {
                await Navigator.of(context).push(
                  MaterialPageRoute(
                    builder: (_) => BookingDetailScreen(
                      repo: widget.repo,
                      session: widget.session,
                      bookingId: b.bookingId,
                    ),
                  ),
                );
                if (mounted) refresh(force: true);
              },
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      b.serviceName ?? 'Booking',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    const SizedBox(height: 4),
                    Text(
                      '${b.businessName ?? ''}\n${b.date ?? ''} ${b.startTime ?? ''} (${b.timezone ?? ''})',
                      style: Theme.of(context).textTheme.bodyMedium,
                    ),
                    const SizedBox(height: 8),
                    statusChip(b.status, b.paymentStatus),
                  ],
                ),
              ),
            ),
          );
        },
      ),
    );
  }
}

/// CUS-11 Appointment Details with cancel/reschedule.
class BookingDetailScreen extends StatefulWidget {
  final CustomerRepository repo;
  final SessionStore session;
  final int bookingId;
  final PaymentService? paymentService;
  const BookingDetailScreen({
    super.key,
    required this.repo,
    required this.session,
    required this.bookingId,
    this.paymentService,
  });

  @override
  State<BookingDetailScreen> createState() => _BookingDetailScreenState();
}

class _BookingDetailScreenState extends State<BookingDetailScreen> {
  Booking? _booking;
  String? _error;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final b = await widget.repo.booking(widget.bookingId);
      if (mounted) {
        setState(() {
          _booking = b;
          _error = null;
        });
      }
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  Future<void> _cancel() async {
    final reasonCtrl = TextEditingController();
    final reason = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Cancel appointment'),
        content: TextField(
          controller: reasonCtrl,
          decoration: const InputDecoration(labelText: 'Reason (required)'),
          maxLines: 2,
        ),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('Keep booking')),
          FilledButton(
            onPressed: () {
              final v = reasonCtrl.text.trim();
              if (v.isNotEmpty) Navigator.pop(context, v);
            },
            child: const Text('Cancel booking'),
          ),
        ],
      ),
    );
    if (reason == null || !mounted) return;
    setState(() => _busy = true);
    try {
      await widget.repo.cancelBooking(widget.bookingId, reason);
      await _load();
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _reschedule() async {
    final b = _booking;
    if (b == null) return;
    setState(() => _busy = true);
    try {
      final business = await widget.repo.business(b.businessId);
      final service = await widget.repo.service(b.serviceId);
      if (!mounted) return;
      final picked = await Navigator.of(context).push(
        MaterialPageRoute<({String date, String start})>(
          builder: (_) => SlotSelectScreen(
            repo: widget.repo,
            session: widget.session,
            business: business,
            service: service,
            staffId: b.staffId,
            forReschedule: true,
          ),
        ),
      );
      if (picked == null || !mounted) return;
      await widget.repo.rescheduleBooking(
        b.bookingId,
        appointmentDate: picked.date,
        startTime: picked.start,
        staffId: b.staffId,
        idempotencyKey: ApiClient.newIdempotencyKey(),
      );
      await _load();
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _payNow() async {
    final b = _booking;
    final ps = widget.paymentService;
    if (b == null || ps == null) return;
    setState(() => _busy = true);
    try {
      final result = await ps.payForBooking(b, businessName: b.businessName ?? '');
      if (!mounted) return;
      final msg = switch (result.outcome) {
        OnlinePaymentOutcome.paid => 'Payment verified by server.',
        OnlinePaymentOutcome.failed => 'Payment failed (server-confirmed).',
        OnlinePaymentOutcome.pending => 'Payment is being confirmed.',
        OnlinePaymentOutcome.reconciliation =>
          'Payment under review; manual reconciliation required.',
        OnlinePaymentOutcome.dismissed => 'Payment cancelled.',
        OnlinePaymentOutcome.clientFailed =>
          result.message ?? 'Payment could not be completed.',
      };
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(msg)));
      await _load();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final b = _booking;
    return Scaffold(
      appBar: AppBar(title: const Text('Appointment details')),
      body: SafeArea(
        top: false,
        child: _error != null && b == null
            ? Center(
                child: Padding(
                  padding: const EdgeInsets.all(24),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text(_error!, textAlign: TextAlign.center),
                      const SizedBox(height: 12),
                      FilledButton(
                        onPressed: _load,
                        child: const Text('Retry'),
                      ),
                    ],
                  ),
                ),
              )
            : b == null
                ? const Center(child: CircularProgressIndicator())
                : ListView(
                    padding: const EdgeInsets.fromLTRB(16, 16, 16, 24),
                    children: [
                    Text(b.bookingNumber ?? 'Booking ${b.bookingId}',
                        style: Theme.of(context).textTheme.headlineSmall),
                    const SizedBox(height: 8),
                    Wrap(spacing: 8, children: [
                      statusChip(b.status, b.paymentStatus),
                      if (b.reconciliationRequired)
                        const Chip(
                            avatar: Icon(Icons.fact_check_outlined, size: 16),
                            label: Text('Under review')),
                    ]),
                    const SizedBox(height: 16),
                    _kv('Service', b.serviceName),
                    _kv('Business', b.businessName),
                    _kv('Staff', b.staffName),
                    _kv('Date', b.date),
                    _kv('Time', '${b.startTime ?? ''} – ${b.endTime ?? ''}'),
                    _kv('Timezone', b.timezone),
                    _kv('Total',
                        '${b.currency ?? ''} ${b.totalAmount ?? ''}'.trim()),
                    // Task 5.4 (D4a zero-only scope): Discount and Tax are
                    // always zero in R1; payable comes from the server-side
                    // price snapshot (never recomputed client-side).
                    _kv('Discount',
                        '${b.currency ?? ''} 0.00'.trim()),
                    _kv('Tax', '${b.currency ?? ''} 0.00'.trim()),
                    _kv('Payment option', b.paymentOption),
                    if (b.previousStartDatetime != null ||
                        b.previousEndDatetime != null)
                      _kv('Previous slot (UTC)',
                          '${b.previousStartDatetime ?? '—'} – ${b.previousEndDatetime ?? '—'}'),
                    if (b.holdExpiresAt != null)
                      _kv('Hold until (UTC)', b.holdExpiresAt),
                    if (b.cancellationReason != null)
                      _kv('Cancellation reason', b.cancellationReason),
                    if (b.answers.isNotEmpty) ...[
                      const SizedBox(height: 16),
                      const Text('Your answers',
                          style: TextStyle(fontWeight: FontWeight.bold)),
                      ...b.answers.map((a) => ListTile(
                            dense: true,
                            title: Text('Q${a['question_id']}'),
                            subtitle: Text('${a['value']}'),
                          )),
                    ],
                    if (_error != null) ...[
                      const SizedBox(height: 12),
                      Text(_error!,
                          style: TextStyle(
                              color: Theme.of(context).colorScheme.error)),
                    ],
                    const SizedBox(height: 24),
                    if (b.status == 'pending_payment' &&
                        b.paymentOption == 'online' &&
                        widget.paymentService != null)
                      FilledButton(
                        onPressed: _busy ? null : _payNow,
                        child: const Text('Pay now'),
                      ),
                    if (b.rescheduleEligible)
                      OutlinedButton(
                        onPressed: _busy ? null : _reschedule,
                        child: const Text('Reschedule'),
                      ),
                    if (b.cancellationEligible)
                      TextButton(
                        onPressed: _busy ? null : _cancel,
                        style: TextButton.styleFrom(
                            foregroundColor:
                                Theme.of(context).colorScheme.error),
                        child: const Text('Cancel appointment'),
                      ),
                    const SizedBox(height: 8),
                  ],
                ),
      ),
    );
  }

  Widget _kv(String label, String? value) => value == null || value.isEmpty
      ? const SizedBox.shrink()
      : ListTile(dense: true, title: Text(label), subtitle: Text(value));
}

/// CUS-12 Notifications inbox (in-app; push deferred).
class NotificationsScreen extends StatefulWidget {
  final CustomerRepository repo;
  final SessionStore session;
  final ValueChanged<int>? onUnreadChanged;
  const NotificationsScreen({
    super.key,
    required this.repo,
    required this.session,
    this.onUnreadChanged,
  });

  @override
  State<NotificationsScreen> createState() => _NotificationsScreenState();
}

class _NotificationsScreenState extends State<NotificationsScreen> {
  List<AppNotification> _items = const [];
  bool _loading = true;
  String? _error;
  bool _unreadOnly = false;
  bool _markingAll = false;
  final Set<int> _busyIds = {};
  int _requestSeq = 0;

  @override
  void initState() {
    super.initState();
    _refresh();
  }

  void _emitUnread(List<AppNotification> items) {
    if (widget.onUnreadChanged == null) return;
    if (_unreadOnly) {
      widget.onUnreadChanged!(items.length);
    } else {
      widget.onUnreadChanged!(items.where((n) => !n.isRead).length);
    }
  }

  Future<void> _refresh() async {
    final seq = ++_requestSeq;
    final unreadOnly = _unreadOnly;
    if (mounted) {
      setState(() {
        _loading = true;
        _error = null;
      });
    }
    try {
      final items =
          await widget.repo.notifications(unreadOnly: unreadOnly, limit: 50);
      if (!mounted || seq != _requestSeq) return;
      setState(() {
        _items = items;
        _loading = false;
        _error = null;
      });
      _emitUnread(items);
    } on ApiException catch (e) {
      if (!mounted || seq != _requestSeq) return;
      setState(() {
        _loading = false;
        _error = e.message;
      });
    } catch (_) {
      if (!mounted || seq != _requestSeq) return;
      setState(() {
        _loading = false;
        _error = 'Something went wrong.';
      });
    }
  }

  AppNotification _copyRead(AppNotification n) => AppNotification(
        id: n.id,
        type: n.type,
        title: n.title,
        body: n.body,
        isRead: true,
        createdAt: n.createdAt,
        bookingId: n.bookingId,
        bookingNumber: n.bookingNumber,
      );

  Future<void> _open(AppNotification n) async {
    if (_busyIds.contains(n.id)) return;
    setState(() => _busyIds.add(n.id));
    try {
      if (!n.isRead) {
        final updated = await widget.repo.markRead(n.id);
        if (!mounted) return;
        final readItem = updated.id == n.id ? updated : _copyRead(n);
        final nextItems = _unreadOnly
            ? _items.where((item) => item.id != n.id).toList()
            : _items
                .map((item) => item.id == n.id ? readItem : item)
                .toList();
        setState(() => _items = nextItems);
        _emitUnread(nextItems);
      }
      if (!mounted) return;
      final bookingId = n.bookingId;
      if (bookingId != null && bookingId > 0) {
        await Navigator.of(context).push(MaterialPageRoute(
          builder: (_) => BookingDetailScreen(
            repo: widget.repo,
            session: widget.session,
            bookingId: bookingId,
          ),
        ));
        if (mounted) await _refresh();
      }
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(e.message)));
      }
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Could not update notification.')),
        );
      }
    } finally {
      if (mounted) setState(() => _busyIds.remove(n.id));
    }
  }

  Future<void> _markAll() async {
    if (_markingAll) return;
    setState(() => _markingAll = true);
    try {
      await widget.repo.markAllRead();
      if (!mounted) return;
      final nextItems = _unreadOnly
          ? <AppNotification>[]
          : _items.map(_copyRead).toList();
      setState(() => _items = nextItems);
      _emitUnread(nextItems);
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(e.message)));
      }
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Could not mark notifications read.')),
        );
      }
    } finally {
      if (mounted) setState(() => _markingAll = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Notifications'),
        actions: [
          TextButton(
            onPressed: _markingAll ? null : _markAll,
            child: const Text('Mark all read'),
          ),
        ],
      ),
      body: SafeArea(
        top: false,
        child: Column(
          children: [
            SwitchListTile(
              title: const Text('Unread only'),
              value: _unreadOnly,
              onChanged: (v) {
                setState(() => _unreadOnly = v);
                _refresh();
              },
            ),
            Expanded(child: _buildBody()),
          ],
        ),
      ),
    );
  }

  Widget _buildBody() {
    if (_loading) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_error != null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(_error!, textAlign: TextAlign.center),
              const SizedBox(height: 12),
              FilledButton(
                onPressed: _refresh,
                child: const Text('Retry'),
              ),
            ],
          ),
        ),
      );
    }
    if (_items.isEmpty) {
      return RefreshIndicator(
        onRefresh: _refresh,
        child: ListView(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.all(24),
          children: [
            const SizedBox(height: 120),
            const Center(child: Text('All caught up.')),
            const SizedBox(height: 16),
            Center(
              child: OutlinedButton.icon(
                onPressed: _refresh,
                icon: const Icon(Icons.refresh),
                label: const Text('Refresh'),
              ),
            ),
          ],
        ),
      );
    }
    return RefreshIndicator(
      onRefresh: _refresh,
      child: ListView.builder(
        padding: const EdgeInsets.all(16),
        itemCount: _items.length,
        itemBuilder: (context, i) {
          final n = _items[i];
          final busy = _busyIds.contains(n.id);
          return Card(
            child: ListTile(
              enabled: !busy,
              leading: Icon(
                  n.isRead
                      ? Icons.notifications_none
                      : Icons.notifications_active,
                  color: n.isRead
                      ? null
                      : Theme.of(context).colorScheme.primary),
              title: Text(n.title),
              subtitle: Text(n.body),
              trailing: n.isRead
                  ? null
                  : const Icon(Icons.fiber_manual_record, size: 10),
              onTap: busy ? null : () => _open(n),
            ),
          );
        },
      ),
    );
  }
}

/// CUS-13 Profile + CUS-14 Edit + CUS-16 Help.
class ProfileScreen extends StatefulWidget {
  final CustomerRepository repo;
  final SessionStore session;
  final VoidCallback? onShowBookings;
  const ProfileScreen(
      {super.key, required this.repo, required this.session, this.onShowBookings});

  @override
  State<ProfileScreen> createState() => _ProfileScreenState();
}

class _ProfileScreenState extends State<ProfileScreen> {
  Customer? _me;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final me = await widget.repo.me();
      if (mounted) setState(() => _me = me);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  Future<void> _logout({bool all = false}) async {
    final deviceId = await widget.session.deviceId;
    if (deviceId != null) {
      try {
        await widget.repo.deleteDevice(deviceId);
      } catch (_) {
        // Best-effort deregistration (FCM deferred; see §6.3 flow).
      }
    }
    if (all) {
      await widget.repo.logoutAll();
    } else {
      await widget.repo.logout();
    }
    await widget.session.clearSession();
    // Logout: clear cached images so the previous account's images
    // cannot be reused.
    await clearImageCache();
    if (!mounted) return;
    Navigator.of(context).pushAndRemoveUntil(
      MaterialPageRoute(
          builder: (_) =>
              LoginScreen(repo: widget.repo, session: widget.session)),
      (r) => false,
    );
  }

  @override
  Widget build(BuildContext context) {
    final me = _me;
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        CircleAvatar(
          radius: 36,
          child: Text((me?.name.isNotEmpty ?? false)
              ? me!.name.characters.first
              : '?'),
        ),
        const SizedBox(height: 12),
        Center(
            child: Text(me?.name ?? '',
                style: Theme.of(context).textTheme.titleLarge)),
        Center(child: Text(me?.mobileNumber ?? '')),
        if (_error != null)
          Padding(
            padding: const EdgeInsets.only(top: 12),
            child: Text(_error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ),
        const SizedBox(height: 24),
        ListTile(
          leading: const Icon(Icons.edit_outlined),
          title: const Text('Edit Profile'),
          trailing: const Icon(Icons.chevron_right),
          onTap: me == null
              ? null
              : () async {
                  final changed = await Navigator.of(context).push<bool>(
                    MaterialPageRoute(
                        builder: (_) => EditProfileScreen(
                            repo: widget.repo, customer: me)),
                  );
                  if (changed == true) _load();
                },
        ),
        ListTile(
          leading: const Icon(Icons.calendar_month_outlined),
          title: const Text('My Bookings'),
          trailing: const Icon(Icons.chevron_right),
          onTap: widget.onShowBookings,
        ),
        ListTile(
          leading: const Icon(Icons.help_outline),
          title: const Text('Help & Support'),
          trailing: const Icon(Icons.chevron_right),
          onTap: () => Navigator.of(context).push(MaterialPageRoute(
            builder: (_) => const HelpScreen(),
          )),
        ),
        const Divider(height: 32),
        ListTile(
          leading: const Icon(Icons.logout),
          title: const Text('Logout'),
          onTap: () => _logout(),
        ),
        ListTile(
          leading: const Icon(Icons.devices_other_outlined),
          title: const Text('Logout all devices'),
          subtitle: const Text('Revokes every session for this account.'),
          onTap: () => _logout(all: true),
        ),
      ],
    );
  }
}

class EditProfileScreen extends StatefulWidget {
  final CustomerRepository repo;
  final Customer customer;
  const EditProfileScreen(
      {super.key, required this.repo, required this.customer});

  @override
  State<EditProfileScreen> createState() => _EditProfileScreenState();
}

class _EditProfileScreenState extends State<EditProfileScreen> {
  late final _name = TextEditingController(text: widget.customer.name);
  late final _email = TextEditingController(text: widget.customer.email ?? '');
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _name.dispose();
    _email.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.repo.updateMe(
        name: _name.text.trim(),
        email: _email.text.trim().isEmpty ? null : _email.text.trim(),
      );
      if (mounted) Navigator.of(context).pop(true);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Edit Profile')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          TextField(
            controller: _name,
            decoration: const InputDecoration(labelText: 'Name'),
          ),
          const SizedBox(height: 16),
          TextField(
            controller: _email,
            keyboardType: TextInputType.emailAddress,
            decoration: const InputDecoration(labelText: 'Email'),
          ),
          const SizedBox(height: 16),
          TextField(
            controller: TextEditingController(text: widget.customer.mobileNumber),
            enabled: false,
            decoration: const InputDecoration(
                labelText: 'Mobile number',
                helperText: 'Mobile number cannot be changed here.'),
          ),
          if (_error != null) ...[
            const SizedBox(height: 12),
            Text(_error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ],
          const SizedBox(height: 24),
          FilledButton(
            onPressed: _busy ? null : _save,
            child: Text(_busy ? 'Saving…' : 'Save'),
          ),
        ],
      ),
    );
  }
}

/// CUS-16 Help & Support (static; support contacts are PO-configured later).
class HelpScreen extends StatelessWidget {
  const HelpScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Help & Support')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: const [
          Text('Booking help',
              style: TextStyle(fontWeight: FontWeight.bold)),
          SizedBox(height: 8),
          Text(
              'Your bookings, cancellations and notifications are managed from the '
              'Bookings and Notifications tabs. Payment status is always confirmed '
              'by the server — local payment screens never mark a booking paid.'),
          SizedBox(height: 16),
          Text('Support contact details will be announced by the business.'),
        ],
      ),
    );
  }
}
