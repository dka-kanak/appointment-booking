// Task 5 — DTO and Model Fields (Flutter parser + display tests).
//
// Pure unit tests over the additive Task 5 fields:
//   T5.1 staff specialization / experience_years
//   T5.2 business opening_hours / closing_hours
//   T5.4 zero-only discount/tax display (no API keys added)
//   T5.5 previous-slot lineage snapshot (detail-only DTO field)
//
// No network, no DB, no device.

import 'package:appointment_booking/core/api_client.dart';
import 'package:appointment_booking/core/session_store.dart';
import 'package:appointment_booking/data/repositories.dart';
import 'package:appointment_booking/models/models.dart';
import 'package:appointment_booking/screens/booking_flow.dart';
import 'package:appointment_booking/screens/home_screens.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

ApiClient _dummyApi() => ApiClient(
  SessionStore(_MemStore()),
  baseUrl: 'http://127.0.0.1:8092',
  httpClient: MockClient((_) async => http.Response('{}', 200)),
);

class _MemStore implements TokenStore {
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

void main() {
  group('T5.1 StaffMember parsing', () {
    test('parses specialization and experience_years when present', () {
      final staff = StaffMember.fromJson({
        'id': 7,
        'name': 'Raj Sharma',
        'profile_image_url': null,
        'description': 'Senior stylist',
        'specialization': 'Hair Stylist',
        'experience_years': 6,
        'booking_enabled': true,
      });
      expect(staff.specialization, 'Hair Stylist');
      expect(staff.experienceYears, 6);
      expect(staff.description, 'Senior stylist');
    });

    test('unset nullable fields parse to null', () {
      final staff = StaffMember.fromJson({
        'id': 8,
        'name': 'New Staff',
        'specialization': null,
        'experience_years': null,
        'booking_enabled': true,
      });
      expect(staff.specialization, isNull);
      expect(staff.experienceYears, isNull);
    });

    test('missing keys parse tolerantly to null', () {
      final staff = StaffMember.fromJson({'id': 9, 'name': 'Legacy'});
      expect(staff.specialization, isNull);
      expect(staff.experienceYears, isNull);
    });

    test('experience_years tolerates numeric string', () {
      final staff = StaffMember.fromJson({
        'id': 10,
        'name': 'Stringy',
        'experience_years': '4',
      });
      expect(staff.experienceYears, 4);
    });
  });

  group('T5.2 Business hours parsing', () {
    test('parses opening_hours and closing_hours when present', () {
      final business = Business.fromJson({
        'id': 1,
        'name': 'Kolkata Business',
        'opening_hours': '09:00',
        'closing_hours': '18:00',
      });
      expect(business.openingHours, '09:00');
      expect(business.closingHours, '18:00');
    });

    test('explicit null / missing keys parse to null', () {
      final business = Business.fromJson({
        'id': 2,
        'name': 'No Schedule',
        'opening_hours': null,
        'closing_hours': null,
      });
      expect(business.openingHours, isNull);
      expect(business.closingHours, isNull);

      final legacy = Business.fromJson({'id': 3, 'name': 'Legacy'});
      expect(legacy.openingHours, isNull);
      expect(legacy.closingHours, isNull);
    });
  });

  group('T5.5 Booking previous-slot lineage parsing', () {
    test('parses previous_start_datetime / previous_end_datetime', () {
      final booking = Booking.fromJson({
        'booking_id': 11,
        'status': 'confirmed',
        'payment_status': 'unpaid',
        'business_id': 1,
        'service_id': 2,
        'start_datetime_utc': '2026-12-16T08:30:00Z',
        'end_datetime_utc': '2026-12-16T09:00:00Z',
        'previous_start_datetime': '2026-12-16T04:30:00Z',
        'previous_end_datetime': '2026-12-16T05:00:00Z',
      });
      expect(booking.previousStartDatetime, '2026-12-16T04:30:00Z');
      expect(booking.previousEndDatetime, '2026-12-16T05:00:00Z');
    });

    test('unrescheduled booking keeps previous slot null', () {
      final booking = Booking.fromJson({
        'booking_id': 12,
        'status': 'confirmed',
        'payment_status': 'unpaid',
        'business_id': 1,
        'service_id': 2,
        'previous_start_datetime': null,
        'previous_end_datetime': null,
      });
      expect(booking.previousStartDatetime, isNull);
      expect(booking.previousEndDatetime, isNull);
    });

    test('list/create DTOs without the detail-only keys parse to null', () {
      final booking = Booking.fromJson({
        'booking_id': 13,
        'status': 'pending_confirmation',
        'payment_status': 'unpaid',
        'business_id': 1,
        'service_id': 2,
      });
      expect(booking.previousStartDatetime, isNull);
      expect(booking.previousEndDatetime, isNull);
    });
  });

  group('T5.4 zero-only breakdown does not add API keys', () {
    test('Booking.fromJson ignores client-injected financial values', () {
      // The frozen §5.10 Booking DTO has no discount/tax keys; even if a
      // payload carries them, the model exposes only the server total.
      final booking = Booking.fromJson({
        'booking_id': 14,
        'status': 'confirmed',
        'payment_status': 'unpaid',
        'business_id': 1,
        'service_id': 2,
        'total_amount': '500.00',
        'currency': 'INR',
        'discount': '100.00',
        'tax_amount': '50.00',
      });
      expect(booking.totalAmount, '500.00');
      expect(booking.currency, 'INR');
    });
  });

  group('T5 UI smoke (existing screens render Task 5 values)', () {
    testWidgets('staff select card shows specialization + experience', (
      tester,
    ) async {
      final repo = _FakeRepoForStaff(_dummyApi());
      await tester.pumpWidget(
        MaterialApp(
          home: StaffSelectScreen(
            repo: repo,
            session: SessionStore(_MemStore()),
            business: const Business(id: 1, name: 'Biz'),
            service: const ServiceItem(id: 2, businessId: 1, name: 'Haircut'),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.textContaining('Dermatology'), findsOneWidget);
      expect(find.textContaining('7 yrs experience'), findsOneWidget);
    });

    testWidgets('business detail shows opening/closing hours when present', (
      tester,
    ) async {
      final repo = _FakeBizRepo(_dummyApi());
      await tester.pumpWidget(
        MaterialApp(
          home: BusinessDetailScreen(
            repo: repo,
            session: SessionStore(_MemStore()),
            businessId: 1,
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('About'));
      await tester.pumpAndSettle();
      expect(find.textContaining('09:00 – 18:00'), findsOneWidget);
    });
  });
}

class _FakeRepoForStaff extends CustomerRepository {
  _FakeRepoForStaff(super.api);
  @override
  Future<List<StaffMember>> serviceStaff(int serviceId) async => const [
    StaffMember(
      id: 1,
      name: 'Dr. Alice',
      specialization: 'Dermatology',
      experienceYears: 7,
    ),
  ];
}

class _FakeBizRepo extends CustomerRepository {
  _FakeBizRepo(super.api);
  @override
  Future<Business> business(int id) async => Business.fromJson({
    'id': 1,
    'name': 'Kolkata Business',
    'opening_hours': '09:00',
    'closing_hours': '18:00',
    'payment_options': [],
  });
  @override
  Future<List<Category>> categories(int businessId) async => const [];
  @override
  Future<List<ServiceItem>> servicesOfBusiness(int id) async => const [];
}
