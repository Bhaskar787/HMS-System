import 'dart:convert';
import 'dart:io';

class ApiResponse {
  const ApiResponse({required this.statusCode, required this.body});
  final int statusCode;
  final String body;
}

abstract class HttpTransport {
  Future<ApiResponse> send({
    required String method,
    required Uri uri,
    required Map<String, String> headers,
    String? body,
  });
}

class IoHttpTransport implements HttpTransport {
  @override
  Future<ApiResponse> send({
    required String method,
    required Uri uri,
    required Map<String, String> headers,
    String? body,
  }) async {
    final client = HttpClient()..connectionTimeout = const Duration(seconds: 15);
    try {
      final request = await client.openUrl(method, uri);
      headers.forEach(request.headers.set);
      if (body != null) {
        // With its length: without one the body goes out in chunks, which some servers read as empty.
        final bytes = utf8.encode(body);
        request.headers.contentType = ContentType.json;
        request.contentLength = bytes.length;
        request.add(bytes);
      }
      final response = await request.close();
      final text = await response.transform(utf8.decoder).join();
      return ApiResponse(statusCode: response.statusCode, body: text);
    } finally {
      client.close();
    }
  }
}

class ApiException implements Exception {
  ApiException(this.statusCode, this.detail);
  final int statusCode;
  final String detail;

  @override
  String toString() => 'ApiException($statusCode): $detail';
}

/// REST client speaking strictly to the existing `/api/v1/` and `/api/v1/portal/` backend contracts.
class HmsApiClient {
  HmsApiClient({
    required this.baseUrl,
    this.facilityCode = 'A01',
    this.departmentCode,
    HttpTransport? transport,
  }) : _transport = transport ?? IoHttpTransport();

  String baseUrl;
  String facilityCode;
  String? departmentCode;
  String? accessToken;
  String? refreshToken;
  final HttpTransport _transport;

  /// Called when new tokens arrive, so that they can be saved.
  Future<void> Function()? onTokensChanged;

  /// Called when the server no longer accepts this sign-in.
  void Function()? onSessionEnded;

  Future<bool>? _renewing;

  /// Swaps the refresh token for new tokens. The server accepts each refresh token once, so
  /// requests that fail together share one renewal. False when the sign-in is over.
  Future<bool> renewSession() => _renewing ??= _renew().whenComplete(() => _renewing = null);

  Future<bool> _renew() async {
    final refresh = refreshToken;
    if (refresh == null || refresh.isEmpty) return false;
    try {
      final res = await requestJson('POST', '/api/v1/auth/refresh/', body: {'refresh': refresh}, authenticated: false);
      if (refreshToken != refresh) return false; // signed out, or in as someone else, meanwhile
      final map = res as Map;
      accessToken = map['access'].toString();
      refreshToken = map['refresh']?.toString() ?? refresh;
      await onTokensChanged?.call();
      return true;
    } on ApiException catch (e) {
      if (e.statusCode != 401 && e.statusCode != 403) rethrow;
      if (refreshToken == refresh) onSessionEnded?.call();
      return false;
    }
  }

  /// Tells the server to end the sign-in. Best effort: the phone has already forgotten it.
  Future<void> endSession(String refresh) async {
    try {
      await requestJson('POST', '/api/v1/auth/logout/', body: {'refresh': refresh}, authenticated: false);
    } catch (_) {}
  }

  Uri _uri(String path) {
    final normalizedBase = baseUrl.endsWith('/') ? baseUrl.substring(0, baseUrl.length - 1) : baseUrl;
    final normalizedPath = path.startsWith('/') ? path : '/$path';
    return Uri.parse('$normalizedBase$normalizedPath');
  }

  Future<dynamic> requestJson(
    String method,
    String path, {
    Object? body,
    bool authenticated = true,
    Map<String, String>? extraHeaders,
    bool renew = true,
  }) async {
    final headers = <String, String>{
      'Accept': 'application/json',
      'X-Facility-Code': facilityCode,
      ...?extraHeaders,
    };
    if (departmentCode != null && departmentCode!.isNotEmpty) {
      headers['X-Department-Code'] = departmentCode!;
    }
    final sentToken = accessToken;
    if (authenticated && sentToken != null && sentToken.isNotEmpty) {
      headers['Authorization'] = 'Bearer $sentToken';
    }
    final response = await _transport.send(
      method: method,
      uri: _uri(path),
      headers: headers,
      body: body != null ? jsonEncode(body) : null,
    );
    // A 401 means nothing was done, so it is safe to send the same request once more.
    if (response.statusCode == 401 && authenticated && renew && refreshToken != null) {
      if (accessToken != sentToken || await renewSession()) {
        return requestJson(method, path, body: body, extraHeaders: extraHeaders, renew: false);
      }
    }
    final decoded = response.body.trim().isEmpty ? null : jsonDecode(response.body);
    if (response.statusCode >= 400) {
      throw ApiException(response.statusCode, _reason(decoded) ?? 'Request failed (${response.statusCode})');
    }
    return decoded;
  }

