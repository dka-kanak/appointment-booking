import 'dart:async';

import 'package:razorpay_flutter/razorpay_flutter.dart';

import '../core/api_client.dart';
import '../data/repositories.dart';
import '../models/models.dart';

/// Outcome categories for the online-payment flow (API_SPEC §7.9).
/// The server DTO is authoritative in every branch — a client/SDK result
/// alone never marks a booking paid.
enum OnlinePaymentOutcome {
  /// Verified paid (200 + payment_status=paid). Refresh booking to render.
  paid,

  /// Authoritative provider-confirmed failure (200 + failed).
  failed,

  /// Neutral pending/confirming state (202 outcome_unknown/non-terminal).
  pending,

  /// Under manual review (reconciliation_required / binding conflict).
  reconciliation,

  /// User closed the provider sheet without a result; nothing submitted.
  dismissed,

  /// Client-side failure/cancel callback; server state unchanged, refresh.
  clientFailed,
}

class OnlinePaymentResult {
  final OnlinePaymentOutcome outcome;
  final PaymentDto? dto;
  final String? message;
  const OnlinePaymentResult(this.outcome, {this.dto, this.message});
}

/// Abstraction over the Razorpay checkout sheet so host-side tests never
/// open a real checkout (and this codebase never calls the provider
/// during development verification).
abstract class RazorpayCheckout {
  Future<RazorpayCheckoutResult> open({
    required String keyId,
    required String orderId,
    required int amountPaise,
    required String currency,
    required String name,
    String? description,
    String? prefillContact,
  });
}

class RazorpayCheckoutResult {
  final String? paymentId;
  final String? orderId;
  final String? signature;
  final String? errorCode;
  final String? errorDescription;
  const RazorpayCheckoutResult({
    this.paymentId,
    this.orderId,
    this.signature,
    this.errorCode,
    this.errorDescription,
  });
  bool get hasPaymentResult =>
      paymentId != null && orderId != null && signature != null;
}

class LiveRazorpayCheckout implements RazorpayCheckout {
  @override
  Future<RazorpayCheckoutResult> open({
    required String keyId,
    required String orderId,
    required int amountPaise,
    required String currency,
    required String name,
    String? description,
    String? prefillContact,
  }) {
    final completer = Completer<RazorpayCheckoutResult>();
    final razorpay = Razorpay();
    void done(RazorpayCheckoutResult r) {
      if (!completer.isCompleted) completer.complete(r);
      razorpay.clear();
    }

    razorpay.on('payment.success', (PaymentSuccessResponse r) {
      done(RazorpayCheckoutResult(
        paymentId: r.paymentId,
        orderId: r.orderId,
        signature: r.signature,
      ));
    });
    razorpay.on('payment.error', (PaymentFailureResponse r) {
      done(RazorpayCheckoutResult(
        errorCode: r.code?.toString(),
        errorDescription: r.message,
      ));
    });
    razorpay.on('external.wallet', (ExternalWalletResponse r) {
      done(RazorpayCheckoutResult(
        errorCode: 'external_wallet',
        errorDescription: 'External wallet: ${r.walletName ?? ''}',
      ));
    });
    razorpay.open({
      'key': keyId,
      'order_id': orderId,
      'amount': amountPaise,
      'currency': currency,
      'name': name,
      if (description != null) 'description': description,
      'prefill': {
        if (prefillContact != null) 'contact': prefillContact,
      },
      // Full capture only (PRD §9.1); no partial/manual capture paths.
      'capture': true,
    });
    return completer.future;
  }
}

/// Orchestrates: initiate (server binds order+amount) → Razorpay checkout
/// (public key id + order id from the DTO only) → verify (strict 4-field
/// body). Amount/currency are **never** client-computed for authority —
/// paise conversion is only the SDK transport encoding of the server DTO
/// amount. Online is offered only when the server reports it available.
class PaymentService {
  final CustomerRepository repo;
  final RazorpayCheckout checkout;
  PaymentService(this.repo, {RazorpayCheckout? checkout})
      : checkout = checkout ?? LiveRazorpayCheckout();

