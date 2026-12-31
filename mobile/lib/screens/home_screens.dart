import 'package:flutter/material.dart';

import '../core/api_client.dart';
import '../core/app_image.dart';
import '../core/location_service.dart';
import '../core/session_store.dart';
import '../data/repositories.dart';
import '../models/models.dart';
import 'account_screens.dart';
import 'auth_screens.dart';
import 'booking_flow.dart';

/// Single category identity shared by Home and Explore: the backend's
/// normalized aggregate key (`strip().lower()`), falling back to the
/// normalized display name when the server omits `key`.
String categoryKeyOf(Category c) => (c.key ?? c.name).trim().toLowerCase();

/// Pushes the customer home shell, optionally replacing the stack (post-login).
void goHome(
  BuildContext context,
  CustomerRepository repo,
  SessionStore session, {
  bool replace = false,
}) {
  final route = MaterialPageRoute(
    builder: (_) => HomeShell(repo: repo, session: session),
  );
  if (replace) {
    Navigator.of(context).pushAndRemoveUntil(route, (r) => false);
  } else {
    Navigator.of(context).push(route);
  }
}

/// Bottom-nav customer shell (CUS-01 Home, CUS-02 Explore, CUS-10 My
/// Bookings, CUS-13 Profile). Guest browsing covers public tabs only.
class HomeShell extends StatefulWidget {
  final CustomerRepository repo;
  final SessionStore session;
  const HomeShell({super.key, required this.repo, required this.session});

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  final _bookingsKey = GlobalKey<MyBookingsScreenState>();
  int _tab = 0;
  int _unread = 0;

  @override
  void initState() {
    super.initState();
    _refreshUnread();
  }

  Future<void> _refreshUnread() async {
    if (await widget.session.accessToken == null) return;
    try {
      final items = await widget.repo.notifications(limit: 50);
      if (!mounted) return;
      setState(() => _unread = items.where((n) => !n.isRead).length);
    } catch (_) {
      // Bell badge is best-effort; inbox screen surfaces errors.
    }
  }

  void _onUnreadChanged(int count) {
    if (!mounted) return;
    setState(() => _unread = count);
  }

  Future<void> _openNotifications() async {
    await Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => NotificationsScreen(
          repo: widget.repo,
          session: widget.session,
          onUnreadChanged: _onUnreadChanged,
        ),
      ),
    );
    _refreshUnread();
  }

  @override
  Widget build(BuildContext context) {
    final pages = [
      HomeScreen(repo: widget.repo, session: widget.session),
      ExploreScreen(repo: widget.repo, session: widget.session),
      MyBookingsScreen(
        key: _bookingsKey,
        repo: widget.repo,
        session: widget.session,
      ),
      ProfileScreen(
        repo: widget.repo,
        session: widget.session,
        onShowBookings: () {
          setState(() => _tab = 2);
          _bookingsKey.currentState?.refresh();
        },
      ),
    ];
    return Scaffold(
      appBar: AppBar(
        title: const Text('Appointment Booking'),
        actions: [
          IconButton(
            tooltip: 'Notifications',
            onPressed: _openNotifications,
            icon: Badge(
              isLabelVisible: _unread > 0,
              label: Text('$_unread'),
              child: const Icon(Icons.notifications_none),
            ),
          ),
        ],
      ),
      body: IndexedStack(index: _tab, children: pages),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tab,
        onDestinationSelected: (i) async {
          if (i >= 2 && !await ensureLoggedIn(context, widget.session)) return;
          if (!mounted) return;
          setState(() => _tab = i);
          if (i == 0) _refreshUnread();
          if (i == 2) _bookingsKey.currentState?.refresh();
        },
        destinations: const [
          NavigationDestination(icon: Icon(Icons.home_outlined), label: 'Home'),
          NavigationDestination(icon: Icon(Icons.search), label: 'Explore'),
          NavigationDestination(
            icon: Icon(Icons.calendar_month_outlined),
            label: 'Bookings',
          ),
          NavigationDestination(
            icon: Icon(Icons.person_outline),
            label: 'Profile',
          ),
        ],
      ),
    );
  }
}

class _AsyncList<T> extends StatefulWidget {
  final Future<List<T>> Function() loader;
  final Widget Function(BuildContext, T) itemBuilder;
  final String emptyMessage;
  const _AsyncList({
    required this.loader,
    required this.itemBuilder,
    required this.emptyMessage,
  });

  @override
  State<_AsyncList<T>> createState() => _AsyncListState<T>();
}

class _AsyncListState<T> extends State<_AsyncList<T>> {
  late Future<List<T>> _future;
  @override
  void initState() {
    super.initState();
    _future = widget.loader();
  }

  Future<void> _reload() async => setState(() => _future = widget.loader());

  @override
  Widget build(BuildContext context) {
    return FutureBuilder<List<T>>(
      future: _future,
      builder: (context, snap) {
        if (snap.connectionState == ConnectionState.waiting) {
          return const Center(child: CircularProgressIndicator());
        }
        if (snap.hasError) {
          final e = snap.error;
          return Center(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(e is ApiException ? e.message : 'Something went wrong.'),
                const SizedBox(height: 12),
                FilledButton(onPressed: _reload, child: const Text('Retry')),
        ],
      ),
    );
        }
        final items = snap.data ?? const [];
        if (items.isEmpty) return Center(child: Text(widget.emptyMessage));
        return RefreshIndicator(
          onRefresh: () async {
            await _reload();
            await _future;
          },
          child: ListView.builder(
            padding: const EdgeInsets.all(16),
            itemCount: items.length,
            itemBuilder: (context, i) => widget.itemBuilder(context, items[i]),
          ),
        );
      },
    );
  }
}

Widget businessCard(
  BuildContext context,
  Business b,
  VoidCallback onTap, {
  String? subtitleSuffix,
}) {
  return Card(
    margin: const EdgeInsets.only(bottom: 12),
    child: ListTile(
      onTap: onTap,
      leading: AppAvatar(
        url: b.logoUrl,
        fallbackChild: const Icon(Icons.storefront),
      ),
      title: Text(b.name),
      subtitle: Text(
        [
          if (b.city != null) b.city!,
          if (b.timezone != null) b.timezone!,
          if (subtitleSuffix != null) subtitleSuffix,
        ].join(' · '),
      ),
      trailing: const Icon(Icons.chevron_right),
    ),
  );
}

/// Server-paginated list: loads one page at a time, appends on "Load more"
/// (or as the user scrolls), and handles loading / error / empty states.
/// Pagination totals are computed server-side after all active filters, so
/// this never filters a partial page on the client.
class _PagedList<T> extends StatefulWidget {
  final Future<Paged<T>> Function(int offset) loader;
  final Widget Function(BuildContext, T) itemBuilder;
  final String emptyMessage;
  const _PagedList({
    required this.loader,
    required this.itemBuilder,
    required this.emptyMessage,
  });

  @override
  State<_PagedList<T>> createState() => _PagedListState<T>();
}

class _PagedListState<T> extends State<_PagedList<T>> {
  final List<T> _items = [];
  bool _loading = false;
  bool _loadingMore = false;
  bool _hasMore = true;
  String? _error;
  int _gen = 0;

