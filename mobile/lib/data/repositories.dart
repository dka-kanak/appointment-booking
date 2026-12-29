import '../core/api_client.dart';
import '../models/models.dart';

/// Typed wrappers over the frozen v1 REST contract. No endpoint is invented:
/// every path below exists in `docs/API_SPECIFICATION.md` / controllers.
class CustomerRepository {
  final ApiClient api;
  CustomerRepository(this.api);

  // ---- Auth (public) -------------------------------------------------
  Future<int> requestOtp(String mobileNumber) async {
    final resp = await api.post('/auth/request-otp',
        auth: false, body: {'mobile_number': mobileNumber});
    final data = resp.data as Map<String, dynamic>;
    return (data['expires_in_seconds'] as num?)?.toInt() ?? 300;
  }

  /// Returns (customer, ) after persisting tokens via the session store
  /// (handled by caller through [onTokens]).
  Future<Customer> verifyOtp({
    required String mobileNumber,
    required String otp,
    String? name,
    required Future<void> Function(String access, String refresh) onTokens,
  }) async {
    final body = <String, dynamic>{
      'mobile_number': mobileNumber,
      'otp': otp,
      if (name != null && name.trim().isNotEmpty) 'name': name.trim(),
    };
    final resp = await api.post('/auth/verify-otp', auth: false, body: body);
    final data = resp.data as Map<String, dynamic>;
    await onTokens(
      data['access_token'] as String,
      data['refresh_token'] as String,
    );
    final customer = data['customer'];
    return customer is Map<String, dynamic>
        ? Customer.fromJson(customer)
        : const Customer(id: 0, name: '', mobileNumber: '');
  }

  Future<void> logout() async {
    try {
      await api.post('/auth/logout', body: <String, dynamic>{});
    } catch (_) {
      // Best-effort: local session is cleared by the caller regardless.
    }
  }

  Future<void> logoutAll() async {
    try {
      await api.post('/auth/logout-all', body: <String, dynamic>{});
    } catch (_) {
      // Best-effort (see logout).
    }
  }

  // ---- Profile --------------------------------------------------------
  Future<Customer> me() async {
    final resp = await api.get('/customers/me');
    return Customer.fromJson(resp.data as Map<String, dynamic>);
  }

  Future<Customer> updateMe({String? name, String? email}) async {
    final resp = await api.patch('/customers/me', body: {
      if (name != null) 'name': name,
      if (email != null) 'email': email,
    });
    return Customer.fromJson(resp.data as Map<String, dynamic>);
  }

  // ---- Public discovery ----------------------------------------------
  Future<List<Business>> businesses(
      {String? search, int limit = 20, int offset = 0}) async {
    final resp = await api.get('/businesses', auth: false, query: {
      if (search != null && search.isNotEmpty) 'search': search,
      'limit': '$limit',
      'offset': '$offset',
    });
    return _list(resp, Business.fromJson);
  }

  /// Build the business-list query map for the active AND filters:
  /// search text, normalized category name, manual city, or GPS point+radius.
  Map<String, String> _businessQuery({
    String? search,
    String? category,
    String? city,
    double? latitude,
    double? longitude,
    double? radiusKm,
    String? sort,
    String? order,
    required int limit,
    required int offset,
  }) {
    final q = <String, String>{
      if (search != null && search.trim().isNotEmpty) 'search': search.trim(),
      if (category != null && category.trim().isNotEmpty)
        'category': category.trim(),
      if (city != null && city.trim().isNotEmpty) 'city': city.trim(),
      'limit': '$limit',
      'offset': '$offset',
    };
    if (latitude != null && longitude != null) {
      q['latitude'] = latitude.toStringAsFixed(6);
      q['longitude'] = longitude.toStringAsFixed(6);
      if (radiusKm != null) q['radius_km'] = radiusKm.toStringAsFixed(2);
      // GPS mode defaults to nearest-first on the server.
      q['sort'] = sort ?? 'distance';
      q['order'] = order ?? 'asc';
    } else if (sort != null) {
      q['sort'] = sort;
      if (order != null) q['order'] = order;
    }
    return q;
  }