  /// The server's own words: `detail`, or the first message about a field.
  static String? _reason(dynamic body) => switch (body) {
        String text when text.isNotEmpty => text,
        List items when items.isNotEmpty => _reason(items.first),
        {'detail': final detail?} => _reason(detail),
        Map fields when fields.isNotEmpty => _reason(fields.values.first),
        _ => null,
      };

  // ---- Patient Portal (/api/v1/portal/) ----

  Future<Map<String, dynamic>> portalLogin({required String phone}) async {
    final res = await requestJson(
      'POST',
      '/api/v1/portal/login/',
      body: {'phone': phone},
      authenticated: false,
    );
    return Map<String, dynamic>.from(res as Map);
  }

  Future<Map<String, dynamic>> portalVerifyOtp({
    required String challengeId,
    required String code,
    String purpose = 'login',
  }) async {
    final res = await requestJson(
      'POST',
      '/api/v1/portal/otp/verify/',
      body: {'challenge_id': challengeId, 'purpose': purpose, 'code': code},
      authenticated: false,
    );
    final map = Map<String, dynamic>.from(res as Map);
    accessToken = map['access']?.toString();
    refreshToken = map['refresh']?.toString();
    return map;
  }

  Future<Map<String, dynamic>> fetchPortalMe() async =>
      Map<String, dynamic>.from(await requestJson('GET', '/api/v1/portal/me/') as Map);

