/// Defensive DTO parsing for the frozen API contract. Every field is
/// parsed tolerantly (missing/null → null/empty) because the backend
/// contract allows nullable fields (e.g. specialization, image URLs).
/// Money stays a decimal string exactly as served (never recomputed).

int? _asInt(dynamic v) => v is int ? v : (v is num ? v.toInt() : (v is String ? int.tryParse(v) : null));
String? _asStr(dynamic v) => v?.toString();
bool _asBool(dynamic v) => v == true;
double? _asDouble(dynamic v) => v is num ? v.toDouble() : (v is String ? double.tryParse(v) : null);

class PaymentOption {
  final String code; // 'online' | 'pay_at_business'
  final String label;
  final bool available;
  const PaymentOption(
      {required this.code, required this.label, required this.available});
  factory PaymentOption.fromJson(Map<String, dynamic> j) => PaymentOption(
        code: _asStr(j['code']) ?? '',
        label: _asStr(j['label']) ?? (_asStr(j['code']) ?? ''),
        available: _asBool(j['available']),
      );
  bool get isOnline => code == 'online';
}

List<PaymentOption> parsePaymentOptions(dynamic raw) {
  if (raw is! List) return const [];
  return raw
      .whereType<Map<String, dynamic>>()
      .map(PaymentOption.fromJson)
      .toList();
}

class Business {
  final int id;
  final String name;
  final String? logoUrl;
  final String? coverImageUrl;
  final String? city;
  final String? timezone;
  final String? currency;
  final String? description;
  final String? phone;
  final String? whatsappNumber;
  final String? email;
  final String? address;
  final String? googleMapsUrl;
  final String? bookingInstructions;
  final String? cancellationPolicy;
  final String? reschedulingPolicy;
  final String? termsAndConditions;
  final String? privacyPolicy;
  final String? openingHours;
  final String? closingHours;
  final List<PaymentOption> paymentOptions;

  /// Kilometres from the queried GPS point; present only on nearby responses.
  final double? distanceKm;

  const Business({
    required this.id,
    required this.name,
    this.logoUrl,
    this.coverImageUrl,
    this.city,
    this.timezone,
    this.currency,
    this.description,
    this.phone,
    this.whatsappNumber,
    this.email,
    this.address,
    this.googleMapsUrl,
    this.bookingInstructions,
    this.cancellationPolicy,
    this.reschedulingPolicy,
    this.termsAndConditions,
    this.privacyPolicy,
    this.openingHours,
    this.closingHours,
    this.paymentOptions = const [],
    this.distanceKm,
  });

  factory Business.fromJson(Map<String, dynamic> j) => Business(
        id: _asInt(j['id']) ?? 0,
        name: _asStr(j['name']) ?? 'Business',
        logoUrl: _asStr(j['logo_url']),
        coverImageUrl: _asStr(j['cover_image_url']),
        city: _asStr(j['city']),
        timezone: _asStr(j['timezone']),
        currency: _asStr(j['currency']),
        description: _asStr(j['description']),
        phone: _asStr(j['phone']),
        whatsappNumber: _asStr(j['whatsapp_number']),
        email: _asStr(j['email']),
        address: _asStr(j['address']),
        googleMapsUrl: _asStr(j['google_maps_url']),
        bookingInstructions: _asStr(j['booking_instructions']),
        cancellationPolicy: _asStr(j['cancellation_policy']),
        reschedulingPolicy: _asStr(j['rescheduling_policy']),
        termsAndConditions: _asStr(j['terms_and_conditions']),
        privacyPolicy: _asStr(j['privacy_policy']),
        openingHours: _asStr(j['opening_hours']),
        closingHours: _asStr(j['closing_hours']),
        paymentOptions: parsePaymentOptions(j['payment_options']),
        distanceKm: _asDouble(j['distance_km']),
      );
}

/// One supported manual-location city (GET /api/v1/locations).
class LocationOption {
  final String key;
  final String name;
  final int businessCount;
  const LocationOption(
      {required this.key, required this.name, this.businessCount = 0});
  factory LocationOption.fromJson(Map<String, dynamic> j) => LocationOption(
        key: (_asStr(j['key']) ?? '').trim().toLowerCase(),
        name: _asStr(j['name']) ?? (_asStr(j['key']) ?? ''),
        businessCount: _asInt(j['business_count']) ?? 0,
      );
}

