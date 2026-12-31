import 'dart:async';

import 'package:appointment_booking/core/api_client.dart';
import 'package:appointment_booking/core/session_store.dart';
import 'package:appointment_booking/data/repositories.dart';
import 'package:appointment_booking/models/models.dart';
import 'package:appointment_booking/screens/account_screens.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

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

class _StubRepo extends CustomerRepository {
  Future<List<Booking>> Function({String? status, String? statusGroup})?
      onMyBookings;
  Future<Booking> Function(int id)? onBooking;
  Future<List<AppNotification>> Function({bool unreadOnly})? onNotifications;
  Future<AppNotification> Function(int id)? onMarkRead;
  Future<int> Function()? onMarkAllRead;

  _StubRepo(super.api);

  @override
  Future<List<Booking>> myBookings({
    String? status,
    String? statusGroup,
    int limit = 20,
    int offset = 0,
  }) =>
      onMyBookings!(status: status, statusGroup: statusGroup);

  @override
  Future<Booking> booking(int id) => onBooking!(id);

  @override
  Future<List<AppNotification>> notifications({
    bool unreadOnly = false,
    int limit = 20,
    int offset = 0,
  }) =>
      onNotifications!(unreadOnly: unreadOnly);

  @override
  Future<AppNotification> markRead(int id) => onMarkRead!(id);

  @override
  Future<int> markAllRead() => onMarkAllRead!();
}

Booking _booking({
  int id = 2361,
  String number = 'APT02354',
  String status = 'confirmed',
  String paymentStatus = 'unpaid',
  bool cancellationEligible = true,
}) =>
    Booking(
      bookingId: id,
      bookingNumber: number,
      businessId: 58,
      businessName: 'Test Biz',
      serviceId: 65,
      serviceName: 'Test Svc',
      staffId: 49,
      staffName: 'Test Staff',
      status: status,
      paymentStatus: paymentStatus,
      totalAmount: '0.00',
      currency: 'USD',
      date: '2026-12-25',
      startTime: '10:00',
      endTime: '10:30',
      timezone: 'Asia/Kolkata',
      cancellationEligible: cancellationEligible,
      rescheduleEligible: true,
    );

AppNotification _notif({
  required int id,
  required String title,
  required String body,
  bool isRead = false,
  int? bookingId = 2361,
}) =>
    AppNotification(
      id: id,
      type: 'booking_created',
      title: title,
      body: body,
      isRead: isRead,
      bookingId: bookingId,
      bookingNumber: bookingId != null ? 'APT02354' : null,
    );

