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

  test('Localization translates Patient Portal and Clinical Rounds strings in Nepali', () {
    expect(AppStrings.get(AppLocale.en, 'patientPortal'), 'Patient Portal');
    expect(AppStrings.get(AppLocale.ne, 'patientPortal'), 'बिरामी पोर्टल');
    expect(AppStrings.get(AppLocale.ne, 'clinicalRounds'), 'डाक्टर / नर्स राउन्ड');
  });

  testWidgets('Unified sign-in authenticates Patient Portal OTP flow and loads Portal shell', (tester) async {
    final transport = FakeHttpTransport();
    transport.handlers['POST /api/v1/portal/login/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({'challenge_id': 'ch-1'}),
        );
    transport.handlers['POST /api/v1/portal/otp/verify/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({'access': 'pat-tok', 'refresh': 'pat-ref'}),
        );
    transport.handlers['GET /api/v1/portal/me/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({'name': 'Sita Gurung', 'uhid': 'A01-0000001-1'}),
        );
    transport.handlers['GET /api/v1/portal/queue-tokens/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode([
            {'token_number': 'OPD-012', 'department_name': 'General Medicine', 'ahead_count': 2, 'status': 'waiting'},
          ]),
        );
    transport.handlers['GET /api/v1/portal/billing/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({'total_due': '500.00', 'deposit_balance': '0.00', 'invoices': []}),
        );

    final client = HmsApiClient(baseUrl: 'https://hms.example.org', transport: transport);
    final auth = AuthController(apiClient: client);
    addTearDown(auth.dispose);

    await tester.pumpWidget(HmsMobileApp(authController: auth));
    await tester.enterText(find.byType(TextField).at(2), '9800000001');
    await tester.enterText(find.byType(TextField).at(3), 'secret');
    await tester.tap(find.text('Sign In'));
    await tester.pumpAndSettle();

    // OTP screen shown
    expect(find.text('Verify OTP'), findsOneWidget);
    await tester.enterText(find.byType(TextField).last, '123456');
    await tester.tap(find.text('Verify OTP'));
    await tester.pumpAndSettle();

    expect(find.textContaining('Sita Gurung'), findsOneWidget);
    expect(find.textContaining('OPD-012'), findsOneWidget);
    expect(transport.history.any((r) => r.uri.path == '/api/v1/portal/appointments/'), isTrue);
  });

  testWidgets('Audience switch authenticates Doctor / Nurse clinical rounds shell', (tester) async {
    final transport = FakeHttpTransport();
    transport.handlers['POST /api/v1/auth/token/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({'access': 'staff-tok', 'refresh': 'staff-ref'}),
        );
    transport.handlers['GET /api/v1/auth/me/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode({'username': 'dr_kiran', 'facility': 'A01'}),
        );
    transport.handlers['GET /api/v1/queue/doctor/today/'] = (_) => ApiResponse(
          statusCode: 200,
          body: jsonEncode([
            {'token_number': 'WK-004', 'patient_name': 'Ram Thapa', 'patient_uhid': 'A01-0000004-7', 'status': 'waiting'},
          ]),
        );

    final client = HmsApiClient(baseUrl: 'https://hms.example.org', transport: transport);
    final auth = AuthController(apiClient: client);
    addTearDown(auth.dispose);

    await tester.pumpWidget(HmsMobileApp(authController: auth));
    await tester.tap(find.text('Doctor / Nurse Rounds'));
    await tester.pumpAndSettle();

    await tester.enterText(find.byType(TextField).at(2), 'dr_kiran');
    await tester.enterText(find.byType(TextField).at(3), 'Pass12345!');
    await tester.tap(find.text('Sign In'));
    await tester.pumpAndSettle();

    expect(find.textContaining('dr_kiran'), findsOneWidget);
    expect(find.textContaining('WK-004'), findsOneWidget);
    expect(transport.history.any((r) => r.uri.path == '/api/v1/ipd/admissions/'), isTrue);
    expect(transport.history.any((r) => r.uri.path == '/api/v1/nursing/worklist/'), isTrue);
  });
}
