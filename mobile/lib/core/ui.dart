import 'package:flutter/material.dart';

import 'hms_api_client.dart';
import 'localization.dart';

/// What to tell the person when a request fails.
String errorText(Object error) => error is ApiException
    ? error.detail
    : tr('Could not reach the hospital server. Check your connection and try again.');

class _ReasonDialog extends StatefulWidget {
  const _ReasonDialog({required this.question, required this.action});
  final String question;
  final String action;

  @override
  State<_ReasonDialog> createState() => _ReasonDialogState();
}

class _ReasonDialogState extends State<_ReasonDialog> {
  final _reason = TextEditingController();
  bool _missing = false;

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  void _done() {
    final reason = _reason.text.trim();
    if (reason.isEmpty) {
      setState(() => _missing = true);
    } else {
      Navigator.pop(context, reason);
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(widget.question),
        content: TextField(
          controller: _reason,
          maxLength: 250,
          autofocus: true,
          decoration: InputDecoration(
            labelText: tr('Reason'),
            errorText: _missing ? tr('Give a reason.') : null,
            border: const OutlineInputBorder(),
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Cancel'))),
          FilledButton(onPressed: _done, child: Text(widget.action)),
        ],
      );
}

/// Asks why. Null when the person cancels.
Future<String?> askReason(BuildContext context, {required String question, required String action}) =>
    showDialog<String>(context: context, builder: (_) => _ReasonDialog(question: question, action: action));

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
        title: Text(tr('{what} could not be loaded', {'what': what}), style: TextStyle(color: colors.onErrorContainer)),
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
          TextButton(onPressed: () => Navigator.pop(context, false), child: Text(tr('Cancel'))),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: Text(action)),
        ],
      ),
    ) ??
    false;
