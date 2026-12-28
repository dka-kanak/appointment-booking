import 'package:flutter/material.dart';

import '../core/api_client.dart';
import '../core/app_image.dart';
import '../core/session_store.dart';
import '../data/repositories.dart';
import '../models/models.dart';
import 'account_screens.dart';
import 'auth_screens.dart';
import 'booking_flow.dart';

/// Pushes the customer home shell, optionally replacing the stack (post-login).
void goHome(BuildContext context, CustomerRepository repo, SessionStore session,
    {bool replace = false}) {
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
    await Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => NotificationsScreen(
        repo: widget.repo,
        session: widget.session,
        onUnreadChanged: _onUnreadChanged,
      ),
    ));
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
              icon: Icon(Icons.calendar_month_outlined), label: 'Bookings'),
          NavigationDestination(icon: Icon(Icons.person_outline), label: 'Profile'),
        ],
      ),
    );
  }
}

class _AsyncList<T> extends StatefulWidget {
  final Future<List<T>> Function() loader;
  final Widget Function(BuildContext, T) itemBuilder;
  final String emptyMessage;
  const _AsyncList(
      {required this.loader, required this.itemBuilder, required this.emptyMessage});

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

Widget businessCard(BuildContext context, Business b, VoidCallback onTap) {
  return Card(
    margin: const EdgeInsets.only(bottom: 12),
    child: ListTile(
      onTap: onTap,
      leading: AppAvatar(
        url: b.logoUrl,
        fallbackChild: const Icon(Icons.storefront),
      ),
      title: Text(b.name),
      subtitle: Text([
        if (b.city != null) b.city!,
        if (b.timezone != null) b.timezone!,
      ].join(' · ')),
      trailing: const Icon(Icons.chevron_right),
    ),
  );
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

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    if (await widget.session.accessToken == null) return;
    try {
      final me = await widget.repo.me();
      final upcoming = await widget.repo.myBookings(statusGroup: 'upcoming', limit: 1);
      if (!mounted) return;
      setState(() {
        _name = me.name;
        _upcoming = upcoming.isEmpty ? null : upcoming.first;
      });
    } catch (_) {
      // Guest / expired handled by interceptor + login prompts elsewhere.
    }
    _loadCategories();
  }

  Future<void> _loadCategories() async {
    if (!mounted) return;
    setState(() => _catLoading = true);
    try {
      final cats = await widget.repo.categoriesAggregate();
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
        _catError = e is ApiException ? e.message : 'Failed to load categories.';
      });
    }
  }

  Future<void> _reloadCategories() async => _loadCategories();

  @override
  Widget build(BuildContext context) {
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Text(_name == null ? 'Welcome' : 'Hello, $_name',
            style: Theme.of(context).textTheme.headlineSmall),
        const SizedBox(height: 4),
        const Text('Find a business and book your appointment.'),
        const SizedBox(height: 16),
        if (_upcoming != null) ...[
          Card(
            child: ListTile(
              leading: const Icon(Icons.event_available),
              title: Text(_upcoming!.serviceName ?? 'Upcoming appointment'),
              subtitle: Text(
                  '${_upcoming!.date ?? ''} ${_upcoming!.startTime ?? ''} · ${_upcoming!.status}'),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => Navigator.of(context).push(MaterialPageRoute(
                builder: (_) => BookingDetailScreen(
                    repo: widget.repo,
                    session: widget.session,
                    bookingId: _upcoming!.bookingId),
              )),
            ),
          ),
          const SizedBox(height: 16),
        ],
        // Horizontal category slider
        Text('Categories', style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: 8),
        _catLoading
            ? const SizedBox(
                height: 100,
                child: Center(child: CircularProgressIndicator()),
              )
            : _catError != null
                ? Center(
                    child: Column(
            mainAxisSize: MainAxisSize.max,
                      children: [
                        Text(_catError!),
                        const SizedBox(height: 8),
                        FilledButton(
                            onPressed: _reloadCategories,
                            child: const Text('Retry')),
                      ],
                    ),
                  )
                : _categories.isEmpty
                    ? const Center(child: Text('No categories available.'))
                    : SizedBox(
                        height: 130,
                        child: ListView(
                          scrollDirection: Axis.horizontal,
                          padding: const EdgeInsets.symmetric(horizontal: 4),
                          children: _categories.map((c) => CategoryCard(
                            category: c,
                            onTap: () => Navigator.of(context).push(
                              MaterialPageRoute(
                                builder: (_) => ExploreScreen(
                                  repo: widget.repo,
                                  session: widget.session,
                                  initialCategory: c.name,
                                ),
                              ),
                            ),
                          )).toList(),
                        ),
                      ),
        const SizedBox(height: 16),
        Text('Businesses nearby', style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: 8),
        SizedBox(
          height: 420,
          child: _AsyncList<Business>(
            loader: () => widget.repo.businesses(limit: 20),
            emptyMessage: 'No businesses available yet.',
            itemBuilder: (context, b) => businessCard(context, b, () {
              Navigator.of(context).push(MaterialPageRoute(
                builder: (_) => BusinessDetailScreen(
                    repo: widget.repo, session: widget.session, businessId: b.id),
              ));
            }),
          ),
        ),
      ],
    );
  }
}

