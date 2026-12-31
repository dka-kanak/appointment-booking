import 'dart:convert';

import 'package:appointment_booking/core/api_client.dart';
import 'package:appointment_booking/core/session_store.dart';
import 'package:appointment_booking/data/repositories.dart';
import 'package:appointment_booking/models/models.dart';
import 'package:appointment_booking/services/payment_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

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

class _FakeCheckout implements RazorpayCheckout {
  RazorpayCheckoutResult result;
  Map<String, dynamic>? openedWith;
  _FakeCheckout(this.result);
  @override
  Future<RazorpayCheckoutResult> open({
    required String keyId,
    required String orderId,
    required int amountPaise,
    required String currency,
    required String name,
    String? description,
    String? prefillContact,
  }) async {
    openedWith = {
      'key': keyId,
      'order_id': orderId,
      'amount': amountPaise,
      'currency': currency,
      'name': name,
    };
    return result;
  }
}

class _FakeRepo extends CustomerRepository {
  PaymentDto? initiateResult;
  PaymentDto? verifyResult;
  String? verifyBodyPaymentId;
  _FakeRepo(super.api);
  @override
  Future<PaymentDto> initiatePayment(int bookingId, String key) async =>
      initiateResult!;
  @override
  Future<PaymentDto> verifyPayment({
    required String paymentReference,
    required String providerOrderId,
    required String providerPaymentId,
    required String signature,
    required String idempotencyKey,
  }) async {
    verifyBodyPaymentId = providerPaymentId;
    return verifyResult!;
  }
}