  /// One page of businesses matching ALL active filters, with server total.
  Future<Paged<Business>> businessesPage({
    String? search,
    String? category,
    String? city,
    double? latitude,
    double? longitude,
    double? radiusKm,
    String? sort,
    String? order,
    int limit = 20,
    int offset = 0,
  }) async {
    final resp = await api.get('/businesses',
        auth: false,
        query: _businessQuery(
          search: search,
          category: category,
          city: city,
          latitude: latitude,
          longitude: longitude,
          radiusKm: radiusKm,
          sort: sort,
          order: order,
          limit: limit,
          offset: offset,
        ));
    return Paged<Business>(
      items: _list(resp, Business.fromJson),
      offset: offset,
      limit: limit,
      total: resp.total,
    );
  }

  /// Supported manual-location cities (GET /api/v1/locations).
  /// Loads all pages by `meta.total` so the picker is complete.
  Future<List<LocationOption>> locations({String? search}) async {
    const pageSize = 100;
    final out = <LocationOption>[];
    final seen = <String>{};
    var offset = 0;
    for (var i = 0; i < 200; i++) {
      final resp = await api.get('/locations', auth: false, query: {
        if (search != null && search.trim().isNotEmpty) 'search': search.trim(),
        'limit': '$pageSize',
        'offset': '$offset',
      });
      final page = _list(resp, LocationOption.fromJson);
      if (page.isEmpty) break;
      for (final loc in page) {
        if (loc.key.isNotEmpty && seen.add(loc.key)) out.add(loc);
      }
      offset += page.length;
      final total = resp.total;
      if (total == null || total < 0 || offset >= total) break;
    }
    return out;
  }

  Future<Business> business(int id) async {
    final resp = await api.get('/businesses/$id', auth: false);
    return Business.fromJson(resp.data as Map<String, dynamic>);
  }

  Future<List<Category>> categories(int businessId) async {
    final resp =
        await api.get('/businesses/$businessId/categories', auth: false);
    return _list(resp, Category.fromJson);
  }

  /// Aggregate categories across all eligible businesses (GET /api/v1/categories).
  /// Returns the first page only (server default limit 20); use
  /// [categoriesAggregatePage] / [allCategories] to load everything.
  Future<List<Category>> categoriesAggregate() async {
    final resp = await api.get('/categories', auth: false);
    return _list(resp, Category.fromJson);
  }

  /// One page of aggregate categories with the server-reported total.
  Future<CategoryPage> categoriesAggregatePage({
    int limit = 100,
    int offset = 0,
  }) async {
    final resp = await api.get('/categories', auth: false, query: {
      'limit': '$limit',
      'offset': '$offset',
      'sort': 'key',
      'order': 'asc',
    });
    return CategoryPage(
      items: _list(resp, Category.fromJson),
      offset: offset,
      limit: limit,
      total: resp.total,
    );
  }

  /// Loads every aggregate category by paging on `meta.total`.
  ///
  /// * Uses server offset pagination; no client-side category cap.
  /// * Deduplicates across pages by normalized key (trim + lowercase), the
  ///   same identity the backend uses for its aggregate `key`.
  /// * Stops on an empty page, when `offset >= meta.total`, when the server
  ///   omits/invalidates `total`, or after [maxPages] safety iterations, so a
  ///   misbehaving server can never cause an infinite loop.
  Future<List<Category>> allCategories({
    int pageSize = 100,
    int maxPages = 200,
  }) async {
    final seen = <String>{};
    final out = <Category>[];
    var offset = 0;
    for (var i = 0; i < maxPages; i++) {
      final page = await categoriesAggregatePage(limit: pageSize, offset: offset);
      if (page.items.isEmpty) break;
      for (final c in page.items) {
        final k = (c.key ?? c.name).trim().toLowerCase();
        if (k.isEmpty || !seen.add(k)) continue;
        out.add(c);
      }
      offset += page.items.length;
      final total = page.total;
      if (total == null || total < 0 || offset >= total) break;
    }
    return out;
  }

  /// Services filtered by category name across businesses (GET /api/v1/services?category=).
  Future<List<ServiceItem>> servicesByCategory({
    required String category,
    String? search,
    int limit = 20,
    int offset = 0,
  }) async {
    final resp = await api.get('/services', auth: false, query: {
      'category': category,
      if (search != null && search.isNotEmpty) 'search': search,
      'limit': '$limit',
      'offset': '$offset',
    });
    return _list(resp, ServiceItem.fromJson);
  }