/// Generic paged list result with the server-reported total.
class Paged<T> {
  final List<T> items;
  final int offset;
  final int limit;
  final int? total;
  const Paged(
      {required this.items, required this.offset, required this.limit, this.total});
}

class Category {
  final int? id;
  final String? key;
  final String name;
  final String? imageUrl;
  final int? businessCount;
  const Category({this.id, this.key, required this.name, this.imageUrl, this.businessCount});
  factory Category.fromJson(Map<String, dynamic> j) => Category(
        id: _asInt(j['id']),
        key: _asStr(j['key']),
        name: _asStr(j['name']) ?? '',
        imageUrl: _asStr(j['image_url']),
        businessCount: _asInt(j['business_count']),
      );
}

/// One page of aggregate categories plus the server-reported total.
class CategoryPage {
  final List<Category> items;
  final int offset;
  final int limit;
  final int? total;
  const CategoryPage({
    required this.items,
    required this.offset,
    required this.limit,
    this.total,
  });
}

class ServiceItem {
  final int id;
  final int businessId;
  final String? businessName;
  final String name;
  final String? code;
  final int? categoryId;
  final String? description;
  final String? imageUrl;
  final int? durationMinutes;
  final String? price; // decimal string as served
  final String? currency;
  final bool onlineBookingEnabled;
  final int? bufferBeforeMinutes;
  final int? bufferAfterMinutes;
  final int? slotIntervalMinutes;
  final String? bookingInstructions;
  final String? cancellationPolicy;
  final String? location;
  final List<PaymentOption> paymentOptions;

  const ServiceItem({
    required this.id,
    required this.businessId,
    this.businessName,
    required this.name,
    this.code,
    this.categoryId,
    this.description,
    this.imageUrl,
    this.durationMinutes,
    this.price,
    this.currency,
    this.onlineBookingEnabled = true,
    this.bufferBeforeMinutes,
    this.bufferAfterMinutes,
    this.slotIntervalMinutes,
    this.bookingInstructions,
    this.cancellationPolicy,
    this.location,
    this.paymentOptions = const [],
  });

  factory ServiceItem.fromJson(Map<String, dynamic> j) => ServiceItem(
        id: _asInt(j['id']) ?? 0,
        businessId: _asInt(j['business_id']) ?? 0,
        businessName: _asStr(j['business_name']),
        name: _asStr(j['name']) ?? 'Service',
        code: _asStr(j['code']),
        categoryId: _asInt(j['category_id']),
        description: _asStr(j['description']),
        imageUrl: _asStr(j['image_url']),
        durationMinutes: _asInt(j['duration_minutes']),
        price: _asStr(j['price']),
        currency: _asStr(j['currency']),
        onlineBookingEnabled: j['online_booking_enabled'] != false,
        bufferBeforeMinutes: _asInt(j['buffer_before_minutes']),
        bufferAfterMinutes: _asInt(j['buffer_after_minutes']),
        slotIntervalMinutes: _asInt(j['slot_interval_minutes']),
        bookingInstructions: _asStr(j['booking_instructions']),
        cancellationPolicy: _asStr(j['cancellation_policy']),
        location: _asStr(j['location']),
        paymentOptions: parsePaymentOptions(j['payment_options']),
      );
}

class StaffMember {
  final int id;
  final String name;
  final String? profileImageUrl;
  final String? description;
  final String? specialization;
  final int? experienceYears;
  final bool bookingEnabled;
  const StaffMember({
    required this.id,
    required this.name,
    this.profileImageUrl,
    this.description,
    this.specialization,
    this.experienceYears,
    this.bookingEnabled = true,
  });
  factory StaffMember.fromJson(Map<String, dynamic> j) => StaffMember(
        id: _asInt(j['id']) ?? 0,
        name: _asStr(j['name']) ?? 'Staff',
        profileImageUrl: _asStr(j['profile_image_url']),
        description: _asStr(j['description']),
        specialization: _asStr(j['specialization']),
        experienceYears: _asInt(j['experience_years']),
        bookingEnabled: j['booking_enabled'] != false,
      );
}

