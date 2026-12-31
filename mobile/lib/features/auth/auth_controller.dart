import 'dart:async';

import 'package:flutter/foundation.dart';

import '../../core/hms_api_client.dart';
import '../../core/localization.dart';
import '../../core/server_address.dart';
import '../../core/session_store.dart';
import '../../core/ui.dart';

enum AudienceMode { patient, staff, admin }

class AuthController extends ChangeNotifier {
  AuthController({HmsApiClient? apiClient, this.store})
      : client = apiClient ?? HmsApiClient(baseUrl: defaultServer) {
    appLocale = AppLocale.en;
    client.onTokensChanged = _save;
    client.onSessionEnded = _sessionEnded;
  }

  final HmsApiClient client;

  /// Keeps the sign-in while the app is closed. Without one, closing the app signs out.
  final SessionStore? store;

  AudienceMode audience = AudienceMode.patient;
  bool signedIn = false;
  bool busy = false;

  /// True while the saved sign-in is being checked at start-up.
  bool restoring = false;

  /// Set when there is a saved sign-in but the server could not be reached to check it.
  bool restoreFailed = false;
  String? error;
  String? pendingChallengeId;
  Map<String, dynamic>? profile;

  AppLocale get locale => appLocale;

  void setAudience(AudienceMode next) {
    if (audience == next) return;
    audience = next;
    pendingChallengeId = null;
    error = null;
    notifyListeners();
  }

  void toggleLocale() {
    appLocale = appLocale == AppLocale.en ? AppLocale.ne : AppLocale.en;
    if (signedIn) unawaited(_save());
    notifyListeners();
  }

  /// False, with [error] set, when the address may not be used.
  bool updateServer({required String baseUrl, required String facilityCode}) {
    final problem = serverAddressProblem(baseUrl);
    if (problem != null) {
      error = tr(problem);
      notifyListeners();
      return false;
    }
    client.baseUrl = baseUrl.trim();
    client.facilityCode = facilityCode.trim().toUpperCase();
    return true;
  }

  Future<void> _save() async {
    if (client.refreshToken == null) return;
    await store?.write({
      'server': client.baseUrl,
      'facility': client.facilityCode,
      'audience': audience.name,
      'locale': appLocale.name,
      'refresh': client.refreshToken,
    });
  }

  Future<Map<String, dynamic>> _fetchProfile() =>
      audience == AudienceMode.patient ? client.fetchPortalMe() : client.fetchStaffMe();

  /// Opens the app where the person left it, if the server still accepts the saved sign-in.
  Future<void> restore() async {
    restoring = true;
    restoreFailed = false;
    notifyListeners();
    try {
      final saved = await store?.read();
      final server = saved?['server']?.toString() ?? '';
      final refresh = saved?['refresh']?.toString() ?? '';
      if (saved != null && refresh.isNotEmpty && serverAddressProblem(server) == null) {
        client.baseUrl = server;
        client.facilityCode = saved['facility']?.toString() ?? client.facilityCode;
        client.refreshToken = refresh;
        audience = AudienceMode.values.asNameMap()[saved['audience']] ?? AudienceMode.patient;
        appLocale = AppLocale.values.asNameMap()[saved['locale']] ?? AppLocale.en;
        if (await client.renewSession()) {
          profile = await _fetchProfile();
          signedIn = true;
        } else {
          await _forget();
        }
      }
    } on ApiException catch (e) {
      if (e.statusCode == 401 || e.statusCode == 403) {
        await _forget();
      } else {
        restoreFailed = true;
      }
    } catch (_) {
      restoreFailed = true;
    } finally {
      restoring = false;
      notifyListeners();
    }
  }

  Future<void> _attempt(Future<void> Function() signIn) async {
    if (busy) return;
    busy = true;
    error = null;
    notifyListeners();
    try {
      await signIn();
    } catch (e) {
      // A half-finished sign-in must not leave a working token behind.
      if (!signedIn) await _forget();
      error = errorText(e);
    } finally {
      busy = false;
      notifyListeners();
    }
  }

  Future<void> _finishSignIn() async {
    profile = await _fetchProfile();
    pendingChallengeId = null;
    signedIn = true;
    await _save();
  }

  Future<void> submitPatientLogin({required String phone}) => _attempt(() async {
        final res = await client.portalLogin(phone: phone.trim());
        pendingChallengeId = res['challenge_id']?.toString();
        if (pendingChallengeId == null) throw ApiException(502, tr('The server did not send a code. Try again.'));
      });

  void cancelOtpChallenge() {
    pendingChallengeId = null;
    error = null;
    notifyListeners();
  }

  Future<void> verifyPatientOtp(String code) async {
    final challenge = pendingChallengeId;
    if (challenge == null) return;
    await _attempt(() async {
      await client.portalVerifyOtp(challengeId: challenge, code: code.trim());
      await _finishSignIn();
    });
  }

  Future<void> submitStaffLogin({required String username, required String password}) => _attempt(() async {
        await client.staffSignIn(username: username.trim(), password: password);
        await _finishSignIn();
      });

  Future<void> _forget() async {
    client.accessToken = null;
    client.refreshToken = null;
    signedIn = false;
    restoreFailed = false;
    profile = null;
    await store?.clear();
  }

  void _sessionEnded() {
    if (!signedIn) return;
    signedIn = false;
    unawaited(_forget());
    error = tr('Your sign-in has ended. Sign in again.');
    notifyListeners();
  }

  Future<void> signOut() async {
    final refresh = client.refreshToken;
    pendingChallengeId = null;
    error = null;
    await _forget();
    notifyListeners();
    if (refresh != null) await client.endSession(refresh);
  }
}