/// Category card for the horizontal slider.
class CategoryCard extends StatelessWidget {
  final Category category;
  final VoidCallback onTap;
  const CategoryCard({super.key, required this.category, required this.onTap});

  @override
  Widget build(BuildContext context) {
    final textScale = MediaQuery.of(context).textScaleFactor;
    final showBusinessCount = category.businessCount != null && textScale <= 1.25;
    final iconSize = (20 / textScale).clamp(16.0, 20.0);

    return GestureDetector(
      onTap: onTap,
      child: Container(
        width: 110,
        margin: const EdgeInsets.only(right: 12),
        child: Card(
          child: Column(
            mainAxisSize: MainAxisSize.max,
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              Container(
                height: 36,
                width: 36,
                decoration: BoxDecoration(
                  color: Theme.of(context).colorScheme.primaryContainer,
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Icon(Icons.category, size: iconSize),
              ),
              const SizedBox(height: 4),
              Expanded(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.center,
                  children: [
                    Text(
                      category.name,
                      textAlign: TextAlign.center,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500),
                    ),
                    if (showBusinessCount && category.businessCount != null)
                      Text(
                        '${category.businessCount} business${category.businessCount! == 1 ? '' : 's'}',
                        textAlign: TextAlign.center,
                        style: TextStyle(fontSize: 11, color: Theme.of(context).disabledColor),
                      ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// CUS-02 Explore: search + category filter + browse services.
class ExploreScreen extends StatefulWidget {
  final CustomerRepository repo;
  final SessionStore session;
  final String? initialCategory;
  const ExploreScreen({super.key, required this.repo, required this.session, this.initialCategory});

  @override
  State<ExploreScreen> createState() => _ExploreScreenState();
}

class _ExploreScreenState extends State<ExploreScreen> {
  final _search = TextEditingController();
  String _query = '';
  String? _selectedCategory;
  List<Category> _categories = const [];
  bool _catLoading = false;
  int _request = 0;

  @override
  void initState() {
    super.initState();
    _selectedCategory = widget.initialCategory;
    _loadCategories();
  }

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  Future<void> _loadCategories() async {
    if (!mounted) return;
    setState(() => _catLoading = true);
    try {
      final cats = await widget.repo.categoriesAggregate();
      if (!mounted) return;
      setState(() {
        _categories = cats;
        _catLoading = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() => _catLoading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final req = ++_request;
    final showServices = _selectedCategory != null;
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.all(16),
          child: TextField(
            controller: _search,
            decoration: InputDecoration(
              hintText: _selectedCategory != null
                  ? 'Search ${_selectedCategory} services…'
                  : 'Search businesses…',
              prefixIcon: Icon(Icons.search),
            ),
            onChanged: (v) => setState(() => _query = v.trim()),
          ),
        ),
        // Category filter chips
        if (!_catLoading && _categories.isNotEmpty)
          SizedBox(
            height: 48,
            child: ListView(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: 16),
              children: [
                FilterChip(
                  selected: _selectedCategory == null,
                  onSelected: (_) => setState(() => _selectedCategory = null),
                  label: const Text('All'),
                ),
                ..._categories.map((c) => FilterChip(
                  selected: _selectedCategory == c.key,
                  onSelected: (_) => setState(() => _selectedCategory = c.name),
                  label: Text(c.name),
                )),
              ],
            ),
          ),
        if (_catLoading)
          const SizedBox(
            height: 48,
            child: Center(child: CircularProgressIndicator(strokeWidth: 2)),
          ),
        // Results
        Expanded(
          child: KeyedSubtree(
            key: ValueKey('$_query-${_selectedCategory ?? ''}-$req'),
            child: showServices
                ? _AsyncList<ServiceItem>(
                    loader: () => widget.repo.servicesByCategory(
                      category: _selectedCategory!,
                      search: _query.isEmpty ? null : _query,
                      limit: 50,
                    ),
                    emptyMessage: 'No services in this category.',
                    itemBuilder: (context, s) => Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 16),
                      child: Card(
                        child: ListTile(
                          title: Text(s.name),
                          subtitle: Text([
                            if (s.businessName != null) s.businessName!,
                            if (s.price != null)
                              '${s.currency ?? ''} ${s.price}'.trim(),
                            if (s.durationMinutes != null)
                              '${s.durationMinutes} min',
                          ].join(' · ')),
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
                : _AsyncList<Business>(
                    loader: () => widget.repo.businesses(
                      search: _query.isEmpty ? null : _query, limit: 50),
                    emptyMessage: 'Select a category to browse services.',
                    itemBuilder: (context, b) => Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 16),
                      child: businessCard(context, b, () {
                        Navigator.of(context).push(MaterialPageRoute(
                          builder: (_) => BusinessDetailScreen(
                              repo: widget.repo,
                              session: widget.session,
                              businessId: b.id),
                        ));
                      }),
                    ),
                  ),
          ),
        ),
      ],
    );
  }

  Business _placeholderBusiness(ServiceItem s) {
    return Business(
      id: s.businessId,
      name: s.businessName ?? 'Business',
    );
  }
}

/// CUS-03 Business Detail (+ COM-07 legal text in About tab).
class BusinessDetailScreen extends StatefulWidget {
  final CustomerRepository repo;
  final SessionStore session;
  final int businessId;
  const BusinessDetailScreen(
      {super.key, required this.repo, required this.session, required this.businessId});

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
          bottom: const TabBar(tabs: [
            Tab(text: 'Services'),
            Tab(text: 'About'),
            Tab(text: 'Policies'),
          ]),
        ),
        body: TabBarView(children: [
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
                    ..._services.map((s) => Card(
                          child: ListTile(
                            title: Text(s.name),
                            subtitle: Text([
                              if (s.price != null)
                                '${s.currency ?? ''} ${s.price}'.trim(),
                              if (s.durationMinutes != null)
                                '${s.durationMinutes} min',
                            ].join(' · ')),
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
                        )),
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
                    child: Center(
                        child: Icon(Icons.storefront, size: 48)),
                  ),
                ),
              const SizedBox(height: 12),
              Text(b.description ?? 'No description provided.'),
              const SizedBox(height: 16),
              _row(Icons.location_on_outlined, b.address),
              _row(Icons.phone_outlined, b.phone),
              _row(Icons.language, b.timezone),
              if (b.paymentOptions.isNotEmpty) ...[
                const SizedBox(height: 16),
                const Text('Payment options', style: TextStyle(fontWeight: FontWeight.bold)),
                ...b.paymentOptions.map((p) => ListTile(
                      dense: true,
                      leading: Icon(p.available
                          ? Icons.check_circle_outline
                          : Icons.remove_circle_outline),
                      title: Text(p.label),
                      subtitle: Text(p.code),
                    )),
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
        ]),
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
          Wrap(spacing: 8, runSpacing: 8, children: [
            if (service.price != null)
              Chip(label: Text('${service.currency ?? ''} ${service.price}'.trim())),
            if (service.durationMinutes != null)
              Chip(label: Text('${service.durationMinutes} minutes')),
            if (service.slotIntervalMinutes != null)
              Chip(label: Text('Every ${service.slotIntervalMinutes} min')),
          ]),
          const SizedBox(height: 16),
          Text(service.description ?? 'No description provided.'),
          if (service.bookingInstructions != null) ...[
            const SizedBox(height: 16),
            const Text('Booking instructions',
                style: TextStyle(fontWeight: FontWeight.bold)),
            Text(service.bookingInstructions!),
          ],
          if (service.cancellationPolicy != null) ...[
            const SizedBox(height: 16),
            const Text('Cancellation policy',
                style: TextStyle(fontWeight: FontWeight.bold)),
            Text(service.cancellationPolicy!),
          ],
          const SizedBox(height: 24),
          FilledButton(
            onPressed: () => Navigator.of(context).push(MaterialPageRoute(
              builder: (_) => StaffSelectScreen(
                repo: repo,
                session: session,
                business: business,
                service: service,
              ),
            )),
            child: const Text('Book Appointment'),
          ),
        ],
      ),
    );
  }
}