  Future<OnlinePaymentResult> payForBooking(
    Booking booking, {
    String businessName = 'Appointment Booking',
    String? prefillContact,
  }) async {
    // 1) Initiate — one stable key per user attempt.
    final initKey = ApiClient.newIdempotencyKey();
    final PaymentDto dto;
    try {
      dto = await repo.initiatePayment(booking.bookingId, initKey);
    } on ApiException catch (e) {
      return OnlinePaymentResult(
        e.code == 'RECONCILIATION_REQUIRED' ||
                e.code == 'PAYMENT_BINDING_CONFLICT'
            ? OnlinePaymentOutcome.reconciliation
            : OnlinePaymentOutcome.clientFailed,
        message: e.message,
      );
    }

    if (dto.isPaid) {
      return OnlinePaymentResult(OnlinePaymentOutcome.paid, dto: dto);
    }
    if (dto.reconciliationRequired) {
      return OnlinePaymentResult(OnlinePaymentOutcome.reconciliation,
          dto: dto);
    }
    if (dto.isOutcomeUnknown || !dto.canOpenCheckout) {
      // 202 non-terminal / no order bound: neutral pending, never a
      // second order (API_SPEC §7.9).
      return OnlinePaymentResult(OnlinePaymentOutcome.pending, dto: dto);
    }

    // 2) Checkout with server-bound identifiers only.
    final result = await checkout.open(
      keyId: dto.providerKeyId!,
      orderId: dto.providerOrderId!,
      amountPaise: amountToPaise(dto.amount),
      currency: dto.currency,
      name: businessName,
      description: 'Booking ${dto.bookingNumber ?? dto.bookingId}',
      prefillContact: prefillContact,
    );

    if (!result.hasPaymentResult) {
      // Dismissed / failed in sheet: submit nothing fabricated; the
      // caller refreshes server state.
      final dismissed = result.errorCode == null ||
          result.errorCode == 'external_wallet';
      return OnlinePaymentResult(
        dismissed
            ? OnlinePaymentOutcome.dismissed
            : OnlinePaymentOutcome.clientFailed,
        dto: dto,
        message: result.errorDescription,
      );
    }

    // 3) Verify with one stable key for this attempt.
    final verifyKey = ApiClient.newIdempotencyKey();
    try {
      final verified = await repo.verifyPayment(
        paymentReference: dto.paymentReference,
        providerOrderId: result.orderId!,
        providerPaymentId: result.paymentId!,
        signature: result.signature!,
        idempotencyKey: verifyKey,
      );
      return _mapVerified(verified);
    } on ApiException catch (e) {
      if (e.code == 'PAYMENT_BINDING_CONFLICT' ||
          e.code == 'RECONCILIATION_REQUIRED') {
        return OnlinePaymentResult(OnlinePaymentOutcome.reconciliation,
            dto: dto, message: e.message);
      }
      if (e.statusCode == 202) {
        return OnlinePaymentResult(OnlinePaymentOutcome.pending,
            dto: dto, message: e.message);
      }
      // Includes 422 PAYMENT_NOT_VERIFIABLE: unconfirmed, never shown
      // as paid or as authoritative failure.
      return OnlinePaymentResult(OnlinePaymentOutcome.pending,
          dto: dto, message: e.message);
    }
  }

  OnlinePaymentResult _mapVerified(PaymentDto dto) {
    if (dto.reconciliationRequired) {
      return OnlinePaymentResult(OnlinePaymentOutcome.reconciliation,
          dto: dto);
    }
    if (dto.isPaid) return OnlinePaymentResult(OnlinePaymentOutcome.paid, dto: dto);
    if (dto.paymentStatus == 'failed') {
      return OnlinePaymentResult(OnlinePaymentOutcome.failed, dto: dto);
    }
    return OnlinePaymentResult(OnlinePaymentOutcome.pending, dto: dto);
  }

  /// Safe recovery read (side-effect-free, §7.2).
  Future<PaymentDto> refreshStatus(String paymentReference) =>
      repo.paymentStatus(paymentReference);
}
