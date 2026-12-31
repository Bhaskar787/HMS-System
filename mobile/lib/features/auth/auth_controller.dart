import 'package:flutter/foundation.dart';

import '../../core/hms_api_client.dart';
import '../../core/localization.dart';

enum AudienceMode { patient, staff, admin }

class AuthController extends ChangeNotifier {
  AuthController({HmsApiClient? apiClient})
      : client = apiClient ?? HmsApiClient(baseUrl: 'http://10.0.2.2:8000');

  final HmsApiClient client;

  AudienceMode audience = AudienceMode.patient;
  AppLocale locale = AppLocale.en;
  bool signedIn = false;
  bool busy = false;
  String? error;
  String? pendingChallengeId;
  Map<String, dynamic>? profile;

  void setAudience(AudienceMode next) {
    if (audience == next) return;
    audience = next;
    pendingChallengeId = null;
    error = null;
    notifyListeners();
  }

  void toggleLocale() {
    locale = locale == AppLocale.en ? AppLocale.ne : AppLocale.en;
    notifyListeners();
  }

  void updateServer({required String baseUrl, required String facilityCode}) {
    client.baseUrl = baseUrl.trim();
    client.facilityCode = facilityCode.trim().toUpperCase();
  }

  Future<void> submitPatientLogin({required String phone, String password = ''}) async {
    busy = true;
    error = null;
    notifyListeners();
    try {
      final res = await client.portalLogin(phone: phone.trim(), password: password);
      if (res['access'] != null) {
        client.accessToken = res['access']?.toString();
        client.refreshToken = res['refresh']?.toString();
        profile = await client.fetchPortalMe();
        signedIn = true;
      } else {
        pendingChallengeId = res['challenge_id']?.toString() ?? 'otp-challenge';
      }
    } catch (e) {
      error = e.toString();
    } finally {
      busy = false;
      notifyListeners();
    }
  }

  void cancelOtpChallenge() {
    pendingChallengeId = null;
    error = null;
    notifyListeners();
  }

  Future<void> verifyPatientOtp(String code) async {
    if (pendingChallengeId == null) return;
    busy = true;
    error = null;
    notifyListeners();
    try {
      await client.portalVerifyOtp(challengeId: pendingChallengeId!, code: code.trim());
      profile = await client.fetchPortalMe();
      pendingChallengeId = null;
      signedIn = true;
    } catch (e) {
      error = e.toString();
    } finally {
      busy = false;
      notifyListeners();
    }
  }

  Future<void> submitStaffLogin({required String username, required String password}) async {
    busy = true;
    error = null;
    notifyListeners();
    try {
      await client.staffSignIn(username: username.trim(), password: password);
      profile = await client.fetchStaffMe();
      signedIn = true;
    } catch (e) {
      error = e.toString();
    } finally {
      busy = false;
      notifyListeners();
    }
  }

  void signOut() {
    client.accessToken = null;
    client.refreshToken = null;
    signedIn = false;
    pendingChallengeId = null;
    profile = null;
    error = null;
    notifyListeners();
  }
}
