import 'package:flutter/material.dart';

import 'hms_api_client.dart';

/// What to tell the person when a request fails.
String errorText(Object error) => error is ApiException
    ? error.detail
    : 'Could not reach the hospital server. Check your connection and try again.';

/// Shown instead of a list or a total that did not load, so that a failure never looks like "nothing to do".
class LoadFailedCard extends StatelessWidget {
  const LoadFailedCard({super.key, required this.what, required this.reason});
  final String what;
  final String reason;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Card(
      color: colors.errorContainer,
      child: ListTile(
        leading: Icon(Icons.error_outline, color: colors.onErrorContainer),
        title: Text('$what could not be loaded', style: TextStyle(color: colors.onErrorContainer)),
        subtitle: Text(reason, style: TextStyle(color: colors.onErrorContainer)),
      ),
    );
  }
}

Future<bool> confirmAction(
  BuildContext context, {
  required String title,
  required String message,
  required String action,
}) async =>
    await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(title),
        content: Text(message),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: Text(action)),
        ],
      ),
    ) ??
    false;