class ServiceQuestion {
  final int id;
  final String name;
  final String questionType; // text | multiline_text | dropdown | yesno
  final bool isRequired;
  final List<String> selectionOptions;
  final int sequence;
  const ServiceQuestion({
    required this.id,
    required this.name,
    required this.questionType,
    required this.isRequired,
    this.selectionOptions = const [],
    this.sequence = 0,
  });
  factory ServiceQuestion.fromJson(Map<String, dynamic> j) => ServiceQuestion(
        id: _asInt(j['id']) ?? 0,
        name: _asStr(j['name']) ?? 'Question',
        questionType: _asStr(j['question_type']) ?? 'text',
        isRequired: _asBool(j['is_required']),
        selectionOptions: (j['selection_options'] is List)
            ? (j['selection_options'] as List).map((e) => '$e').toList()
            : const [],
        sequence: _asInt(j['sequence']) ?? 0,
      );
}

class AvailabilityDate {
  final String date; // YYYY-MM-DD (business-local)
  final bool available;
  const AvailabilityDate({required this.date, required this.available});
  factory AvailabilityDate.fromJson(Map<String, dynamic> j) =>
      AvailabilityDate(
        date: _asStr(j['date']) ?? '',
        available: _asBool(j['available']),
      );
}

class Slot {
  final String start; // HH:MM business-local
  final String end;
  final bool available;
  const Slot({required this.start, required this.end, this.available = true});
  factory Slot.fromJson(Map<String, dynamic> j) => Slot(
        start: _asStr(j['start']) ?? '',
        end: _asStr(j['end']) ?? '',
        available: j['available'] != false,
      );
}

class Customer {
  final int id;
  final String name;
  final String mobileNumber;
  final String? email;
  const Customer(
      {required this.id,
      required this.name,
      required this.mobileNumber,
      this.email});
  factory Customer.fromJson(Map<String, dynamic> j) => Customer(
        id: _asInt(j['id']) ?? 0,
        name: _asStr(j['name']) ?? '',
        mobileNumber: _asStr(j['mobile_number']) ?? '',
        email: _asStr(j['email']),
      );
}

class Booking {
  final int bookingId;
  final String? bookingNumber;
  final int businessId;
  final String? businessName;
  final int serviceId;
  final String? serviceName;
  final int? staffId;
  final String? staffName;
  final String status;
  final String? paymentOption;
  final String paymentStatus;
  final String? paymentReference;
  final bool reconciliationRequired;
  final String? totalAmount;
  final String? currency;
  final String? date;
  final String? startTime;
  final String? endTime;
  final String? timezone;
  final String? startDatetimeUtc;
  final bool holdActive;
  final String? holdExpiresAt;
  final bool cancellationEligible;
  final bool rescheduleEligible;
  final String? cancellationReason;
  final String? createdAt;
  final String? previousStartDatetime;
  final String? previousEndDatetime;
  final List<Map<String, dynamic>> answers;

  const Booking({
    required this.bookingId,
    required this.status,
    required this.paymentStatus,
    this.bookingNumber,
    required this.businessId,
    this.businessName,
    required this.serviceId,
    this.serviceName,
    this.staffId,
    this.staffName,
    this.paymentOption,
    this.paymentReference,
    this.reconciliationRequired = false,
    this.totalAmount,
    this.currency,
    this.date,
    this.startTime,
    this.endTime,
    this.timezone,
    this.startDatetimeUtc,
    this.holdActive = false,
    this.holdExpiresAt,
    this.cancellationEligible = false,
    this.rescheduleEligible = false,
    this.cancellationReason,
    this.createdAt,
    this.previousStartDatetime,
    this.previousEndDatetime,
    this.answers = const [],
  });

