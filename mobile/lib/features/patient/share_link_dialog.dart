import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../core/localization.dart';

class ShareLinkDialog extends StatefulWidget {
  const ShareLinkDialog({super.key, required this.link});
  final String link;

  @override
  State<ShareLinkDialog> createState() => _ShareLinkDialogState();
}

class _ShareLinkDialogState extends State<ShareLinkDialog> {
  bool _copied = false;

  Future<void> _copy() async {
    await Clipboard.setData(ClipboardData(text: widget.link));
    if (mounted) setState(() => _copied = true);
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(tr('Your share link')),
        scrollable: true,
        content: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            SelectableText(widget.link),
            const SizedBox(height: 12),
            Text(tr('Anyone with this link can see your records for 24 hours. Copy it now: it is shown only once.')),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Close'))),
          FilledButton.icon(
            icon: Icon(_copied ? Icons.check : Icons.copy, size: 18),
            onPressed: _copy,
            label: Text(tr(_copied ? 'Copied' : 'Copy link')),
          ),
        ],
      );
}
