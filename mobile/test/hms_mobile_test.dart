import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:hms_mobile/core/bikram_sambat.dart';
import 'package:hms_mobile/core/hms_api_client.dart';
import 'package:hms_mobile/core/localization.dart';
import 'package:hms_mobile/features/auth/auth_controller.dart';
import 'package:hms_mobile/main.dart';

class RecordedRequest {
  RecordedRequest(this.method, this.uri, this.headers, this.body);
  final String method;
  final Uri uri;
  final Map<String, String> headers;
  final String? body;
}

class FakeHttpTransport implements HttpTransport {
  final List<RecordedRequest> history = [];
  final Map<String, ApiResponse Function(RecordedRequest)> handlers = {};

  @override
  Future<ApiResponse> send({
    required String method,
    required Uri uri,
    required Map<String, String> headers,
    String? body,
  }) async {
    final req = RecordedRequest(method, uri, headers, body);
    history.add(req);
    final key = '$method ${uri.path}';
    final handler = handlers[key];
    if (handler != null) {
      return handler(req);
    }
    return const ApiResponse(statusCode: 200, body: '[]');
  }
}

void main() {
  test('Bikram Sambat calendar matches backend nepali_datetime anchors', () {
    expect(adIsoToBs('1918-04-13'), const BsDate(year: 1975, month: 1, day: 1));
    expect(adIsoToBs('2026-12-31'), const BsDate(year: 2083, month: 9, day: 16));
    expect(adIsoToBs('2026-07-17'), const BsDate(year: 2083, month: 4, day: 1));
    expect(bsToAd(2083, 9, 16), DateTime.utc(2026, 12, 31));
    expect(bsToAd(2083, 9, 31), isNull);
    expect(formatBsFromIso('2026-12-31', nepali: true), contains('२०८३-०९-१६'));
  });

  test('Localization translates Patient, Doctor / Nurse, and Hospital Admin strings in Nepali', () {
    expect(AppStrings.get(AppLocale.en, 'patientPortal'), 'Patient');
    expect(AppStrings.get(AppLocale.ne, 'patientPortal'), 'बिरामी');
    expect(AppStrings.get(AppLocale.ne, 'clinicalRounds'), 'डाक्टर / नर्स');
    expect(AppStrings.get(AppLocale.en, 'hospitalAdmin'), 'Hospital Admin');
    expect(AppStrings.get(AppLocale.ne, 'hospitalAdmin'), 'अस्पताल प्रशासन');
  });

  testWidgets('Unified sign-in authenticates Patient Portal OTP flow and loads Portal shell', (tester) async {
    final transport = FakeHttpTransport();
    transport.handlers['POST /api/v1/portal/login/'] = (_) => ApiResponse(
          statusCode: 202,
          body: jsonEncode({'challenge_id': 'ch-1', 'expires_in': 300, 'resend_after': 60}),
        );
    transport.handlers['POST /api/v1/portal/otp/verify/'] = (req) {
      final decoded = jsonDecode(req.body ?? '{}') as Map<String, dynamic>;
      expect(decoded['purpose'], 'login');
      return ApiResponse(
        statusCode: 200,
        body: jsonEncode({'access': 'pat-tok', 'refresh': 'pat-ref'}),
      );
    };
    transport.handlers['GET /api/v1/portal/me/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({'name': 'Sita Gurung', 'uhid': 'A01-0000001-1'}),
        );
    transport.handlers['GET /api/v1/portal/queue-tokens/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode([
            {
              'id': 1,
              'token': 'OPD-012',
              'department': 'General Medicine',
              'doctor': 'Dr. Kiran',
              'people_ahead': 2,
              'status': 'waiting',
              'status_text': 'Waiting',
            },
          ]),
        );
    transport.handlers['GET /api/v1/portal/billing/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({
            'deposit_balance': '0.00',
            'online_payments_enabled': true,
            'invoices': [
              {'id': 'inv-1', 'number': 'INV-101', 'total': '500.00', 'paid': '0.00', 'balance': '500.00'},
            ],
          }),
        );
    transport.handlers['POST /api/v1/portal/billing/invoices/inv-1/pay/'] = (req) {
      expect(req.headers['Idempotency-Key'], isNotEmpty);
      final body = jsonDecode(req.body ?? '{}') as Map<String, dynamic>;
      expect(body['gateway'], 'esewa');
      expect(body['amount'], '500.00');
      return ApiResponse(statusCode: 201, body: jsonEncode({'id': 'rcpt-1', 'number': 'RCPT-1'}));
    };

    final client = HmsApiClient(baseUrl: 'https://hms.example.org', transport: transport);
    final auth = AuthController(apiClient: client);
    addTearDown(auth.dispose);

    await tester.pumpWidget(HmsMobileApp(authController: auth));
    expect(find.byKey(const Key('password_field')), findsNothing);
    await tester.enterText(find.byKey(const Key('identifier_field')), '9800000001');
    await tester.tap(find.text('Send OTP'));
    await tester.pumpAndSettle();

    // OTP screen shown without crashing + allows changing number
    expect(find.text('Verify OTP'), findsOneWidget);
    expect(find.text('Change Number'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('otp_field')), '123456');
    await tester.tap(find.text('Verify OTP'));
    await tester.pumpAndSettle();

    expect(find.textContaining('Sita Gurung'), findsOneWidget);
    expect(find.textContaining('OPD-012'), findsOneWidget);
    await tester.tap(find.text('Billing'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Balance Due: NPR 500.00'), findsOneWidget);
    await tester.tap(find.text('Pay eSewa'));
    await tester.pumpAndSettle();
    expect(transport.history.any((r) => r.uri.path.endsWith('/pay/')), isFalse);
    await tester.tap(find.text('Pay NPR 500.00'));
    await tester.pumpAndSettle();
    expect(
      transport.history.any((r) => r.method == 'POST' && r.uri.path == '/api/v1/portal/billing/invoices/inv-1/pay/'),
      isTrue,
    );
  });

  testWidgets('Audience switch authenticates Doctor / Nurse clinical rounds shell', (tester) async {
    final transport = FakeHttpTransport();
    transport.handlers['POST /api/v1/auth/login/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({'access': 'staff-tok', 'refresh': 'staff-ref'}),
        );
    transport.handlers['GET /api/v1/auth/me/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({
            'username': 'dr_kiran',
            'staff': {'full_name': 'Dr. Kiran Sharma'},
            'facility': 'A01',
          }),
        );
    transport.handlers['GET /api/v1/queue/doctor/today/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({
            'doctor_name': 'Dr. Kiran Sharma',
            'date': '2026-12-31',
            'now_serving': {'id': 10, 'token': 'WK-003', 'patient_name': 'Gita Rai', 'uhid': 'A01-0000003-5', 'status': 'in_consultation'},
            'waiting': [
              {'id': 11, 'token': 'WK-004', 'patient_name': 'Ram Thapa', 'uhid': 'A01-0000004-7', 'status': 'waiting'},
            ],
          }),
        );
    transport.handlers['GET /api/v1/ipd/admissions/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode([
            {
              'id': 'adm-1',
              'status': 'admitted',
              'admitted_at': '2026-12-30T10:00:00Z',
              'patient': {'name': 'Hari Bahadur', 'uhid': 'A01-0000009-1'},
              'bed': {'ward': 'Male Ward', 'code': 'M-02'},
            },
          ]),
        );
    transport.handlers['GET /api/v1/nursing/worklist/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({
            'wards': [],
            'patients': [
              {
                'id': 'adm-1',
                'number': 'IPD-001',
                'doses_due': 1,
                'patient': {'name': 'Hari Bahadur', 'uhid': 'A01-0000009-1'},
                'bed': {'ward': 'Male Ward', 'code': 'M-02'},
              },
            ],
          }),
        );
    transport.handlers['GET /api/v1/nursing/admissions/adm-1/mar/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({
            'date': '2026-12-31',
            'orders': [
              {
                'order': {'id': 'ord-0', 'drug_name': 'Stopped medicine', 'dose': '5 mg', 'schedule': 'as_needed', 'status': 'stopped'},
                'record_count': 0,
                'needs_second_nurse': false,
              },
              {
                'order': {'id': 'ord-2', 'drug_name': 'Insulin', 'dose': '6 units', 'schedule': 'as_needed', 'status': 'active'},
                'record_count': 0,
                'needs_second_nurse': true,
              },
              {
                'order': {
                  'id': 'ord-1', 'drug_name': 'Paracetamol', 'strength': '500mg', 'dose': '1 tab',
                  'route': 'oral', 'schedule': 'times', 'status': 'active',
                },
                'record_count': 3,
                'needs_second_nurse': false,
                'overdue': [],
                'slots': [
                  {'scheduled_for': '2026-12-31T06:00:00+05:45', 'outcome': 'given', 'is_due': false},
                  {'scheduled_for': '2026-12-31T10:00:00+05:45', 'outcome': '', 'is_due': true},
                ],
              },
            ],
          }),
        );
    transport.handlers['POST /api/v1/nursing/orders/ord-1/doses/'] = (req) {
      final body = jsonDecode(req.body ?? '{}') as Map<String, dynamic>;
      expect(body['seen_records'], 3);
      expect(body['outcome'], 'given');
      expect(body['scheduled_for'], '2026-12-31T10:00:00+05:45');
      return ApiResponse(statusCode: 201, body: jsonEncode({'id': 'dose-1', 'outcome': 'given'}));
    };

    transport.handlers['POST /api/v1/nursing/admissions/adm-1/vitals/'] = (req) {
      // Only what was typed: nothing is filled in for the nurse.
      expect(jsonDecode(req.body ?? '{}'), {'pulse': 91});
      return const ApiResponse(statusCode: 201, body: '{}');
    };

    final client = HmsApiClient(baseUrl: 'https://hms.example.org', transport: transport);
    final auth = AuthController(apiClient: client);
    addTearDown(auth.dispose);

    await tester.pumpWidget(HmsMobileApp(authController: auth));
    await tester.tap(find.text('Doctor / Nurse'));
    await tester.pumpAndSettle();

    await tester.enterText(find.byKey(const Key('identifier_field')), 'dr_kiran');
    await tester.enterText(find.byKey(const Key('password_field')), 'Pass12345!');
    await tester.tap(find.text('Sign In'));
    await tester.pumpAndSettle();

    expect(find.textContaining('Dr. Kiran Sharma'), findsOneWidget);
    expect(find.textContaining('WK-003'), findsOneWidget);
    expect(find.textContaining('WK-004'), findsOneWidget);

    await tester.tap(find.text('Ward Rounds'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Hari Bahadur (Male Ward · M-02)'), findsOneWidget);

    bool sent(String path) => transport.history.any((r) => r.method == 'POST' && r.uri.path.endsWith(path));
    await tester.tap(find.text('Record Vitals'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Save vitals'));
    await tester.pumpAndSettle();
    expect(find.text('Enter at least one measurement.'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('vitals_pulse')), '900');
    await tester.tap(find.text('Save vitals'));
    await tester.pumpAndSettle();
    expect(sent('/vitals/'), isFalse);
    await tester.enterText(find.byKey(const Key('vitals_pulse')), '91');
    await tester.tap(find.text('Save vitals'));
    await tester.pumpAndSettle();
    expect(sent('/vitals/'), isTrue);

    await tester.tap(find.text('MAR'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Give Dose'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Stopped medicine'), findsNothing);
    await tester.tap(find.textContaining('Insulin')); // needs a second nurse, so it cannot be chosen here
    await tester.pumpAndSettle();
    await tester.tap(find.textContaining('Paracetamol 500mg'));
    await tester.pumpAndSettle();
    expect(sent('/doses/'), isFalse);
    await tester.tap(find.text('Dose given'));
    await tester.pumpAndSettle();
    expect(
      transport.history.any((r) => r.method == 'POST' && r.uri.path == '/api/v1/nursing/orders/ord-1/doses/'),
      isTrue,
    );
  });

  testWidgets('Hospital Admin mode displays census, approves batch correction, and toggles feature module',
      (tester) async {
    final transport = FakeHttpTransport();
    transport.handlers['POST /api/v1/auth/login/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({'access': 'admin-tok', 'refresh': 'admin-ref'}),
        );
    transport.handlers['GET /api/v1/auth/me/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({'username': 'admin_sita', 'facility': 'A01'}),
        );
    transport.handlers['GET /api/v1/reports/census/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({
            'opd_visits': 14,
            'er_visits': 3,
            'ipd_current_admitted': 6,
            'beds_occupied': 6,
            'beds_total_active': 20,
            'ot_operations': 2,
          }),
        );
    transport.handlers['GET /api/v1/reports/collections/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({
            'totals': {'payments': '12500.00', 'refunds': '200.00', 'deposit_balance_held': '4000.00'},
          }),
        );
    transport.handlers['GET /api/v1/reports/unbilled/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({'summary': {'total_pending': 3}}),
        );
    transport.handlers['GET /api/v1/reports/stock-alerts/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({'summary': {'expired_count': 1, 'below_reorder_count': 4}}),
        );
    transport.handlers['GET /api/v1/stores/batch-corrections/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode([
            {
              'id': 'bc-1',
              'status': 'pending',
              'sku': 'MED-001',
              'item_name': 'Paracetamol 500mg',
              'batch_no': 'B-42',
              'old_unit_cost': '2.00',
              'new_unit_cost': '2.50',
              'old_mrp': '3.00',
              'new_mrp': '3.50',
              'reason': 'Supplier invoice correction',
            },
          ]),
        );
    transport.handlers['POST /api/v1/stores/batch-corrections/bc-1/decide/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({'id': 'bc-1', 'status': 'approved'}),
        );
    transport.handlers['GET /api/v1/stores/purchase-orders/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode([]),
        );
    transport.handlers['GET /api/v1/billing/approvals/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({'discounts': [], 'refunds': []}),
        );
    transport.handlers['GET /api/v1/modules/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode([
            {'code': 'claims', 'name': 'Insurance Claims', 'phase': 2, 'domain': 'finance', 'is_enabled': false},
          ]),
        );
    transport.handlers['PATCH /api/v1/modules/claims/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({'code': 'claims', 'is_enabled': true}),
        );
    transport.handlers['GET /api/v1/outbox/events/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode([
            {'id': 'ev-1', 'event_type': 'fhir.encounter.created', 'status': 'dead_letter', 'last_error': 'timeout'},
          ]),
        );
    transport.handlers['POST /api/v1/outbox/events/ev-1/replay/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({'id': 'ev-1', 'status': 'pending'}),
        );

    final client = HmsApiClient(baseUrl: 'https://hms.example.org', transport: transport);
    final auth = AuthController(apiClient: client);
    addTearDown(auth.dispose);

    await tester.pumpWidget(HmsMobileApp(authController: auth));
    await tester.tap(find.text('Hospital Admin'));
    await tester.pumpAndSettle();

    await tester.enterText(find.byKey(const Key('identifier_field')), 'admin_sita');
    await tester.enterText(find.byKey(const Key('password_field')), 'AdminPass1!');
    await tester.tap(find.text('Sign In'));
    await tester.pumpAndSettle();

    expect(find.textContaining('admin_sita'), findsOneWidget);
    expect(find.textContaining('OPD: 14'), findsOneWidget);
    expect(find.textContaining('Collections: NPR 12500.00'), findsOneWidget);

    await tester.tap(find.text('Approvals'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Paracetamol 500mg'), findsOneWidget);

    await tester.tap(find.text('Approve'));
    await tester.pumpAndSettle();
    expect(transport.history.any((r) => r.uri.path.endsWith('/decide/')), isFalse);
    await tester.tap(find.widgetWithText(FilledButton, 'Approve').last);
    await tester.pumpAndSettle();
    expect(find.text('Batch correction approved.'), findsOneWidget);
    expect(
      transport.history.any((r) => r.method == 'POST' && r.uri.path == '/api/v1/stores/batch-corrections/bc-1/decide/'),
      isTrue,
    );

    await tester.tap(find.text('Modules'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Insurance Claims (claims)'), findsOneWidget);

    await tester.tap(find.byType(Switch));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Switch on'));
    await tester.pumpAndSettle();
    expect(
      transport.history.any((r) => r.method == 'PATCH' && r.uri.path == '/api/v1/modules/claims/'),
      isTrue,
    );

    await tester.tap(find.text('Replay'));
    await tester.pumpAndSettle();
    expect(
      transport.history.any((r) => r.method == 'POST' && r.uri.path == '/api/v1/outbox/events/ev-1/replay/'),
      isTrue,
    );
  });

  testWidgets('UI/UX layout fits 360x780 small phone viewport without overflow across sign-in and admin approvals',
      (tester) async {
    await tester.binding.setSurfaceSize(const Size(360, 780));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final transport = FakeHttpTransport();
    transport.handlers['POST /api/v1/auth/login/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({'access': 'admin-tok', 'refresh': 'admin-ref'}),
        );
    transport.handlers['GET /api/v1/auth/me/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({
            'username': 'admin_sita',
            'staff': {'full_name': 'Sita Adhikari (Medical Superintendent)'},
          }),
        );
    transport.handlers['GET /api/v1/stores/batch-corrections/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode([
            {
              'id': 'bc-9',
              'status': 'pending',
              'sku': 'MED-999',
              'item_name': 'Amoxicillin + Clavulanic Acid 625mg Tablet',
              'batch_no': 'AMX-2083',
              'old_unit_cost': '18.00',
              'new_unit_cost': '16.50',
              'old_mrp': '22.00',
              'new_mrp': '21.00',
              'reason': 'Supplier credit note adjustment on GRN receipt',
            },
          ]),
        );

    final client = HmsApiClient(baseUrl: 'https://hms.example.org', transport: transport);
    final auth = AuthController(apiClient: client);
    addTearDown(auth.dispose);

    await tester.pumpWidget(HmsMobileApp(authController: auth));
    expect(tester.takeException(), isNull);

    await tester.tap(find.text('नेपाली'));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);

    await tester.tap(find.text('EN'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Hospital Admin'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('identifier_field')), 'admin_sita');
    await tester.enterText(find.byKey(const Key('password_field')), 'AdminPass1!');
    await tester.tap(find.text('Sign In'));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);

    await tester.tap(find.text('Approvals'));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(find.text('Approve'), findsOneWidget);
    expect(find.text('Reject'), findsOneWidget);
  });

  testWidgets('A request that fails is shown as a failure, never as an empty list or a zero', (tester) async {
    final transport = FakeHttpTransport();
    ApiResponse down(_) => const ApiResponse(statusCode: 503, body: '{"detail": "Service is down."}');
    for (final path in ['queue/doctor/today', 'ipd/admissions', 'nursing/worklist', 'reports/census']) {
      transport.handlers['GET /api/v1/$path/'] = down;
    }
    for (final (mode, message) in [
      (AudienceMode.staff, 'The OPD queue could not be loaded'),
      (AudienceMode.admin, 'Patient numbers could not be loaded'),
    ]) {
      final auth = AuthController(
        apiClient: HmsApiClient(baseUrl: 'https://hms.example.org', transport: transport),
      )
        ..audience = mode
        ..signedIn = true;
      await tester.pumpWidget(HmsMobileApp(key: ValueKey(mode), authController: auth));
      await tester.pumpAndSettle();
      expect(find.text(message), findsOneWidget);
      expect(find.text('No patients waiting in OPD queue.'), findsNothing);
      expect(find.textContaining('OPD: 0'), findsNothing);
      await tester.pumpWidget(const SizedBox());
      auth.dispose();
    }
  });
}