  Future<List<Map<String, dynamic>>> fetchPortalAppointments() async {
    final res = await requestJson('GET', '/api/v1/portal/appointments/');
    final list = res is Map && res['results'] is List ? res['results'] as List : res as List;
    return list.map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  Future<List<Map<String, dynamic>>> fetchPortalQueueTokens() async {
    final res = await requestJson('GET', '/api/v1/portal/queue-tokens/');
    final list = res is List ? res : (res as Map)['tokens'] as List? ?? [];
    return list.map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  Future<Map<String, dynamic>> fetchPortalBilling() async =>
      Map<String, dynamic>.from(await requestJson('GET', '/api/v1/portal/billing/') as Map);

  Future<Map<String, dynamic>> initiatePortalInvoicePay(
    String invoiceId,
    String gateway, {
    required String amount,
    required String idempotencyKey,
  }) async {
    return Map<String, dynamic>.from(
      await requestJson(
        'POST',
        '/api/v1/portal/billing/invoices/$invoiceId/pay/',
        body: {'gateway': gateway, 'amount': amount},
        extraHeaders: {'Idempotency-Key': idempotencyKey},
      ) as Map,
    );
  }

  Future<List<Map<String, dynamic>>> fetchPortalLabReports() async {
    final res = await requestJson('GET', '/api/v1/portal/lab-reports/');
    final list = res is List ? res : (res as Map)['results'] as List? ?? [];
    return list.map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  Future<List<Map<String, dynamic>>> fetchPortalShareLinks() async {
    final res = await requestJson('GET', '/api/v1/portal/share-links/');
    final list = res is List ? res : (res as Map)['results'] as List? ?? [];
    return list.map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  Future<Map<String, dynamic>> createPortalShareLink({String scope = 'summary', int ttlHours = 24}) async =>
      Map<String, dynamic>.from(
        await requestJson(
          'POST',
          '/api/v1/portal/share-links/',
          body: {'scope': scope, 'expires_in_hours': ttlHours},
        ) as Map,
      );

  Future<void> revokePortalShareLink(String linkId) async {
    await requestJson('POST', '/api/v1/portal/share-links/$linkId/revoke/', body: {});
  }

  // ---- Clinical Rounds & Hospital Admin (/api/v1/) ----

  Future<Map<String, dynamic>> staffSignIn({required String username, required String password}) async {
    final res = await requestJson(
      'POST',
      '/api/v1/auth/login/',
      body: {'username': username, 'password': password},
      authenticated: false,
    );
    final map = Map<String, dynamic>.from(res as Map);
    accessToken = map['access']?.toString();
    refreshToken = map['refresh']?.toString();
    return map;
  }

  Future<Map<String, dynamic>> fetchStaffMe() async =>
      Map<String, dynamic>.from(await requestJson('GET', '/api/v1/auth/me/') as Map);

  Future<List<Map<String, dynamic>>> fetchDoctorQueue() async {
    final res = await requestJson('GET', '/api/v1/queue/doctor/today/');
    if (res is List) {
      return res.map((e) => Map<String, dynamic>.from(e as Map)).toList();
    }
    final map = Map<String, dynamic>.from(res as Map);
    if (map['now_serving'] != null || map['waiting'] is List) {
      final rows = <Map<String, dynamic>>[];
      if (map['now_serving'] is Map) {
        rows.add({
          ...Map<String, dynamic>.from(map['now_serving'] as Map),
          '_now_serving': true,
        });
      }
      for (final item in (map['waiting'] as List? ?? const [])) {
        rows.add(Map<String, dynamic>.from(item as Map));
      }
      return rows;
    }
    final list = map['tickets'] as List? ?? map['results'] as List? ?? const [];
    return list.map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  Future<Map<String, dynamic>> doctorCallNext() async =>
      Map<String, dynamic>.from(await requestJson('POST', '/api/v1/queue/doctor/call-next/', body: {}) as Map);

  Future<List<Map<String, dynamic>>> fetchAdmissions() async {
    final res = await requestJson('GET', '/api/v1/ipd/admissions/?status=admitted');
    final list = res is List ? res : (res as Map)['results'] as List? ?? [];
    return list.map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  Future<List<Map<String, dynamic>>> fetchNursingWorklist() async {
    final res = await requestJson('GET', '/api/v1/nursing/worklist/');
    if (res is List) {
      return res.map((e) => Map<String, dynamic>.from(e as Map)).toList();
    }
    final map = Map<String, dynamic>.from(res as Map);
    final list = map['patients'] as List? ?? map['items'] as List? ?? map['results'] as List? ?? const [];
    return list.map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  Future<Map<String, dynamic>> fetchAdmissionMar(String admissionId) async =>
      Map<String, dynamic>.from(await requestJson('GET', '/api/v1/nursing/admissions/$admissionId/mar/') as Map);

  Future<void> recordVitals(String admissionId, Map<String, dynamic> payload) async {
    await requestJson('POST', '/api/v1/nursing/admissions/$admissionId/vitals/', body: payload);
  }

  Future<void> recordMarDose(
    String orderId, {
    required String outcome,
    required int seenRecords,
    String? scheduledFor,
    String doseGiven = '',
    String reason = '',
  }) async {
    await requestJson(
      'POST',
      '/api/v1/nursing/orders/$orderId/doses/',
      body: {
        'outcome': outcome,
        'seen_records': seenRecords,
        'scheduled_for': ?scheduledFor,
        'dose_given': doseGiven,
        'reason': reason,
      },
    );
  }

  // ---- Hospital Admin (/api/v1/) ----

  Future<Map<String, dynamic>> fetchAdminCensus() async =>
      Map<String, dynamic>.from(await requestJson('GET', '/api/v1/reports/census/') as Map);

  Future<Map<String, dynamic>> fetchAdminCollections() async =>
      Map<String, dynamic>.from(await requestJson('GET', '/api/v1/reports/collections/') as Map);

  Future<Map<String, dynamic>> fetchAdminUnbilled() async =>
      Map<String, dynamic>.from(await requestJson('GET', '/api/v1/reports/unbilled/') as Map);

  Future<Map<String, dynamic>> fetchAdminStockAlerts() async =>
      Map<String, dynamic>.from(await requestJson('GET', '/api/v1/reports/stock-alerts/') as Map);

  Future<List<Map<String, dynamic>>> fetchBatchCorrections() async {
    final res = await requestJson('GET', '/api/v1/stores/batch-corrections/');
    final list = res is List ? res : (res as Map)['results'] as List? ?? [];
    return list.map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  Future<Map<String, dynamic>> decideBatchCorrection(
    String correctionId, {
    required bool approve,
    String decisionNote = '',
  }) async =>
      Map<String, dynamic>.from(
        await requestJson(
          'POST',
          '/api/v1/stores/batch-corrections/$correctionId/decide/',
          body: {'approve': approve, 'decision_note': decisionNote},
        ) as Map,
      );

  Future<List<Map<String, dynamic>>> fetchPurchaseOrders() async {
    final res = await requestJson('GET', '/api/v1/stores/purchase-orders/');
    final list = res is List ? res : (res as Map)['results'] as List? ?? [];
    return list.map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  Future<void> approvePurchaseOrder(String poId) async {
    await requestJson('POST', '/api/v1/stores/purchase-orders/$poId/approve/', body: {});
  }

  Future<Map<String, dynamic>> fetchBillingApprovals() async =>
      Map<String, dynamic>.from(await requestJson('GET', '/api/v1/billing/approvals/') as Map);

  Future<void> decideBillingRefund(String refundId, {required bool approve, String note = ''}) async {
    await requestJson(
      'POST',
      '/api/v1/billing/refunds/$refundId/decision/',
      body: {'approve': approve, 'note': note},
    );
  }

  Future<List<Map<String, dynamic>>> fetchFeatureModules() async {
    final res = await requestJson('GET', '/api/v1/modules/');
    final list = res is List ? res : (res as Map)['results'] as List? ?? [];
    return list.map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  Future<Map<String, dynamic>> toggleFeatureModule(String code, {required bool isEnabled}) async =>
      Map<String, dynamic>.from(
        await requestJson('PATCH', '/api/v1/modules/$code/', body: {'is_enabled': isEnabled}) as Map,
      );

  Future<List<Map<String, dynamic>>> fetchOutboxEvents() async {
    final res = await requestJson('GET', '/api/v1/outbox/events/');
    final list = res is List ? res : (res as Map)['results'] as List? ?? [];
    return list.map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  Future<void> replayOutboxEvent(String eventId) async {
    await requestJson('POST', '/api/v1/outbox/events/$eventId/replay/', body: {});
  }
}
