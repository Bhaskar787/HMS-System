import 'package:flutter/material.dart';

import '../../core/localization.dart';
import '../../core/ui.dart';

/// Every field starts empty: only what was measured and typed is ever saved.
class VitalsDialog extends StatefulWidget {
  const VitalsDialog({super.key, required this.patientName, required this.onSave});
  final String patientName;
  final Future<void> Function(Map<String, dynamic> measured) onSave;

  @override
  State<VitalsDialog> createState() => _VitalsDialogState();
}

class _VitalsDialogState extends State<VitalsDialog> {
  // Field, label, and the same limits as the server (VITAL_LIMITS).
  static const _fields = <(String, String, num, num)>[
    ('bp_systolic', 'BP systolic (mmHg)', 50, 300),
    ('bp_diastolic', 'BP diastolic (mmHg)', 20, 200),
    ('pulse', 'Pulse (per minute)', 20, 300),
    ('respiratory_rate', 'Breaths (per minute)', 4, 80),
    ('temperature_c', 'Temperature (°C)', 30, 45),
    ('spo2', 'SpO₂ (%)', 30, 100),
  ];

  final _form = GlobalKey<FormState>();
  final _values = {for (final field in _fields) field.$1: TextEditingController()};
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    for (final controller in _values.values) {
      controller.dispose();
    }
    super.dispose();
  }

  num? _parse(String name, String text) => name == 'temperature_c' ? double.tryParse(text) : int.tryParse(text);

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    final measured = <String, dynamic>{};
    for (final (name, _, _, _) in _fields) {
      final text = _values[name]!.text.trim();
      if (text.isNotEmpty) measured[name] = name == 'temperature_c' ? text : int.parse(text);
    }
    if (measured.isEmpty) {
      setState(() => _error = tr('Enter at least one measurement.'));
      return;
    }
    if (measured.containsKey('bp_systolic') != measured.containsKey('bp_diastolic')) {
      setState(() => _error = tr('Enter both blood pressure readings.'));
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.onSave(measured);
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = errorText(e);
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(tr('Vitals · {name}', {'name': widget.patientName})),
        scrollable: true,
        content: Form(
          key: _form,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              for (final (name, label, low, high) in _fields)
                Padding(
                  padding: const EdgeInsets.only(bottom: 10),
                  child: TextFormField(
                    key: Key('vitals_$name'),
                    controller: _values[name],
                    keyboardType: const TextInputType.numberWithOptions(decimal: true),
                    decoration: InputDecoration(labelText: tr(label), border: const OutlineInputBorder()),
                    validator: (text) {
                      if (text == null || text.trim().isEmpty) return null;
                      final value = _parse(name, text.trim());
                      return value == null || value < low || value > high ? tr('Enter {low} to {high}', {'low': low, 'high': high}) : null;
                    },
                  ),
                ),
              if (_error != null) Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
            ],
          ),
        ),
        actions: [
          TextButton(onPressed: _busy ? null : () => Navigator.pop(context, false), child: Text(tr('Cancel'))),
          FilledButton(onPressed: _busy ? null : _save, child: Text(tr('Save vitals'))),
        ],
      );
}