  factory Booking.fromJson(Map<String, dynamic> j) => Booking(
        bookingId: _asInt(j['booking_id']) ?? _asInt(j['id']) ?? 0,
        status: _asStr(j['status']) ?? '',
        paymentStatus: _asStr(j['payment_status']) ?? 'unpaid',
        bookingNumber: _asStr(j['booking_number']),
        businessId: _asInt(j['business_id']) ?? 0,
        businessName: _asStr(j['business_name']),
        serviceId: _asInt(j['service_id']) ?? 0,
        serviceName: _asStr(j['service_name']),
        staffId: _asInt(j['staff_id']),
        staffName: _asStr(j['staff_name']),
        paymentOption: _asStr(j['payment_option']),
        paymentReference: _asStr(j['payment_reference']),
        reconciliationRequired: _asBool(j['reconciliation_required']),
        totalAmount: _asStr(j['total_amount']),
        currency: _asStr(j['currency']),
        date: _asStr(j['date']),
        startTime: _asStr(j['start_time']),
        endTime: _asStr(j['end_time']),
        timezone: _asStr(j['timezone']),
        startDatetimeUtc: _asStr(j['start_datetime_utc']),
        holdActive: _asBool(j['hold_active']),
        holdExpiresAt: _asStr(j['hold_expires_at']),
        cancellationEligible: _asBool(j['cancellation_eligible']),
        rescheduleEligible: _asBool(j['reschedule_eligible']),
        cancellationReason: _asStr(j['cancellation_reason']),
        createdAt: _asStr(j['created_at']),
        previousStartDatetime: _asStr(j['previous_start_datetime']),
        previousEndDatetime: _asStr(j['previous_end_datetime']),
        answers: (j['answers'] is List)
            ? (j['answers'] as List)
                .whereType<Map<String, dynamic>>()
                .toList()
            : const [],
      );
}

class AppNotification {
  final int id;
  final String type;
  final String title;
  final String body;
  final bool isRead;
  final String? createdAt;
  final int? bookingId;
  final String? bookingNumber;
  const AppNotification({
    required this.id,
    required this.type,
    required this.title,
    required this.body,
    required this.isRead,
    this.createdAt,
    this.bookingId,
    this.bookingNumber,
  });
  factory AppNotification.fromJson(Map<String, dynamic> j) => AppNotification(
        id: _asInt(j['id']) ?? 0,
        type: _asStr(j['type']) ?? '',
        title: _asStr(j['title']) ?? '',
        body: _asStr(j['body']) ?? '',
        isRead: _asBool(j['is_read']),
        createdAt: _asStr(j['created_at']),
        bookingId: _asInt(j['booking_id']),
        bookingNumber: _asStr(j['booking_number']),
      );
}

/// Frozen Payment DTO (API_SPEC §7.3). [providerKeyId] is Razorpay's
/// **public** key identifier only — secrets are never returned by the API.
class PaymentDto {
  final String paymentReference;
  final int bookingId;
  final String? bookingNumber;
  final String provider;
  final String amount; // decimal string, server-computed
  final String currency;
  final String paymentStatus; // unpaid|pending|paid|failed
  final String intentState;
  final String? providerOrderId;
  final String? providerKeyId;
  final bool holdActive;
  final String? holdExpiresAt;
  final bool reconciliationRequired;

  const PaymentDto({
    required this.paymentReference,
    required this.bookingId,
    required this.provider,
    required this.amount,
    required this.currency,
    required this.paymentStatus,
    required this.intentState,
    required this.reconciliationRequired,
    this.bookingNumber,
    this.providerOrderId,
    this.providerKeyId,
    this.holdActive = false,
    this.holdExpiresAt,
  });

  factory PaymentDto.fromJson(Map<String, dynamic> j) => PaymentDto(
        paymentReference: _asStr(j['payment_reference']) ?? '',
        bookingId: _asInt(j['booking_id']) ?? 0,
        bookingNumber: _asStr(j['booking_number']),
        provider: _asStr(j['provider']) ?? 'appointment_razorpay',
        amount: _asStr(j['amount']) ?? '0',
        currency: _asStr(j['currency']) ?? '',
        paymentStatus: _asStr(j['payment_status']) ?? 'pending',
        intentState: _asStr(j['intent_state']) ?? '',
        providerOrderId: _asStr(j['provider_order_id']),
        providerKeyId: _asStr(j['provider_key_id']),
        holdActive: _asBool(j['hold_active']),
        holdExpiresAt: _asStr(j['hold_expires_at']),
        reconciliationRequired: _asBool(j['reconciliation_required']),
      );

  bool get isPaid => paymentStatus == 'paid';
  bool get isOutcomeUnknown => intentState == 'outcome_unknown';
  bool get canOpenCheckout =>
      providerOrderId != null &&
      providerOrderId!.isNotEmpty &&
      providerKeyId != null &&
      providerKeyId!.isNotEmpty &&
      !isOutcomeUnknown;
}
