import 'package:flutter/foundation.dart';

/// Set when building for a hospital: `--dart-define=HMS_SERVER=https://hms.example.org`.
const _builtIn = String.fromEnvironment('HMS_SERVER');

/// The patient website, when it is not on the same address as the server.
const _website = String.fromEnvironment('HMS_WEBSITE');

/// The emulator address is only a help while developing.
String get defaultServer => _builtIn.isNotEmpty ? _builtIn : (kDebugMode ? 'http://10.0.2.2:8000' : '');

String websiteLink(String server, String path) =>
    '${(_website.isNotEmpty ? _website : server).replaceFirst(RegExp(r'/+$'), '')}$path';

/// Why this address cannot be used, or null. Patient data and passwords only travel encrypted;
/// plain http is for developer builds talking to a computer on the same network.
String? serverAddressProblem(String address, {bool developer = kDebugMode}) {
  final uri = Uri.tryParse(address.trim());
  if (uri == null || uri.host.isEmpty || uri.userInfo.isNotEmpty || uri.hasQuery || uri.hasFragment) {
    return 'Enter the full server address, for example https://hms.example.org';
  }
  if (uri.isScheme('https')) return null;
  if (developer && uri.isScheme('http') && _isLocal(uri.host)) return null;
  return 'The server address must start with https://';
}

bool _isLocal(String host) =>
    host == 'localhost' ||
    RegExp(r'^(127|10)\.\d+\.\d+\.\d+$').hasMatch(host) ||
    RegExp(r'^192\.168\.\d+\.\d+$').hasMatch(host) ||
    RegExp(r'^172\.(1[6-9]|2\d|3[01])\.\d+\.\d+$').hasMatch(host);