  @override
  void initState() {
    super.initState();
    _loadNext(reset: true);
  }

  Future<void> _loadNext({bool reset = false}) async {
    if (_loading || _loadingMore) return;
    final gen = ++_gen;
    setState(() {
      if (reset) {
        _items.clear();
        _hasMore = true;
        _loading = true;
      } else {
        _loadingMore = true;
      }
      _error = null;
    });
    try {
      final page = await widget.loader(reset ? 0 : _items.length);
      if (!mounted || gen != _gen) return;
      setState(() {
        _items.addAll(page.items);
        final total = page.total;
        _hasMore = total != null
            ? _items.length < total
            : page.items.length >= page.limit && page.items.isNotEmpty;
        _loading = false;
        _loadingMore = false;
      });
    } catch (e) {
      if (!mounted || gen != _gen) return;
      setState(() {
        _loading = false;
        _loadingMore = false;
        _error = e is ApiException ? e.message : 'Something went wrong.';
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_loading && _items.isEmpty) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_error != null && _items.isEmpty) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(_error!),
            const SizedBox(height: 12),
            FilledButton(
              onPressed: () => _loadNext(reset: true),
              child: const Text('Retry'),
            ),
          ],
        ),
      );
    }
    if (_items.isEmpty) return Center(child: Text(widget.emptyMessage));
    return ListView.builder(
      padding: const EdgeInsets.all(16),
      itemCount: _items.length + (_hasMore || _error != null ? 1 : 0),
      itemBuilder: (context, i) {
        if (i < _items.length) {
          return widget.itemBuilder(context, _items[i]);
        }
        if (_error != null) {
          return Center(
            child: TextButton(
              onPressed: () => _loadNext(),
              child: Text('Retry loading more (${_error!})'),
            ),
          );
        }
        return Center(
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 8),
            child: _loadingMore
                ? const CircularProgressIndicator(strokeWidth: 2)
                : TextButton(
                    key: const ValueKey('load-more'),
                    onPressed: () => _loadNext(),
                    child: const Text('Load more'),
                  ),
          ),
        );
      },
    );
  }
}

/// CUS-01 Home: greeting, search entry, categories, upcoming booking,
/// featured businesses.
class HomeScreen extends StatefulWidget {
  final CustomerRepository repo;
  final SessionStore session;
  const HomeScreen({super.key, required this.repo, required this.session});

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  String? _name;
  Booking? _upcoming;
  List<Category> _categories = const [];
  bool _catLoading = false;
  String? _catError;
  List<ServiceItem> _services = const [];
  List<Business> _businesses = const [];
  bool _servicesLoading = false;
  String? _servicesError;
  bool _businessesLoading = false;
  String? _businessesError;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    // Categories are public (auth: false), so they must load for guests
    // too. Only the profile / upcoming-booking section needs a token;
    // guests skip those authenticated calls entirely.
    if (await widget.session.accessToken != null) {
      try {
        final me = await widget.repo.me();
        final upcoming = await widget.repo.myBookings(
          statusGroup: 'upcoming',
          limit: 1,
        );
        if (!mounted) return;
        setState(() {
          _name = me.name;
          _upcoming = upcoming.isEmpty ? null : upcoming.first;
        });
      } catch (_) {
        // Guest / expired handled by interceptor + login prompts elsewhere.
      }
    }
    // Independent public loads run together.
    await Future.wait<void>([_loadCategories(), _loadBusinesses()]);
    // Services are driven by the first available category (no global
    // "all services" endpoint exists without a category/business filter).
    if (!mounted) return;
    if (_categories.isNotEmpty) {
      await _loadServices(_categories.first.name);
    }
  }

  Future<void> _loadCategories() async {
    if (!mounted) return;
    setState(() => _catLoading = true);
    try {
      // Paged: loads every aggregate category (no 20/100 cap), dedupes by
      // normalized key, stops on empty page / bad meta.total / maxPages.
      final cats = await widget.repo.allCategories();
      if (!mounted) return;
      setState(() {
        _categories = cats;
        _catLoading = false;
        _catError = null;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _catLoading = false;
        _catError = e is ApiException
            ? e.message
            : 'Failed to load categories.';
      });
    }
  }

  Future<void> _reloadCategories() async => _loadCategories();

  Future<void> _loadBusinesses() async {
    if (!mounted) return;
    setState(() => _businessesLoading = true);
    try {
      final biz = await widget.repo.businesses(limit: 20);
      if (!mounted) return;
      setState(() {
        _businesses = biz;
        _businessesLoading = false;
        _businessesError = null;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _businessesLoading = false;
        _businessesError = e is ApiException
            ? e.message
            : 'Failed to load businesses.';
      });
    }
  }

  Future<void> _loadServices(String category) async {
    if (!mounted) return;
    setState(() => _servicesLoading = true);
    try {
      final svcs = await widget.repo.servicesByCategory(
        category: category,
        limit: 8,
      );
      if (!mounted) return;
      setState(() {
        _services = svcs;
        _servicesLoading = false;
        _servicesError = null;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _servicesLoading = false;
        _servicesError = e is ApiException
            ? e.message
            : 'Failed to load services.';
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: ListView(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 8),
        children: [
          // Compact greeting row.
          Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text(
                      _name == null ? 'Welcome' : 'Hello, $_name',
                      style: Theme.of(context).textTheme.titleLarge,
                    ),
                    const SizedBox(height: 2),
                    Text(
                      'Find a business and book your appointment.',
                      style: TextStyle(
                        color: Theme.of(context).colorScheme.onSurfaceVariant,
                        fontSize: 13,
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          // Home search bar -> Explore search.
          _HomeSearchBar(
            onTap: () => Navigator.of(context).push(
              MaterialPageRoute(
                builder: (_) => ExploreScreen(
                  repo: widget.repo,
                  session: widget.session,
                ),
              ),
            ),
          ),
          const SizedBox(height: 16),
          // Upcoming appointment card (preserved).
          if (_upcoming != null) ...[
            Card(
              child: ListTile(
                leading: const Icon(Icons.event_available),
                title: Text(_upcoming!.serviceName ?? 'Upcoming appointment'),
                subtitle: Text(
                  '${_upcoming!.date ?? ''} ${_upcoming!.startTime ?? ''} · ${_upcoming!.status}',
                ),
                trailing: const Icon(Icons.chevron_right),
                onTap: () => Navigator.of(context).push(
                  MaterialPageRoute(
                    builder: (_) => BookingDetailScreen(
                      repo: widget.repo,
                      session: widget.session,
                      bookingId: _upcoming!.bookingId,
                    ),
                  ),
                ),
              ),
            ),
            const SizedBox(height: 16),
          ],
          // Service Categories section.
          _sectionHeader(
            context,
            title: 'Service Categories',
            seeAll: 'See All',
            onSeeAll: () => Navigator.of(context).push(
              MaterialPageRoute(
                builder: (_) => ExploreScreen(
                  repo: widget.repo,
                  session: widget.session,
                ),
              ),
            ),
          ),
          const SizedBox(height: 10),
          _catLoading
              ? const SizedBox(
                  height: 110,
                  child: Center(child: CircularProgressIndicator()),
                )
              : _catError != null
              ? _errorState(_catError!, _reloadCategories)
              : _categories.isEmpty
              ? const Center(child: Text('No categories available.'))
              : SizedBox(
                  height: 120,
                  child: ListView(
                    scrollDirection: Axis.horizontal,
                    padding: const EdgeInsets.symmetric(horizontal: 2),
                    children: _categories
                        .map(
                          (c) => CategoryCard(
                            category: c,
                            onTap: () => Navigator.of(context).push(
                              MaterialPageRoute(
                                builder: (_) => ExploreScreen(
                                  repo: widget.repo,
                                  session: widget.session,
                                  initialCategory: categoryKeyOf(c),
                                ),
                              ),
                            ),
                          ),
                        )
                        .toList(),
                  ),
                ),
          const SizedBox(height: 20),
          // Explore Services section.
          _sectionHeader(
            context,
            title: 'Explore Services',
            seeAll: null,
            onSeeAll: null,
          ),
          const SizedBox(height: 10),
          _servicesLoading
              ? const SizedBox(
                  height: 170,
                  child: Center(child: CircularProgressIndicator()),
                )
              : _servicesError != null
              ? _errorState(_servicesError!, _load)
              : _services.isEmpty
              ? const Center(child: Text('No services available.'))
              : SizedBox(
                  height: 190,
                  child: ListView(
                    scrollDirection: Axis.horizontal,
                    padding: const EdgeInsets.symmetric(horizontal: 4),
                    children: _services
                        .map(
                          (s) => HomeServiceCard(
                            service: s,
                            onTap: () {
                              final b = Business(
                                id: s.businessId,
                                name: s.businessName ?? 'Business',
                                logoUrl: null,
                                coverImageUrl: null,
                              );
                              Navigator.of(context).push(
                                MaterialPageRoute(
                                  builder: (_) => ServiceDetailScreen(
                                    repo: widget.repo,
                                    session: widget.session,
                                    service: s,
                                    business: b,
                                  ),
                                ),
                              );
                            },
                          ),
                        )
                        .toList(),
                  ),
                ),
          const SizedBox(height: 20),
          // Discover Businesses section.
          _sectionHeader(
            context,
            title: 'Discover Businesses',
            seeAll: null,
            onSeeAll: null,
          ),
          const SizedBox(height: 10),
          _businessesLoading
              ? const SizedBox(
                  height: 190,
                  child: Center(child: CircularProgressIndicator()),
                )
              : _businessesError != null
              ? _errorState(_businessesError!, _loadBusinesses)
              : _businesses.isEmpty
              ? const Center(child: Text('No businesses available yet.'))
              : SizedBox(
                  height: 190,
                  child: ListView(
                    scrollDirection: Axis.horizontal,
                    padding: const EdgeInsets.symmetric(horizontal: 4),
                    children: _businesses
                        .map(
                          (b) => HomeBusinessCard(
                            business: b,
                            onTap: () => Navigator.of(context).push(
                              MaterialPageRoute(
                                builder: (_) => BusinessDetailScreen(
                                  repo: widget.repo,
                                  session: widget.session,
                                  businessId: b.id,
                                ),
                              ),
                            ),
                          ),
                        )
                        .toList(),
                  ),
                ),
        ],
      ),
    );
  }

  Widget _sectionHeader(
    BuildContext context, {
    required String title,
    String? seeAll,
    VoidCallback? onSeeAll,
  }) {
    return Row(
      children: [
        Expanded(
          child: Text(
            title,
            style: Theme.of(context).textTheme.titleMedium?.copyWith(
              fontWeight: FontWeight.w700,
            ),
          ),
        ),
        if (seeAll != null && onSeeAll != null)
          TextButton(
            onPressed: onSeeAll,
            child: Text(seeAll),
          ),
      ],
    );
  }

  Widget _errorState(String message, VoidCallback onRetry) {
    return Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(
            message,
            textAlign: TextAlign.center,
            style: TextStyle(
              color: Theme.of(context).colorScheme.error,
            ),
          ),
          const SizedBox(height: 8),
          FilledButton(onPressed: onRetry, child: const Text('Retry')),
        ],
      ),
    );
  }
}