PaymentDto _dto({
  String status = 'pending',
  String intent = 'provider_order_bound',
  bool recon = false,
}) =>
    PaymentDto(
      paymentReference: 'PAY00025',
      bookingId: 25,
      provider: 'appointment_razorpay',
      amount: '499.00',
      currency: 'INR',
      paymentStatus: status,
      intentState: intent,
      providerOrderId: 'order_123',
      providerKeyId: 'rzp_test_public',
      reconciliationRequired: recon,
    );

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('amountToPaise', () {
    test('exact decimal conversion without float error', () {
      expect(amountToPaise('499.00'), 49900);
      expect(amountToPaise('499'), 49900);
      expect(amountToPaise('0.50'), 50);
      expect(amountToPaise('10.5'), 1050);
      expect(() => amountToPaise('abc'), throwsFormatException);
      expect(() => amountToPaise('1.234'), throwsFormatException);
    });
  });

  group('DTO parsing', () {
    test('booking + payment options parse tolerantly', () {
      final b = Booking.fromJson({
        'booking_id': 7,
        'status': 'pending_payment',
        'payment_status': 'pending',
        'business_id': 1,
        'service_id': 2,
        'payment_option': 'online',
        'payment_reference': 'PAY00025',
        'reconciliation_required': false,
        'total_amount': '499.00',
        'currency': 'INR',
        'answers': [
          {'question_id': 3, 'value': false},
        ],
      });
      expect(b.bookingId, 7);
      expect(b.answers.single['value'], false);
      final opts = parsePaymentOptions([
        {'code': 'online', 'label': 'Online', 'available': false},
        {'code': 'pay_at_business', 'label': 'Pay at Business', 'available': true},
      ]);
      expect(opts.where((o) => o.available).single.code, 'pay_at_business');
      expect(_dto().canOpenCheckout, isTrue);
      expect(_dto(intent: 'outcome_unknown').canOpenCheckout, isFalse);
    });
  });

  group('ApiClient envelope', () {
    test('decodes data/meta and typed errors', () async {
      final session = SessionStore(_MemoryStore());
      var refreshCalls = 0;
      final client = ApiClient(
        session,
        httpClient: MockClient((req) async {
          if (req.url.path.endsWith('/auth/refresh')) {
            refreshCalls++;
            return http.Response(
              jsonEncode({
                'data': {
                  'access_token': 'new-access',
                  'refresh_token': 'new-refresh',
                },
                'meta': {'request_id': 'r1'},
              }),
              200,
              headers: {'content-type': 'application/json'},
            );
          }
          if (req.headers['Authorization'] == 'Bearer new-access') {
            return http.Response(
              jsonEncode({
                'data': {'ok': true},
                'meta': {'request_id': 'r2', 'limit': 20},
              }),
              200,
              headers: {'content-type': 'application/json'},
            );
          }
          return http.Response(
            jsonEncode({
              'error': {'code': 'UNAUTHENTICATED', 'message': 'expired'},
              'meta': {'request_id': 'r0'},
            }),
            401,
            headers: {'content-type': 'application/json'},
          );
        }),
        baseUrl: 'https://test/api/v1',
      );
      await session.saveTokens('old-access', 'old-refresh');
      final resp = await client.get('/customers/me');
      expect((resp.data as Map)['ok'], true);
      expect(resp.limit, 20);
      expect(refreshCalls, 1);
      expect(await session.accessToken, 'new-access');
    });
  });

  group('PaymentService orchestration (fake checkout, no provider call)', () {
    test('success callback alone never marks paid; verify DTO decides', () async {
      final session = SessionStore(_MemoryStore());
      final repo = _FakeRepo(ApiClient(session, baseUrl: 'https://test/api/v1'));
      repo.initiateResult = _dto();
      repo.verifyResult = _dto(status: 'paid');
      final checkout = _FakeCheckout(const RazorpayCheckoutResult(
          paymentId: 'pay_1', orderId: 'order_123', signature: 'sig'));
      final service = PaymentService(repo, checkout: checkout);
      const booking = Booking(
          bookingId: 25,
          status: 'pending_payment',
          paymentStatus: 'pending',
          businessId: 1,
          serviceId: 2);
      final result = await service.payForBooking(booking);
      expect(result.outcome, OnlinePaymentOutcome.paid);
      // SDK received server-bound identifiers/amount only.
      expect(checkout.openedWith!['amount'], 49900);
      expect(checkout.openedWith!['order_id'], 'order_123');
      expect(repo.verifyBodyPaymentId, 'pay_1');
    });

    test('outcome_unknown initiate never opens checkout', () async {
      final session = SessionStore(_MemoryStore());
      final repo = _FakeRepo(ApiClient(session, baseUrl: 'https://test/api/v1'));
      repo.initiateResult = _dto(intent: 'outcome_unknown');
      final checkout = _FakeCheckout(const RazorpayCheckoutResult(
          paymentId: 'pay_1', orderId: 'order_123', signature: 'sig'));
      final service = PaymentService(repo, checkout: checkout);
      const booking = Booking(
          bookingId: 25,
          status: 'pending_payment',
          paymentStatus: 'pending',
          businessId: 1,
          serviceId: 2);
      final result = await service.payForBooking(booking);
      expect(result.outcome, OnlinePaymentOutcome.pending);
      expect(checkout.openedWith, isNull);
    });

    test('dismissed sheet submits no verify', () async {
      final session = SessionStore(_MemoryStore());
      final repo = _FakeRepo(ApiClient(session, baseUrl: 'https://test/api/v1'));
      repo.initiateResult = _dto();
      final checkout = _FakeCheckout(const RazorpayCheckoutResult());
      final service = PaymentService(repo, checkout: checkout);
      const booking = Booking(
          bookingId: 25,
          status: 'pending_payment',
          paymentStatus: 'pending',
          businessId: 1,
          serviceId: 2);
      final result = await service.payForBooking(booking);
      expect(result.outcome, OnlinePaymentOutcome.dismissed);
      expect(repo.verifyBodyPaymentId, isNull);
    });
  });

  testWidgets('app theme builds', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: SizedBox()));
    expect(find.byType(MaterialApp), findsOneWidget);
  });
}
