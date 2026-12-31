import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:hms_mobile/core/hms_api_client.dart';
import 'package:hms_mobile/features/auth/auth_controller.dart';
import 'package:hms_mobile/main.dart';

void main() {
  final baseUrl = Platform.environment['HMS_LIVE_E2E_URL'];
  final adminUser = Platform.environment['HMS_E2E_ADMIN_USER'] ?? 'itadmin';
  final adminPass = Platform.environment['HMS_E2E_ADMIN_PASS'] ?? '';
  final doctorUser = Platform.environment['HMS_E2E_DOCTOR_USER'] ?? 'doctor';
  final doctorPass = Platform.environment['HMS_E2E_DOCTOR_PASS'] ?? '';
  final patientPhone = Platform.environment['HMS_E2E_PATIENT_PHONE'] ?? '';
  final patientOtp = Platform.environment['HMS_E2E_PATIENT_OTP'] ?? '';

  if (baseUrl == null || baseUrl.isEmpty) {
    test('Live E2E skipped when HMS_LIVE_E2E_URL is not set', () {
      expect(true, isTrue);
    });
    return;
  }

  HttpOverrides? previousOverrides;
  setUpAll(() {
    previousOverrides = HttpOverrides.current;
    HttpOverrides.global = null;
  });
  tearDownAll(() {
    HttpOverrides.global = previousOverrides;
  });

  testWidgets('Live E2E: Hospital Admin authenticates and inspects live census, approvals, and modules',
      (tester) async {
    final client = HmsApiClient(baseUrl: baseUrl, facilityCode: 'A01');
    final auth = AuthController(apiClient: client);
    addTearDown(auth.dispose);

    await tester.pumpWidget(HmsMobileApp(authController: auth));
    await tester.tap(find.text('Hospital Admin'));
    await tester.pump();

    await tester.enterText(find.byKey(const Key('identifier_field')), adminUser);
    await tester.enterText(find.byKey(const Key('password_field')), adminPass);

    await tester.runAsync(() async {
      await auth.submitStaffLogin(username: adminUser, password: adminPass);
      // Give the newly mounted HospitalAdminShell Future.wait time to finish live HTTP calls.
      await tester.pump();
      await Future<void>.delayed(const Duration(milliseconds: 800));
    });
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    expect(auth.signedIn, isTrue, reason: 'Admin sign-in error: ${auth.error}');
    expect(find.textContaining('OPD:'), findsOneWidget);
    expect(find.textContaining('Collections: NPR'), findsOneWidget);

    await tester.tap(find.text('Modules'));
    await tester.pump();
    expect(find.textContaining('Feature Modules'), findsOneWidget);
    expect(find.byType(SwitchListTile), findsWidgets);
  });

  testWidgets('Live E2E: Doctor / Nurse authenticates and loads live OPD queue, IPD rounds, and nursing worklist',
      (tester) async {
    final client = HmsApiClient(baseUrl: baseUrl, facilityCode: 'A01');
    final auth = AuthController(apiClient: client);
    addTearDown(auth.dispose);

    await tester.pumpWidget(HmsMobileApp(authController: auth));
    await tester.tap(find.text('Doctor / Nurse'));
    await tester.pump();

    await tester.runAsync(() async {
      await auth.submitStaffLogin(username: doctorUser, password: doctorPass);
      await tester.pump();
      await Future<void>.delayed(const Duration(milliseconds: 800));
    });
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    expect(auth.signedIn, isTrue, reason: 'Doctor sign-in error: ${auth.error}');
    expect(find.text('Call Next Patient'), findsOneWidget);

    await tester.tap(find.text('Ward Rounds'));
    await tester.pump();
    expect(find.textContaining('Admitted:'), findsWidgets);

    await tester.tap(find.text('MAR'));
    await tester.pump();
    expect(find.text('Give Dose'), findsWidgets);
  });

  testWidgets(
    'Live E2E: Patient Portal completes OTP login and loads live portal tabs',
    skip: patientPhone.isEmpty || patientOtp.isEmpty,
    (tester) async {
      final client = HmsApiClient(baseUrl: baseUrl, facilityCode: 'A01');
      final auth = AuthController(apiClient: client);
      addTearDown(auth.dispose);

      await tester.pumpWidget(HmsMobileApp(authController: auth));
      await tester.runAsync(() async {
        await auth.submitPatientLogin(phone: patientPhone);
        expect(auth.pendingChallengeId, isNotNull, reason: 'OTP request error: ${auth.error}');
        await auth.verifyPatientOtp(patientOtp);
        await tester.pump();
        await Future<void>.delayed(const Duration(milliseconds: 800));
      });
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));

      expect(auth.signedIn, isTrue, reason: 'Patient OTP verify error: ${auth.error}');
      expect(find.textContaining('Live e-Token Queue'), findsOneWidget);

      await tester.tap(find.text('Billing'));
      await tester.pump();
      expect(find.textContaining('Balance Due: NPR'), findsOneWidget);
    },
  );
}
