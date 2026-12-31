import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Where the sign-in is kept while the app is closed.
abstract class SessionStore {
  Future<Map<String, dynamic>?> read();
  Future<void> write(Map<String, dynamic> session);
  Future<void> clear();
}

/// Uses the phone's own encrypted store (Android Keystore, iOS Keychain).
class SecureSessionStore implements SessionStore {
  const SecureSessionStore();
  static const _key = 'hms.session';
  static const _storage = FlutterSecureStorage(
    iOptions: IOSOptions(accessibility: KeychainAccessibility.unlocked_this_device),
  );

  @override
  Future<Map<String, dynamic>?> read() async {
    try {
      final text = await _storage.read(key: _key);
      return text == null ? null : Map<String, dynamic>.from(jsonDecode(text) as Map);
    } catch (_) {
      // Unreadable, for example after the phone's lock was reset: sign in again.
      return null;
    }
  }

  @override
  Future<void> write(Map<String, dynamic> session) => _storage.write(key: _key, value: jsonEncode(session));

  @override
  Future<void> clear() => _storage.delete(key: _key);
}