/// Category-specific fallback icon when the backend provides no image.
///
/// The v1 aggregate API returns `image_url: null`, so every category would
/// otherwise show the identical generic glyph. This helper draws a distinct,
/// identity-relevant fallback from the category key/name so the strip looks
/// intentional rather than repetitive. Real images are used whenever the
/// authenticated image endpoint supplies them.
IconData homeCategoryFallbackIcon(Category c) {
  final k = (c.key ?? c.name).trim().toLowerCase();
  final n = c.name.toLowerCase();
  final combined = '$k $n';
  if (combined.contains('hair') ||
      combined.contains('cut') ||
      combined.contains('barber') ||
      combined.contains('grooming')) {
    return Icons.cut;
  }
  if (combined.contains('nail')) {
    return Icons.person_outline;
  }
  if (combined.contains('facial') ||
      combined.contains('skin') ||
      combined.contains('skincare') ||
      combined.contains('spa') ||
      combined.contains('ayurveda')) {
    return Icons.spa;
  }
  if (combined.contains('makeup')) {
    return Icons.face;
  }
  if (combined.contains('bridal') || combined.contains('wedding')) {
    return Icons.person_outline;
  }
  if (combined.contains('massage')) {
    return Icons.spa;
  }
  if (combined.contains('fitness') || combined.contains('gym')) {
    return Icons.fitness_center;
  }
  if (combined.contains('dental')) {
    return Icons.medical_services;
  }
  if (combined.contains('consult')) {
    return Icons.contact_support;
  }
  return Icons.category_outlined;
}

/// Prominent home search bar. Tapping navigates to the existing Explore
/// search screen (no duplicate search logic is introduced).
class _HomeSearchBar extends StatelessWidget {
  final VoidCallback onTap;
  const _HomeSearchBar({required this.onTap});