  /// One page of services filtered by category AND search, with server total.
  Future<Paged<ServiceItem>> servicesPage({
    required String category,
    String? search,
    int limit = 20,
    int offset = 0,
  }) async {
    final resp = await api.get('/services', auth: false, query: {
      'category': category,
      if (search != null && search.trim().isNotEmpty) 'search': search.trim(),
      'limit': '$limit',
      'offset': '$offset',
    });
    return Paged<ServiceItem>(
      items: _list(resp, ServiceItem.fromJson),
      offset: offset,
      limit: limit,
      total: resp.total,
    );
  }

  Future<List<ServiceItem>> servicesOfBusiness(int businessId) async {
    final resp =
        await api.get('/businesses/$businessId/services', auth: false);
    return _list(resp, ServiceItem.fromJson);
  }

  Future<ServiceItem> service(int id) async {
    final resp = await api.get('/services/$id', auth: false);
    return ServiceItem.fromJson(resp.data as Map<String, dynamic>);
  }

  Future<List<StaffMember>> serviceStaff(int serviceId) async {
    final resp = await api.get('/services/$serviceId/staff', auth: false);
    return _list(resp, StaffMember.fromJson);
  }

  Future<List<ServiceQuestion>> serviceQuestions(int serviceId) async {
    final resp = await api.get('/services/$serviceId/questions', auth: false);
    final items = _list(resp, ServiceQuestion.fromJson);
    items.sort((a, b) {
      final bySeq = a.sequence.compareTo(b.sequence);
      return bySeq != 0 ? bySeq : a.id.compareTo(b.id);
    });
    return items;
  }

  // ---- Availability ----------------------------------------------------
  Future<({String timezone, List<AvailabilityDate> dates})> availableDates({
    required int businessId,
    required int serviceId,
    int? staffId,
  }) async {
    final resp = await api.get('/availability/dates', auth: false, query: {
      'business_id': '$businessId',
      'service_id': '$serviceId',
      if (staffId != null) 'staff_id': '$staffId',
    });
    final data = resp.data as Map<String, dynamic>;
    return (
      timezone: (data['timezone'] as String?) ?? 'UTC',
      dates: _listData(data['dates'], AvailabilityDate.fromJson),
    );
  }

  Future<({String timezone, List<Slot> slots})> availableSlots({
    required int businessId,
    required int serviceId,
    required String date,
    int? staffId,
  }) async {
    final resp = await api.get('/availability/slots', auth: false, query: {
      'business_id': '$businessId',
      'service_id': '$serviceId',
      'date': date,
      if (staffId != null) 'staff_id': '$staffId',
    });
    final data = resp.data as Map<String, dynamic>;
    return (
      timezone: (data['timezone'] as String?) ?? 'UTC',
      slots: _listData(data['slots'], Slot.fromJson),
    );
  }

  // ---- Bookings ----------------------------------------------------------
  /// Creates a booking. Sends `answers` only when non-empty: an omitted
  /// field is contract-equivalent to `[]` (API_SPEC §5.4) and must never
  /// be null/object. `paymentOption` comes from server-reported options.
  Future<Booking> createBooking({
    required int businessId,
    required int serviceId,
    int? staffId,
    required String appointmentDate,
    required String startTime,
    String? paymentOption,
    String? customerNotes,
    List<Map<String, dynamic>> answers = const [],
    required String idempotencyKey,
  }) async {
    final body = <String, dynamic>{
      'business_id': businessId,
      'service_id': serviceId,
      if (staffId != null) 'staff_id': staffId,
      'appointment_date': appointmentDate,
      'start_time': startTime,
      if (paymentOption != null) 'payment_option': paymentOption,
      if (customerNotes != null && customerNotes.isNotEmpty)
        'customer_notes': customerNotes,
      if (answers.isNotEmpty) 'answers': answers,
    };
    final resp = await api.post('/bookings',
        body: body, idempotencyKey: idempotencyKey);
    return Booking.fromJson(resp.data as Map<String, dynamic>);
  }