void main() {
  late SessionStore session;
  late _StubRepo repo;

  setUp(() async {
    session = SessionStore(_MemStore());
    await session.saveTokens('tok', 'ref');
    repo = _StubRepo(ApiClient(session, baseUrl: 'https://test/api/v1'));
  });

  group('Defect B — MyBookingsScreen', () {
    testWidgets('Retry clears Network error and renders bookings', (tester) async {
      var calls = 0;
      repo.onMyBookings = ({status, statusGroup}) async {
        calls++;
        if (calls == 1) {
          throw const ApiException(
            statusCode: 0,
            code: 'NETWORK_ERROR',
            message: 'Network error. Please check your connection and retry.',
          );
        }
        return [_booking()];
      };

      await tester.pumpWidget(MaterialApp(
        home: Scaffold(body: MyBookingsScreen(repo: repo, session: session)),
      ));
      await tester.pumpAndSettle();

      expect(find.textContaining('Network error'), findsOneWidget);
      await tester.tap(find.text('Retry'));
      await tester.pumpAndSettle();

      expect(calls, 2);
      expect(find.textContaining('Network error'), findsNothing);
      expect(find.text('Test Svc'), findsOneWidget);
      expect(find.text('confirmed · unpaid'), findsOneWidget);
    });

    testWidgets('Empty state exposes Refresh and reloads data', (tester) async {
      var calls = 0;
      repo.onMyBookings = ({status, statusGroup}) async {
        calls++;
        return calls == 1 ? const [] : [_booking()];
      };

      await tester.pumpWidget(MaterialApp(
        home: Scaffold(body: MyBookingsScreen(repo: repo, session: session)),
      ));
      await tester.pumpAndSettle();

      expect(find.text('No bookings yet.'), findsOneWidget);
      expect(find.text('Refresh'), findsOneWidget);

      await tester.tap(find.text('Refresh'));
      await tester.pumpAndSettle();

      expect(calls, 2);
      expect(find.text('Test Svc'), findsOneWidget);
    });

    testWidgets('Tab switching ignores stale earlier response', (tester) async {
      final upcomingCompleter = Completer<List<Booking>>();
      repo.onMyBookings = ({status, statusGroup}) {
        if (statusGroup == 'upcoming') return upcomingCompleter.future;
        return Future.value([
          _booking(id: 99, number: 'APT00099', status: 'completed'),
        ]);
      };

      await tester.pumpWidget(MaterialApp(
        home: Scaffold(body: MyBookingsScreen(repo: repo, session: session)),
      ));
      await tester.pump();

      await tester.tap(find.text('Completed'));
      await tester.pumpAndSettle();
      expect(find.text('completed · unpaid'), findsOneWidget);

      // Complete the older Upcoming request after switching tabs.
      upcomingCompleter.complete([_booking(id: 1, status: 'confirmed')]);
      await tester.pumpAndSettle();

      expect(find.text('completed · unpaid'), findsOneWidget);
      expect(find.text('confirmed · unpaid'), findsNothing);
    });

    testWidgets('External refresh() reloads bookings without duplicating in-flight request',
        (tester) async {
      final first = Completer<List<Booking>>();
      var calls = 0;
      repo.onMyBookings = ({status, statusGroup}) {
        calls++;
        return calls == 1 ? first.future : Future.value([_booking()]);
      };
      final key = GlobalKey<MyBookingsScreenState>();

      await tester.pumpWidget(MaterialApp(
        home: Scaffold(
          body: MyBookingsScreen(key: key, repo: repo, session: session),
        ),
      ));
      await tester.pump();
      expect(calls, 1);

      // Non-forced refresh while same tab is already loading should not duplicate.
      await key.currentState!.refresh();
      expect(calls, 1);

      first.complete(const []);
      await tester.pumpAndSettle();
      expect(find.text('No bookings yet.'), findsOneWidget);

      // Subsequent tab entry refresh reloads fresh data.
      await key.currentState!.refresh();
      await tester.pumpAndSettle();
      expect(calls, 2);
      expect(find.text('Test Svc'), findsOneWidget);
    });
  });

  group('Defect C — NotificationsScreen', () {
    testWidgets('Tap marks single notification read, updates badge, navigates to booking detail',
        (tester) async {
      final markReadCalls = <int>[];
      int? lastUnreadBadge;
      final store = [
        _notif(id: 1435, title: 'Appointment Reminder', body: 'In 24h', bookingId: 2361),
        _notif(id: 1434, title: 'Booking Created', body: 'Created', bookingId: 2361),
      ];

      repo.onNotifications = ({unreadOnly = false}) async =>
          unreadOnly ? store.where((n) => !n.isRead).toList() : List.of(store);
      repo.onMarkRead = (id) async {
        markReadCalls.add(id);
        final idx = store.indexWhere((n) => n.id == id);
        store[idx] = _notif(
          id: store[idx].id,
          title: store[idx].title,
          body: store[idx].body,
          isRead: true,
          bookingId: store[idx].bookingId,
        );
        return store[idx];
      };
      repo.onBooking = (id) async => _booking(id: id);

      await tester.pumpWidget(MaterialApp(
        home: NotificationsScreen(
          repo: repo,
          session: session,
          onUnreadChanged: (c) => lastUnreadBadge = c,
        ),
      ));
      await tester.pumpAndSettle();

      expect(lastUnreadBadge, 2);
      expect(find.byIcon(Icons.fiber_manual_record), findsNWidgets(2));

      await tester.tap(find.text('Booking Created'));
      await tester.pumpAndSettle();

      expect(markReadCalls, [1434]);
      expect(lastUnreadBadge, 1);
      expect(find.text('Appointment details'), findsOneWidget);
      expect(find.text('APT02354'), findsOneWidget);

      // Return to inbox: 1434 is read, 1435 remains unread.
      await tester.tap(find.byType(BackButton));
      await tester.pumpAndSettle();
      expect(find.byIcon(Icons.fiber_manual_record), findsOneWidget);

      // Unread only filter shows only 1435.
      await tester.tap(find.byType(Switch));
      await tester.pumpAndSettle();
      expect(find.text('Appointment Reminder'), findsOneWidget);
      expect(find.text('Booking Created'), findsNothing);
    });

    testWidgets('Duplicate rapid taps only call markRead once', (tester) async {
      final completer = Completer<AppNotification>();
      var markCalls = 0;
      repo.onNotifications = ({unreadOnly = false}) async => [
            _notif(id: 1434, title: 'Booking Created', body: 'Created', bookingId: null),
          ];
      repo.onMarkRead = (id) {
        markCalls++;
        return completer.future;
      };

      await tester.pumpWidget(MaterialApp(
        home: NotificationsScreen(repo: repo, session: session),
      ));
      await tester.pumpAndSettle();

      await tester.tap(find.text('Booking Created'));
      await tester.pump();
      await tester.tap(find.text('Booking Created'), warnIfMissed: false);
      await tester.pump();

      expect(markCalls, 1);
      completer.complete(
        _notif(id: 1434, title: 'Booking Created', body: 'Created', isRead: true, bookingId: null),
      );
      await tester.pumpAndSettle();
      expect(find.byIcon(Icons.fiber_manual_record), findsNothing);
    });

    testWidgets('markRead API failure keeps item unread and shows error SnackBar',
        (tester) async {
      repo.onNotifications = ({unreadOnly = false}) async => [
            _notif(id: 1434, title: 'Booking Created', body: 'Created', bookingId: 2361),
          ];
      repo.onMarkRead = (id) async => throw const ApiException(
            statusCode: 500,
            code: 'INTERNAL_ERROR',
            message: 'Failed to mark read.',
          );

      await tester.pumpWidget(MaterialApp(
        home: NotificationsScreen(repo: repo, session: session),
      ));
      await tester.pumpAndSettle();

      await tester.tap(find.text('Booking Created'));
      await tester.pumpAndSettle();

      expect(find.text('Failed to mark read.'), findsOneWidget);
      expect(find.byIcon(Icons.fiber_manual_record), findsOneWidget);
      expect(find.text('Appointment details'), findsNothing);
    });

    testWidgets('Inaccessible booking reference handled gracefully with Retry',
        (tester) async {
      repo.onNotifications = ({unreadOnly = false}) async => [
            _notif(id: 1434, title: 'Booking Created', body: 'Created', bookingId: 9999),
          ];
      repo.onMarkRead = (id) async =>
          _notif(id: 1434, title: 'Booking Created', body: 'Created', isRead: true, bookingId: 9999);
      repo.onBooking = (id) async => throw const ApiException(
            statusCode: 404,
            code: 'BOOKING_NOT_FOUND',
            message: 'Booking not found.',
          );

      await tester.pumpWidget(MaterialApp(
        home: NotificationsScreen(repo: repo, session: session),
      ));
      await tester.pumpAndSettle();

      await tester.tap(find.text('Booking Created'));
      await tester.pumpAndSettle();

      expect(find.text('Appointment details'), findsOneWidget);
      expect(find.text('Booking not found.'), findsOneWidget);
      expect(find.text('Retry'), findsOneWidget);
    });
  });

  group('Defect G — Android Layout Safety', () {
    testWidgets('SegmentedButton hides selected icon and keeps labels single-line',
        (tester) async {
      tester.view.physicalSize = const Size(1080, 2412);
      tester.view.devicePixelRatio = 3.0;
      addTearDown(tester.view.reset);

      repo.onMyBookings = ({status, statusGroup}) async => [_booking()];

      await tester.pumpWidget(MaterialApp(
        home: Scaffold(body: MyBookingsScreen(repo: repo, session: session)),
      ));
      await tester.pumpAndSettle();

      final seg = tester.widget<SegmentedButton<String>>(
        find.byType(SegmentedButton<String>),
      );
      expect(seg.showSelectedIcon, isFalse);
      for (final label in ['Upcoming', 'Completed', 'Cancelled']) {
        final text = tester.widget<Text>(find.text(label));
        expect(text.maxLines, 1);
        expect(text.softWrap, isFalse);
      }
    });

    testWidgets('BookingDetailScreen places Cancel appointment inside bottom SafeArea',
        (tester) async {
      repo.onBooking = (id) async => _booking(id: id);

      await tester.pumpWidget(MaterialApp(
        home: MediaQuery(
          data: const MediaQueryData(
            size: Size(360, 804),
            padding: EdgeInsets.only(bottom: 44),
          ),
          child: BookingDetailScreen(
            repo: repo,
            session: session,
            bookingId: 2361,
          ),
        ),
      ));
      await tester.pumpAndSettle();

      await tester.scrollUntilVisible(
        find.text('Cancel appointment'),
        200,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.pumpAndSettle();

      expect(find.byType(SafeArea), findsWidgets);
      final cancelRect = tester.getRect(find.text('Cancel appointment'));
      // Above the 44px simulated Android 3-button nav bar (804 - 44 = 760).
      expect(cancelRect.bottom, lessThanOrEqualTo(760));
    });
  });
}
