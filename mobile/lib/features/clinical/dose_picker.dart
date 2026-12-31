import 'package:flutter/material.dart';

import '../../core/localization.dart';

/// One dose that could be given now, exactly as it stands on the medication chart.
class DoseChoice {
  const DoseChoice({
    required this.orderId,
    required this.medicine,
    required this.dose,
    required this.route,
    required this.timing,
    required this.seenRecords,
    required this.needsSecondNurse,
    this.scheduledFor,
    this.instructions = '',
  });

  final String orderId;
  final String medicine;
  final String dose;
  final String route;
  final String timing;
  final int seenRecords;
  final bool needsSecondNurse;
  final String? scheduledFor;
  final String instructions;
}

String _clock(String iso) {
  final at = DateTime.tryParse(iso)?.toLocal();
  if (at == null) return iso;
  String two(int n) => n.toString().padLeft(2, '0');
  return '${two(at.day)}/${two(at.month)} ${two(at.hour)}:${two(at.minute)}';
}

/// Active orders only. A fixed-time order offers its oldest waiting dose; the server refuses anything else.
List<DoseChoice> dosesToGive(Map<String, dynamic> chart) {
  final choices = <DoseChoice>[];
  for (final raw in (chart['orders'] as List? ?? const [])) {
    final row = Map<String, dynamic>.from(raw as Map);
    final order = Map<String, dynamic>.from(row['order'] as Map);
    if (order['status'] != 'active') continue;
    final records = (row['record_count'] as int?) ?? 0;
    String? slot;
    String timing;
    switch (order['schedule']) {
      case 'times':
        final waiting = [
          ...(row['overdue'] as List? ?? const []).map((e) => e.toString()),
          ...(row['slots'] as List? ?? const [])
              .where((s) => (s as Map)['is_due'] == true)
              .map((s) => (s as Map)['scheduled_for'].toString()),
        ];
        if (waiting.isEmpty) continue;
        slot = waiting.first;
        timing = tr('Due {time}', {'time': _clock(slot)});
      case 'once':
        if (records > 0) continue;
        timing = tr('One dose');
      default:
        timing = tr('When needed');
    }
    choices.add(DoseChoice(
      orderId: order['id'].toString(),
      medicine: [order['drug_name'], order['strength']].where((e) => e != null && '$e'.isNotEmpty).join(' '),
      dose: (order['dose'] ?? '').toString(),
      route: trStatus(order['route']),
      timing: timing,
      seenRecords: records,
      needsSecondNurse: row['needs_second_nurse'] == true,
      scheduledFor: slot,
      instructions: (order['instructions'] ?? '').toString(),
    ));
  }
  return choices;
}

/// The nurse picks the medicine. Nothing is chosen for them.
class DosePicker extends StatelessWidget {
  const DosePicker({super.key, required this.patientName, required this.choices});
  final String patientName;
  final List<DoseChoice> choices;

  @override
  Widget build(BuildContext context) => SimpleDialog(
        title: Text(tr('Which medicine for {name}?', {'name': patientName})),
        children: [
          for (final choice in choices)
            ListTile(
              enabled: !choice.needsSecondNurse,
              title: Text('${choice.medicine} · ${choice.dose}'),
              subtitle: Text([
                [choice.route, choice.timing].where((e) => e.isNotEmpty).join(' · '),
                if (choice.instructions.isNotEmpty) choice.instructions,
                if (choice.needsSecondNurse) tr('Needs a second nurse. Record it on the hospital website.'),
              ].join('\n')),
              onTap: () => Navigator.pop(context, choice),
            ),
          Align(
            alignment: Alignment.centerRight,
            child: TextButton(onPressed: () => Navigator.pop(context), child: Text(tr('Cancel'))),
          ),
        ],
      );
}