  @override
  Widget build(BuildContext context) {
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(14),
      child: Container(
        height: 50,
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 2),
        decoration: BoxDecoration(
          color: Theme.of(context).colorScheme.surfaceContainerHighest,
          borderRadius: BorderRadius.circular(14),
          border: Border.all(
            color: Theme.of(context).colorScheme.outlineVariant,
            width: 1,
          ),
        ),
        child: Row(
          children: [
            Icon(
              Icons.search,
              size: 20,
              color: Theme.of(context).colorScheme.onSurfaceVariant,
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Text(
                'Search services, salons, businesses...',
                style: TextStyle(
                  color: Theme.of(context).colorScheme.onSurfaceVariant,
                  fontSize: 14,
                ),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Service card for the "Explore Services" horizontal row.
class HomeServiceCard extends StatelessWidget {
  final ServiceItem service;
  final VoidCallback onTap;
  const HomeServiceCard({
    super.key,
    required this.service,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return GestureDetector(
      onTap: onTap,
      child: Container(
        width: 158,
        margin: const EdgeInsets.only(right: 10),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            ClipRRect(
              borderRadius: BorderRadius.circular(14),
              child: AppImage(
                url: service.imageUrl,
                width: 158,
                height: 100,
                fit: BoxFit.cover,
                fallback: Container(
                  width: 158,
                  height: 100,
                  color: scheme.surfaceContainerHighest,
                  alignment: Alignment.center,
                  child: Icon(
                    Icons.image_outlined,
                    size: 32,
                    color: scheme.onSurfaceVariant,
                  ),
                ),
              ),
            ),
            const SizedBox(height: 8),
            Text(
              service.name,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(
                fontSize: 13,
                fontWeight: FontWeight.w700,
                height: 1.2,
              ),
            ),
            const SizedBox(height: 4),
            if (service.businessName != null)
              Text(
                service.businessName!,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(
                  fontSize: 11,
                  color: scheme.onSurfaceVariant,
                ),
              ),
            const SizedBox(height: 6),
            Row(
              crossAxisAlignment: CrossAxisAlignment.center,
              children: [
                if (service.price != null)
                  Flexible(
                    child: Text(
                      '${service.currency ?? ''} ${service.price}'.trim(),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                if (service.price != null &&
                    service.durationMinutes != null)
                  const SizedBox(width: 6),
                if (service.durationMinutes != null)
                  Flexible(
                    child: Text(
                      '${service.durationMinutes} min',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontSize: 11,
                        color: scheme.onSurfaceVariant,
                      ),
                    ),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

/// Business card for the "Discover Businesses" horizontal row.
class HomeBusinessCard extends StatelessWidget {
  final Business business;
  final VoidCallback onTap;
  const HomeBusinessCard({
    super.key,
    required this.business,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return GestureDetector(
      onTap: onTap,
      child: Container(
        width: 158,
        margin: const EdgeInsets.only(right: 10),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            ClipRRect(
              borderRadius: BorderRadius.circular(14),
              child: AppImage(
                url: business.coverImageUrl ?? business.logoUrl,
                width: 158,
                height: 100,
                fit: BoxFit.cover,
                fallback: Container(
                  width: 158,
                  height: 100,
                  color: scheme.surfaceContainerHighest,
                  alignment: Alignment.center,
                  child: Icon(
                    Icons.storefront,
                    size: 32,
                    color: scheme.onSurfaceVariant,
                  ),
                ),
              ),
            ),
            const SizedBox(height: 8),
            Text(
              business.name,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(
                fontSize: 13,
                fontWeight: FontWeight.w700,
                height: 1.2,
              ),
            ),
            const SizedBox(height: 4),
            if (business.city != null)
              Row(
                children: [
                  Icon(
                    Icons.location_on_outlined,
                    size: 12,
                    color: scheme.onSurfaceVariant,
                  ),
                  const SizedBox(width: 4),
                  Expanded(
                    child: Text(
                      business.city!,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontSize: 11,
                        color: scheme.onSurfaceVariant,
                      ),
                    ),
                  ),
                ],
              ),
            if (business.distanceKm != null) ...[
              const SizedBox(height: 4),
              Text(
                '${business.distanceKm!.toStringAsFixed(1)} km',
                style: TextStyle(
                  fontSize: 11,
                  color: scheme.onSurfaceVariant,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

/// Category card for the horizontal slider.
class CategoryCard extends StatelessWidget {
  final Category category;
  final VoidCallback onTap;
  const CategoryCard({super.key, required this.category, required this.onTap});

  /// Generic fallback glyph shown when the category has no usable image
  /// (the v1 aggregate API returns `image_url: null`).
  static const fallbackIcon = Icons.category_outlined;

  @override
  Widget build(BuildContext context) {
    final ts = MediaQuery.textScalerOf(context).scale(1.0);
    final showBusinessCount = category.businessCount != null && ts <= 1.25;

    return GestureDetector(
      onTap: onTap,
      child: Container(
        width: 88,
        margin: const EdgeInsets.only(right: 10),
        child: Card(
          margin: EdgeInsets.zero,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 8),
            child: Column(
              mainAxisSize: MainAxisSize.max,
              crossAxisAlignment: CrossAxisAlignment.center,
              children: [
                ClipRRect(
                  borderRadius: BorderRadius.circular(10),
                  child: AppImage(
                    url: category.imageUrl,
                    width: 40,
                    height: 40,
                    fallback: Container(
                      width: 40,
                      height: 40,
                      color: Theme.of(context).colorScheme.primaryContainer,
                      alignment: Alignment.center,
                      child: Icon(
                        homeCategoryFallbackIcon(category),
                        size: 22,
                        color: Theme.of(context).colorScheme.onPrimaryContainer,
                      ),
                    ),
                  ),
                ),
                const SizedBox(height: 6),
                Flexible(
                  child: Text(
                    category.name,
                    textAlign: TextAlign.center,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      fontSize: 12,
                      fontWeight: FontWeight.w500,
                      height: 1.15,
                    ),
                  ),
                ),
                if (showBusinessCount && category.businessCount != null)
                  Text(
                    '${category.businessCount} business${category.businessCount! == 1 ? '' : 's'}',
                    textAlign: TextAlign.center,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 10,
                      color: Theme.of(context).disabledColor,
                    ),
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// Default nearby radius (km) — product decision for R1.
const double kDefaultRadiusKm = 25.0;

/// Available radius presets for the UI (server accepts 0.1–500).
const List<double> kRadiusOptionsKm = [5, 10, 25, 50, 100];

/// Active location selection on Explore. All three states are independent of
/// search and category.
sealed class ExploreLocation {
  const ExploreLocation();
}

/// No location selected: default browsing order.
class NoLocation extends ExploreLocation {
  const NoLocation();
}

/// GPS "Near me": verified businesses within [radiusKm], nearest first.
class GpsLocation extends ExploreLocation {
  final double latitude;
  final double longitude;
  final double radiusKm;
  const GpsLocation({
    required this.latitude,
    required this.longitude,
    this.radiusKm = kDefaultRadiusKm,
  });
}

/// Manual city selection from the supported-locations endpoint.
class CityLocation extends ExploreLocation {
  final String key;
  final String name;
  const CityLocation({required this.key, required this.name});
}

/// CUS-02 Explore: search + category filter drawer + location filter.
///
/// Category selection is identified by ONE normalized key (`categoryKeyOf`),
/// the same identity Home passes in via [initialCategory]. Search text,
/// selected category and location are independent state: changing one never
/// clears another. All active filters combine with AND on the server.
class ExploreScreen extends StatefulWidget {
  final CustomerRepository repo;
  final SessionStore session;
  final String? initialCategory;

  /// Injectable location service (tests pass a fake; production default uses
  /// geolocator). Permission is only requested on the explicit "Near me" tap.
  final LocationService? locationService;
  const ExploreScreen({
    super.key,
    required this.repo,
    required this.session,
    this.initialCategory,
    this.locationService,
  });

  @override
  State<ExploreScreen> createState() => _ExploreScreenState();
}

class _ExploreScreenState extends State<ExploreScreen> {
  final _search = TextEditingController();
  final _categorySearch = TextEditingController();
  final _scaffold = GlobalKey<ScaffoldState>();
  late final LocationService _locationService =
      widget.locationService ?? const GeolocatorLocationService();
  String _query = '';
  String? _selectedKey;
  String? _selectedName;
  List<Category> _categories = const [];
  String? _catError;
  bool _catLoading = false;
  ExploreLocation _location = const NoLocation();
  bool _locating = false;
  String? _locationError;

  @override
  void initState() {
    super.initState();
    final initial = widget.initialCategory?.trim().toLowerCase();
    _selectedKey = (initial == null || initial.isEmpty) ? null : initial;
    _loadCategories();
  }

  @override
  void dispose() {
    _search.dispose();
    _categorySearch.dispose();
    super.dispose();
  }

  Future<void> _loadCategories() async {
    if (!mounted) return;
    setState(() {
      _catLoading = true;
      _catError = null;
    });
    try {
      final cats = await widget.repo.allCategories();
      if (!mounted) return;
      setState(() {
        _categories = cats;
        _catLoading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _catLoading = false;
        _catError = e is ApiException
            ? e.message
            : 'Failed to load categories.';
      });
    }
  }

  /// Display name for the selected key: from the loaded list when available,
  /// otherwise a readable form of the key (deep-linked from Home).
  String get _selectedDisplayName {
    final k = _selectedKey;
    if (k == null) return '';
    if (_selectedName != null) return _selectedName!;
    for (final c in _categories) {
      if (categoryKeyOf(c) == k) return c.name;
    }
    return k;
  }

  void _selectCategory(Category c) {
    setState(() {
      _selectedKey = categoryKeyOf(c);
      _selectedName = c.name;
    });
  }

  void _clearCategory() {
    setState(() {
      _selectedKey = null;
      _selectedName = null;
    });
  }

  void _clearLocation() {
    setState(() {
      _location = const NoLocation();
      _locationError = null;
    });
  }

  void _openCategoryDrawer() {
    _categorySearch.clear();
    _scaffold.currentState?.openEndDrawer();
  }

  /// Explicit "Near me" action: the ONLY place GPS permission is requested.
  Future<void> _nearMe() async {
    setState(() {
      _locating = true;
      _locationError = null;
    });
    final result = await _locationService.resolve();
    if (!mounted) return;
    setState(() {
      _locating = false;
      if (result.isOk && result.latitude != null && result.longitude != null) {
        _location = GpsLocation(
          latitude: result.latitude!,
          longitude: result.longitude!,
          radiusKm: _location is GpsLocation
              ? (_location as GpsLocation).radiusKm
              : kDefaultRadiusKm,
        );
        _locationError = null;
      } else {
        _locationError = locationStatusMessage(result.status);
      }
    });
  }

  void _setRadius(double radiusKm) {
    final loc = _location;
    if (loc is GpsLocation) {
      setState(() {
        _location = GpsLocation(
          latitude: loc.latitude,
          longitude: loc.longitude,
          radiusKm: radiusKm,
        );
      });
    }
  }

  void _setCity(LocationOption loc) {
    setState(() {
      _location = CityLocation(key: loc.key, name: loc.name);
      _locationError = null;
    });
  }

  Future<void> _openLocationSheet() async {
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (_) => LocationPickerSheet(
        repo: widget.repo,
        current: _location,
        locating: _locating,
        onNearMe: () async {
          Navigator.of(context).pop();
          await _nearMe();
        },
        onPickCity: (loc) {
          Navigator.of(context).pop();
          _setCity(loc);
        },
        onRadius: _setRadius,
        onClear: () {
          Navigator.of(context).pop();
          _clearLocation();
        },
      ),
    );
  }

  String get _locationLabel {
    final loc = _location;
    if (loc is GpsLocation) {
      final r = loc.radiusKm == loc.radiusKm.roundToDouble()
          ? loc.radiusKm.toInt().toString()
          : loc.radiusKm.toStringAsFixed(1);
      return 'Near me · ${r} km';
    }
    if (loc is CityLocation) return loc.name;
    return 'All locations';
  }

  /// True when a location filter narrows results to businesses.
  bool get _hasLocation => _location is! NoLocation;

  @override
  Widget build(BuildContext context) {
    // Category-only browsing shows services (existing contract). When a
    // location filter is active, businesses are shown so the AND constraint
    // (category + city/GPS + search) is applied server-side by /businesses.
    final showServices = _selectedKey != null && !_hasLocation;
    final label = _selectedDisplayName;
    final gps = _location is GpsLocation ? _location as GpsLocation : null;
    final city = _location is CityLocation ? _location as CityLocation : null;
    final catKey = _selectedKey ?? '';
    final filterKey = ValueKey(
      '$_query|$catKey|${_locationLabel}|${gps?.radiusKm ?? ''}',
    );

    return Scaffold(
      key: _scaffold,
      endDrawer: CategoryFilterDrawer(
        categories: _categories,
        loading: _catLoading,
        error: _catError,
        searchController: _categorySearch,
        selectedKey: _selectedKey,
        onSelect: (c) {
          _selectCategory(c);
          Navigator.of(context).pop();
        },
        onClear: () {
          _clearCategory();
          Navigator.of(context).pop();
        },
        onRetry: _loadCategories,
      ),
      body: SafeArea(
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 16, 16, 8),
            child: Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _search,
                    decoration: InputDecoration(
                      hintText: showServices
                          ? 'Search $label services…'
                          : 'Search businesses…',
                      prefixIcon: const Icon(Icons.search),
                    ),
                    onChanged: (v) => setState(() => _query = v.trim()),
                  ),
                ),
                const SizedBox(width: 8),
                IconButton.filledTonal(
                  tooltip: 'Filter by category',
                  onPressed: _openCategoryDrawer,
                  icon: Badge(
                    isLabelVisible: _selectedKey != null || _hasLocation,
                    smallSize: 8,
                    child: const Icon(Icons.tune),
                  ),
                ),
              ],
            ),
          ),
          // Compact location selector near the search field.
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
            child: Row(
              children: [
                Expanded(
                  child: InkWell(
                    key: const ValueKey('location-selector'),
                    onTap: _openLocationSheet,
                    borderRadius: BorderRadius.circular(20),
                    child: Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 12,
                        vertical: 8,
                      ),
                      decoration: BoxDecoration(
                        color: Theme.of(
                          context,
                        ).colorScheme.surfaceContainerHighest,
                        borderRadius: BorderRadius.circular(20),
                      ),
                      child: Row(
                        children: [
                          const Icon(Icons.place_outlined, size: 18),
                          const SizedBox(width: 6),
                          Expanded(
                            child: Text(
                              _locationLabel,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                          const Icon(Icons.expand_more, size: 18),
                        ],
                      ),
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                TextButton.icon(
                  key: const ValueKey('near-me-button'),
                  onPressed: _locating ? null : _nearMe,
                  icon: _locating
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.my_location, size: 18),
                  label: const Text('Near me'),
                ),
                if (_hasLocation)
                  IconButton(
                    key: const ValueKey('clear-location'),
                    tooltip: 'Clear location',
                    onPressed: _clearLocation,
                    icon: const Icon(Icons.close),
                  ),
              ],
            ),
          ),
          if (_locationError != null)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
              child: Text(
                _locationError!,
                key: const ValueKey('location-error'),
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ),
          // Active filter summary: category and location chips, each clearing
          // only itself (AND filters are independent).
          if (_selectedKey != null || _hasLocation)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
              child: Align(
                alignment: Alignment.centerLeft,
                child: Wrap(
                  spacing: 8,
                  runSpacing: 4,
                  children: [
                    if (_selectedKey != null)
                      InputChip(
                        key: const ValueKey('active-category-chip'),
                        label: Text(label),
                        onDeleted: _clearCategory,
                        deleteButtonTooltipMessage: 'Clear category',
                      ),
                    if (_hasLocation)
                      InputChip(
                        key: const ValueKey('active-location-chip'),
                        avatar: const Icon(Icons.place, size: 16),
                        label: Text(_locationLabel),
                        onDeleted: _clearLocation,
                        deleteButtonTooltipMessage: 'Clear location',
                      ),
                  ],
                ),
              ),
            ),
          // Results: services when a category is selected, otherwise businesses.
          Expanded(
            child: KeyedSubtree(
              key: filterKey,
              child: showServices
                  ? _PagedList<ServiceItem>(
                      loader: (offset) => widget.repo.servicesPage(
                        category: label,
                        search: _query.isEmpty ? null : _query,
                        limit: 20,
                        offset: offset,
                      ),
                      emptyMessage: 'No services in this category.',
                      itemBuilder: (context, s) => Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 16),
                        child: Card(
                          child: ListTile(
                            title: Text(s.name),
                            subtitle: Text(
                              [
                                if (s.businessName != null) s.businessName!,
                                if (s.price != null)
                                  '${s.currency ?? ''} ${s.price}'.trim(),
                                if (s.durationMinutes != null)
                                  '${s.durationMinutes} min',
                              ].join(' · '),
                            ),
                            trailing: const Icon(Icons.chevron_right),
                            onTap: () => Navigator.of(context).push(
                              MaterialPageRoute(
                                builder: (_) => ServiceDetailScreen(
                                  repo: widget.repo,
                                  session: widget.session,
                                  service: s,
                                  business: _placeholderBusiness(s),
                                ),
                              ),
                            ),
                          ),
                        ),
                      ),
                    )
                  : _PagedList<Business>(
                      loader: (offset) => widget.repo.businessesPage(
                        search: _query.isEmpty ? null : _query,
                        category: _selectedKey != null ? label : null,
                        city: city?.name,
                        latitude: gps?.latitude,
                        longitude: gps?.longitude,
                        radiusKm: gps?.radiusKm,
                        // GPS results are always nearest-first.
                        sort: gps != null ? 'distance' : null,
                        order: gps != null ? 'asc' : null,
                        limit: 20,
                        offset: offset,
                      ),
                      emptyMessage: _hasLocation
                          ? 'No businesses found for this location.'
                          : 'Select a category to browse services.',
                      itemBuilder: (context, b) => Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 16),
                        child: businessCard(
                          context,
                          b,
                          () {
                            Navigator.of(context).push(
                              MaterialPageRoute(
                                builder: (_) => BusinessDetailScreen(
                                  repo: widget.repo,
                                  session: widget.session,
                                  businessId: b.id,
                                ),
                              ),
                            );
                          },
                          subtitleSuffix: b.distanceKm != null
                              ? '${b.distanceKm!.toStringAsFixed(1)} km away'
                              : null,
                        ),
                      ),
                    ),
            ),
          ),
        ],
      ),
      ),
    );
  }

  Business _placeholderBusiness(ServiceItem s) {
    return Business(id: s.businessId, name: s.businessName ?? 'Business');
  }
}

/// Bottom sheet for choosing location: Near me, a searchable list of supported
/// cities (from GET /api/v1/locations), radius, or clearing the filter.
class LocationPickerSheet extends StatefulWidget {
  final CustomerRepository repo;
  final ExploreLocation current;
  final bool locating;
  final VoidCallback onNearMe;
  final ValueChanged<LocationOption> onPickCity;
  final ValueChanged<double> onRadius;
  final VoidCallback onClear;
  const LocationPickerSheet({
    super.key,
    required this.repo,
    required this.current,
    required this.locating,
    required this.onNearMe,
    required this.onPickCity,
    required this.onRadius,
    required this.onClear,
  });

  @override
  State<LocationPickerSheet> createState() => _LocationPickerSheetState();
}

class _LocationPickerSheetState extends State<LocationPickerSheet> {
  final _citySearch = TextEditingController();
  List<LocationOption> _cities = const [];
  bool _loading = true;
  String? _error;
  int _req = 0;

  @override
  void initState() {
    super.initState();
    _loadCities();
  }

  @override
  void dispose() {
    _citySearch.dispose();
    super.dispose();
  }

  Future<void> _loadCities() async {
    final req = ++_req;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final cities = await widget.repo.locations(
        search: _citySearch.text.trim().isEmpty
            ? null
            : _citySearch.text.trim(),
      );
      if (!mounted || req != _req) return;
      setState(() {
        _cities = cities;
        _loading = false;
      });
    } catch (e) {
      if (!mounted || req != _req) return;
      setState(() {
        _loading = false;
        _error = e is ApiException ? e.message : 'Failed to load locations.';
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final current = widget.current;
    return SafeArea(
      child: Padding(
        padding: EdgeInsets.only(
          left: 16,
          right: 16,
          top: 12,
          bottom: MediaQuery.viewInsetsOf(context).bottom + 12,
        ),
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Text(
                    'Choose location',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                  const Spacer(),
                  if (current is! NoLocation)
                    TextButton(
                      key: const ValueKey('location-sheet-clear'),
                      onPressed: widget.onClear,
                      child: const Text('Clear'),
                    ),
                ],
              ),
              const SizedBox(height: 8),
              SizedBox(
                width: double.infinity,
                child: FilledButton.icon(
                  key: const ValueKey('location-sheet-near-me'),
                  onPressed: widget.locating ? null : widget.onNearMe,
                  icon: const Icon(Icons.my_location),
                  label: const Text('Use my current location (Near me)'),
                ),
              ),
              if (current is GpsLocation) ...[
                const SizedBox(height: 8),
                Row(
                  children: [
                    const Text('Radius: '),
                    const SizedBox(width: 4),
                    Expanded(
                      child: Wrap(
                        spacing: 6,
                        children: kRadiusOptionsKm
                            .map(
                              (r) => ChoiceChip(
                                key: ValueKey('radius-${r.toInt()}'),
                                label: Text('${r.toInt()} km'),
                                selected: current.radiusKm == r,
                                onSelected: (_) => widget.onRadius(r),
                              ),
                            )
                            .toList(),
                      ),
                    ),
                  ],
                ),
              ],
              const SizedBox(height: 12),
              const Text('Or pick a city:'),
              const SizedBox(height: 6),
              TextField(
                key: const ValueKey('city-search-field'),
                controller: _citySearch,
                decoration: const InputDecoration(
                  hintText: 'Search city or area…',
                  prefixIcon: Icon(Icons.search),
                  isDense: true,
                ),
                onChanged: (_) => _loadCities(),
              ),
              const SizedBox(height: 8),
              ConstrainedBox(
                constraints: const BoxConstraints(maxHeight: 260),
                child: _loading
                    ? const Center(
                        child: Padding(
                          padding: EdgeInsets.all(16),
                          child: CircularProgressIndicator(),
                        ),
                      )
                    : _error != null
                    ? Center(
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Text(_error!),
                            const SizedBox(height: 8),
                            FilledButton(
                              onPressed: _loadCities,
                              child: const Text('Retry'),
                            ),
                          ],
                        ),
                      )
                    : _cities.isEmpty
                    ? const Center(
                        child: Padding(
                          padding: EdgeInsets.all(16),
                          child: Text('No cities available yet.'),
                        ),
                      )
                    : ListView.builder(
                        shrinkWrap: true,
                        itemCount: _cities.length,
                        itemBuilder: (context, i) {
                          final c = _cities[i];
                          final selected =
                              current is CityLocation && current.key == c.key;
                          return ListTile(
                            dense: true,
                            leading: Icon(
                              selected
                                  ? Icons.radio_button_checked
                                  : Icons.radio_button_unchecked,
                            ),
                            title: Text(c.name),
                            subtitle: Text(
                              '${c.businessCount} business${c.businessCount == 1 ? '' : 'es'}',
                            ),
                            selected: selected,
                            onTap: () => widget.onPickCity(c),
                          );
                        },
                      ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Right-side category filter panel opened from Explore's filter button.
///
/// * Independent [searchController] (filters categories only).
/// * Two-column grid, icon centered above name, ~10 rows visible (20 cells)
///   in the initial viewport; more rows scroll inside the grid.
/// * Lazy: `GridView.builder` builds only visible cells, so thousands of
///   categories stay cheap. Filtering runs on the normalized key + name.
/// * Selected category highlighted; [onClear] is the All/reset action.
class CategoryFilterDrawer extends StatefulWidget {
  final List<Category> categories;
  final bool loading;
  final String? error;
  final TextEditingController searchController;
  final String? selectedKey;
  final ValueChanged<Category> onSelect;
  final VoidCallback onClear;
  final VoidCallback onRetry;
  const CategoryFilterDrawer({
    super.key,
    required this.categories,
    required this.loading,
    required this.error,
    required this.searchController,
    required this.selectedKey,
    required this.onSelect,
    required this.onClear,
    required this.onRetry,
  });

  @override
  State<CategoryFilterDrawer> createState() => _CategoryFilterDrawerState();
}

class _CategoryFilterDrawerState extends State<CategoryFilterDrawer> {
  String _filter = '';

  @override
  void initState() {
    super.initState();
    widget.searchController.addListener(_onSearchChanged);
  }

  @override
  void dispose() {
    widget.searchController.removeListener(_onSearchChanged);
    super.dispose();
  }

  void _onSearchChanged() {
    final v = widget.searchController.text.trim().toLowerCase();
    if (v != _filter) setState(() => _filter = v);
  }

  @override
  Widget build(BuildContext context) {
    final width = MediaQuery.of(context).size.width;
    final filtered = _filter.isEmpty
        ? widget.categories
        : widget.categories
              .where(
                (c) =>
                    categoryKeyOf(c).contains(_filter) ||
                    c.name.toLowerCase().contains(_filter),
              )
              .toList(growable: false);

    Widget body;
    if (widget.loading && widget.categories.isEmpty) {
      body = const Center(child: CircularProgressIndicator());
    } else if (widget.error != null && widget.categories.isEmpty) {
      body = Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(widget.error!),
            const SizedBox(height: 8),
            FilledButton(onPressed: widget.onRetry, child: const Text('Retry')),
          ],
        ),
      );
    } else if (filtered.isEmpty) {
      body = Center(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Text(
            widget.categories.isEmpty
                ? 'No categories available.'
                : 'No categories match. Try another search.',
          ),
        ),
      );
    } else {
      // Fixed readable cell height; the drawer's viewport (minus header,
      // search, All row) fits ~10 rows (20 cells) on a typical phone and any
      // extra rows scroll inside the grid.
      const cellHeight = 60.0;
      body = LayoutBuilder(
        builder: (context, constraints) {
          return GridView.builder(
            key: const ValueKey('category-grid'),
            padding: const EdgeInsets.fromLTRB(12, 4, 12, 16),
            itemCount: filtered.length,
            gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(
              crossAxisCount: 2,
              mainAxisSpacing: 8,
              crossAxisSpacing: 8,
              mainAxisExtent: cellHeight,
            ),
            itemBuilder: (context, i) => CategoryGridTile(
              category: filtered[i],
              selected:
                  widget.selectedKey != null &&
                  categoryKeyOf(filtered[i]) == widget.selectedKey,
              onTap: () => widget.onSelect(filtered[i]),
            ),
          );
        },
      );
    }

    return Drawer(
      width: width >= 600 ? 360 : width * 0.86,
      child: SafeArea(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 8, 4),
              child: Row(
                children: [
                  Expanded(
                    child: Text(
                      'Filter by category',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                  ),
                  IconButton(
                    tooltip: 'Close',
                    onPressed: () => Navigator.of(context).pop(),
                    icon: const Icon(Icons.close),
                  ),
                ],
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 4, 16, 8),
              child: TextField(
                key: const ValueKey('category-search-field'),
                controller: widget.searchController,
                decoration: const InputDecoration(
                  hintText: 'Search categories…',
                  prefixIcon: Icon(Icons.search),
                  isDense: true,
                ),
              ),
            ),
            ListTile(
              key: const ValueKey('category-all-option'),
              dense: true,
              leading: Icon(
                widget.selectedKey == null
                    ? Icons.radio_button_checked
                    : Icons.radio_button_unchecked,
              ),
              title: Text(
                'All categories',
                style: TextStyle(
                  fontWeight: widget.selectedKey == null
                      ? FontWeight.bold
                      : FontWeight.normal,
                ),
              ),
              selected: widget.selectedKey == null,
              onTap: widget.onClear,
            ),
            const Divider(height: 1),
            Expanded(child: body),
          ],
        ),
      ),
    );
  }
}

/// Two-column grid cell: icon/image centered above the category name.
class CategoryGridTile extends StatelessWidget {
  final Category category;
  final bool selected;
  final VoidCallback onTap;
  const CategoryGridTile({
    super.key,
    required this.category,
    required this.selected,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Material(
      color: selected
          ? scheme.primaryContainer
          : scheme.surfaceContainerHighest,
      borderRadius: BorderRadius.circular(12),
      child: InkWell(
        borderRadius: BorderRadius.circular(12),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 4),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              ClipRRect(
                borderRadius: BorderRadius.circular(8),
                child: AppImage(
                  url: category.imageUrl,
                  width: 28,
                  height: 28,
                  fallback: Icon(
                    CategoryCard.fallbackIcon,
                    size: 24,
                    color: selected
                        ? scheme.onPrimaryContainer
                        : scheme.onSurfaceVariant,
                  ),
                ),
              ),
              const SizedBox(height: 4),
              Flexible(
                child: Text(
                  category.name,
                  textAlign: TextAlign.center,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 12,
                    height: 1.1,
                    fontWeight: selected ? FontWeight.bold : FontWeight.w500,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// CUS-03 Business Detail (+ COM-07 legal text in About tab).
class BusinessDetailScreen extends StatefulWidget {
  final CustomerRepository repo;
  final SessionStore session;
  final int businessId;
  const BusinessDetailScreen({
    super.key,
    required this.repo,
    required this.session,
    required this.businessId,
  });

  @override
  State<BusinessDetailScreen> createState() => _BusinessDetailScreenState();
}

class _BusinessDetailScreenState extends State<BusinessDetailScreen> {
  Business? _business;
  List<Category> _categories = const [];
  List<ServiceItem> _services = const [];
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final b = await widget.repo.business(widget.businessId);
      final cats = await widget.repo.categories(widget.businessId);
      final svcs = await widget.repo.servicesOfBusiness(widget.businessId);
      if (!mounted) return;
      setState(() {
        _business = b;
        _categories = cats;
        _services = svcs;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_error != null) {
      return Scaffold(
        appBar: AppBar(title: const Text('Business')),
        body: Center(child: Text(_error!)),
      );
    }
    final b = _business;
    if (b == null) {
      return Scaffold(
        appBar: AppBar(title: const Text('Business')),
        body: const Center(child: CircularProgressIndicator()),
      );
    }
    return DefaultTabController(
      length: 3,
      child: Scaffold(
        appBar: AppBar(
          title: Text(b.name),
          bottom: const TabBar(
            tabs: [
              Tab(text: 'Services'),
              Tab(text: 'About'),
              Tab(text: 'Policies'),
            ],
          ),
        ),
        body: TabBarView(
          children: [
            _services.isEmpty
                ? const Center(child: Text('No services available.'))
                : ListView(
                    padding: const EdgeInsets.all(16),
                    children: [
                      if (_categories.isNotEmpty)
                        Wrap(
                          spacing: 8,
                          children: _categories
                              .map((c) => Chip(label: Text(c.name)))
                              .toList(),
                        ),
                      const SizedBox(height: 8),
                      ..._services.map(
                        (s) => Card(
                          child: ListTile(
                            title: Text(s.name),
                            subtitle: Text(
                              [
                                if (s.price != null)
                                  '${s.currency ?? ''} ${s.price}'.trim(),
                                if (s.durationMinutes != null)
                                  '${s.durationMinutes} min',
                              ].join(' · '),
                            ),
                            trailing: const Icon(Icons.chevron_right),
                            onTap: () => Navigator.of(context).push(
                              MaterialPageRoute(
                                builder: (_) => ServiceDetailScreen(
                                  repo: widget.repo,
                                  session: widget.session,
                                  service: s,
                                  business: b,
                                ),
                              ),
                            ),
                          ),
                        ),
                      ),
                    ],
                  ),
            ListView(
              padding: const EdgeInsets.all(16),
              children: [
                if (b.coverImageUrl != null)
                  AppImage(
                    url: b.coverImageUrl,
                    height: 160,
                    fit: BoxFit.cover,
                    fallback: const SizedBox(
                      height: 160,
                      child: Center(child: Icon(Icons.storefront, size: 48)),
                    ),
                  ),
                const SizedBox(height: 12),
                Text(b.description ?? 'No description provided.'),
                const SizedBox(height: 16),
                _row(Icons.location_on_outlined, b.address),
                _row(Icons.phone_outlined, b.phone),
                _row(Icons.language, b.timezone),
                if (b.openingHours != null || b.closingHours != null)
                  _row(
                    Icons.schedule_outlined,
                    '${b.openingHours ?? '—'} – ${b.closingHours ?? '—'}',
                  ),
                if (b.paymentOptions.isNotEmpty) ...[
                  const SizedBox(height: 16),
                  const Text(
                    'Payment options',
                    style: TextStyle(fontWeight: FontWeight.bold),
                  ),
                  ...b.paymentOptions.map(
                    (p) => ListTile(
                      dense: true,
                      leading: Icon(
                        p.available
                            ? Icons.check_circle_outline
                            : Icons.remove_circle_outline,
                      ),
                      title: Text(p.label),
                      subtitle: Text(p.code),
                    ),
                  ),
                ],
              ],
            ),
            ListView(
              padding: const EdgeInsets.all(16),
              children: [
                _legal('Booking instructions', b.bookingInstructions),
                _legal('Cancellation policy', b.cancellationPolicy),
                _legal('Rescheduling policy', b.reschedulingPolicy),
                _legal('Terms & conditions', b.termsAndConditions),
                _legal('Privacy policy', b.privacyPolicy),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _row(IconData icon, String? value) => value == null
      ? const SizedBox.shrink()
      : ListTile(dense: true, leading: Icon(icon), title: Text(value));

  Widget _legal(String title, String? text) => Padding(
    padding: const EdgeInsets.only(bottom: 20),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(title, style: const TextStyle(fontWeight: FontWeight.bold)),
        const SizedBox(height: 6),
        Text(text ?? 'Not provided.'),
        ],
      ),
    );
  }

/// CUS-04 Service Detail.
class ServiceDetailScreen extends StatelessWidget {
  final CustomerRepository repo;
  final SessionStore session;
  final ServiceItem service;
  final Business business;
  const ServiceDetailScreen({
    super.key,
    required this.repo,
    required this.session,
    required this.service,
    required this.business,
  });

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text(service.name)),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if (service.imageUrl != null)
            AppImage(
              url: service.imageUrl,
              height: 180,
              fit: BoxFit.cover,
              fallback: const SizedBox(
                height: 180,
                child: Center(child: Icon(Icons.image_outlined, size: 48)),
              ),
            ),
          const SizedBox(height: 16),
          Text(service.name, style: Theme.of(context).textTheme.headlineSmall),
          Text(business.name),
          const SizedBox(height: 12),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              if (service.price != null)
                Chip(
                  label: Text(
                    '${service.currency ?? ''} ${service.price}'.trim(),
                  ),
                ),
              if (service.durationMinutes != null)
                Chip(label: Text('${service.durationMinutes} minutes')),
              if (service.slotIntervalMinutes != null)
                Chip(label: Text('Every ${service.slotIntervalMinutes} min')),
            ],
          ),
          const SizedBox(height: 16),
          Text(service.description ?? 'No description provided.'),
          if (service.bookingInstructions != null) ...[
            const SizedBox(height: 16),
            const Text(
              'Booking instructions',
              style: TextStyle(fontWeight: FontWeight.bold),
            ),
            Text(service.bookingInstructions!),
          ],
          if (service.cancellationPolicy != null) ...[
            const SizedBox(height: 16),
            const Text(
              'Cancellation policy',
              style: TextStyle(fontWeight: FontWeight.bold),
            ),
            Text(service.cancellationPolicy!),
          ],
          const SizedBox(height: 24),
          FilledButton(
            onPressed: () => Navigator.of(context).push(
              MaterialPageRoute(
                builder: (_) => StaffSelectScreen(
                  repo: repo,
                  session: session,
                  business: business,
                  service: service,
                ),
              ),
            ),
            child: const Text('Book Appointment'),
          ),
        ],
      ),
    );
  }
}