  Future<List<Booking>> myBookings({
    String? status,
    String? statusGroup,
    int limit = 20,
    int offset = 0,
  }) async {
    final resp = await api.get('/bookings', query: {
      if (status != null) 'status': status,
      if (statusGroup != null) 'status_group': statusGroup,
      'limit': '$limit',
      'offset': '$offset',
    });
    return _list(resp, Booking.fromJson);
  }

  Future<Booking> booking(int id) async {
    final resp = await api.get('/bookings/$id');
    return Booking.fromJson(resp.data as Map<String, dynamic>);
  }

  Future<Booking> cancelBooking(int id, String reason) async {
    final resp = await api.post('/bookings/$id/cancel', body: {'reason': reason});
    return Booking.fromJson(resp.data as Map<String, dynamic>);
  }

  Future<Booking> rescheduleBooking(
    int id, {
    required String appointmentDate,
    required String startTime,
    int? staffId,
    required String idempotencyKey,
  }) async {
    final resp = await api.post(
      '/bookings/$id/reschedule',
      body: {
        'appointment_date': appointmentDate,
        'start_time': startTime,
        if (staffId != null) 'staff_id': staffId,
      },
      idempotencyKey: idempotencyKey,
    );
    return Booking.fromJson(resp.data as Map<String, dynamic>);
  }

  // ---- Devices (registration only when a real push token exists) -------
  /// FCM push is deferred (DEV_PLAN Stage 8–9); this is called only if the
  /// app later obtains a genuine platform token. No fabricated tokens.
  Future<int?> registerDevice({
    required String platform,
    required String deviceToken,
    String? deviceName,
    String? appVersion,
  }) async {
    final resp = await api.post('/devices', body: {
      'platform': platform,
      'device_token': deviceToken,
      if (deviceName != null) 'device_name': deviceName,
      if (appVersion != null) 'app_version': appVersion,
    });
    final data = resp.data as Map<String, dynamic>;
    final id = data['device_id'];
    return id is int ? id : null;
  }

  Future<void> deleteDevice(int deviceId) async {
    await api.delete('/devices/$deviceId');
  }

  // ---- Notifications (in-app) -------------------------------------------
  Future<List<AppNotification>> notifications(
      {bool unreadOnly = false, int limit = 20, int offset = 0}) async {
    final resp = await api.get('/notifications', query: {
      if (unreadOnly) 'unread_only': '1',
      'limit': '$limit',
      'offset': '$offset',
    });
    return _list(resp, AppNotification.fromJson);
  }

  Future<AppNotification> markRead(int id) async {
    final resp = await api.post('/notifications/$id/read',
        body: <String, dynamic>{});
    return AppNotification.fromJson(resp.data as Map<String, dynamic>);
  }

  Future<int> markAllRead() async {
    final resp =
        await api.post('/notifications/read-all', body: <String, dynamic>{});
    final data = resp.data as Map<String, dynamic>;
    return (data['updated_count'] as num?)?.toInt() ?? 0;
  }

  // ---- Payments (backend-authoritative; see PaymentService) -------------
  Future<PaymentDto> initiatePayment(
      int bookingId, String idempotencyKey) async {
    final resp = await api.post('/payments/initiate',
        body: {'booking_id': bookingId}, idempotencyKey: idempotencyKey);
    return PaymentDto.fromJson(resp.data as Map<String, dynamic>);
  }

  Future<PaymentDto> verifyPayment({
    required String paymentReference,
    required String providerOrderId,
    required String providerPaymentId,
    required String signature,
    required String idempotencyKey,
  }) async {
    final resp = await api.post('/payments/verify', body: {
      'payment_reference': paymentReference,
      'provider_order_id': providerOrderId,
      'provider_payment_id': providerPaymentId,
      'signature': signature,
    }, idempotencyKey: idempotencyKey);
    return PaymentDto.fromJson(resp.data as Map<String, dynamic>);
  }

  Future<PaymentDto> paymentStatus(String paymentReference) async {
    final resp = await api.get('/payments/$paymentReference');
    return PaymentDto.fromJson(resp.data as Map<String, dynamic>);
  }

  List<T> _list<T>(ApiResponse resp, T Function(Map<String, dynamic>) f) =>
      _listData(resp.data, f);

  List<T> _listData<T>(dynamic raw, T Function(Map<String, dynamic>) f) {
    if (raw is! List) return const [];
    return raw.whereType<Map<String, dynamic>>().map(f).toList();
  }
}
