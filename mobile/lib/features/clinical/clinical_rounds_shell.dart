import 'package:flutter/material.dart';

import '../../core/bikram_sambat.dart';
import '../../core/localization.dart';
import '../auth/auth_controller.dart';

class ClinicalRoundsShell extends StatefulWidget {
  const ClinicalRoundsShell({super.key, required this.auth});
  final AuthController auth;

  @override
  State<ClinicalRoundsShell> createState() => _ClinicalRoundsShellState();
}

class _ClinicalRoundsShellState extends State<ClinicalRoundsShell> {
  int _tab = 0;
  bool _loading = true;
  String? _notice;
  List<Map<String, dynamic>> _queue = const [];
  List<Map<String, dynamic>> _admissions = const [];
  List<Map<String, dynamic>> _nursingWorklist = const [];

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _notice = null;
    });
    final c = widget.auth.client;
    try {
      final results = await Future.wait([
        c.fetchDoctorQueue().catchError((_) => <Map<String, dynamic>>[]),
        c.fetchAdmissions().catchError((_) => <Map<String, dynamic>>[]),
        c.fetchNursingWorklist().catchError((_) => <Map<String, dynamic>>[]),
      ]);
      if (!mounted) return;
      setState(() {
        _queue = results[0];
        _admissions = results[1];
        _nursingWorklist = results[2];
      });
    } catch (e) {
      if (mounted) setState(() => _notice = e.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final loc = widget.auth.locale;
    final nep = loc == AppLocale.ne;
    final staffName = widget.auth.profile?['username']?.toString() ?? 'Clinician';

    return Scaffold(
      appBar: AppBar(
        title: Text('${AppStrings.get(loc, 'clinicalRounds')} · $staffName'),
        actions: [
          IconButton(icon: const Icon(Icons.refresh), onPressed: _load),
          TextButton(onPressed: widget.auth.toggleLocale, child: Text(nep ? 'EN' : 'नेपाली')),
          IconButton(icon: const Icon(Icons.logout), onPressed: widget.auth.signOut),
        ],
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView(
                padding: const EdgeInsets.all(16),
                children: [
                  if (_notice != null)
                    Padding(padding: const EdgeInsets.only(bottom: 12), child: Text(_notice!)),
                  if (_tab == 0) _buildOpdQueue(loc),
                  if (_tab == 1) _buildWardRounds(loc, nep),
                  if (_tab == 2) _buildNursingMar(loc),
                ],
              ),
            ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tab,
        onDestinationSelected: (idx) => setState(() => _tab = idx),
        destinations: [
          NavigationDestination(icon: const Icon(Icons.queue_outlined), label: AppStrings.get(loc, 'opdQueue')),
          NavigationDestination(icon: const Icon(Icons.hotel_outlined), label: AppStrings.get(loc, 'wardBeds')),
          NavigationDestination(icon: const Icon(Icons.medication_outlined), label: AppStrings.get(loc, 'nursingMar')),
        ],
      ),
    );
  }

  Widget _buildOpdQueue(AppLocale loc) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        FilledButton.icon(
          icon: const Icon(Icons.campaign_outlined),
          label: Text(AppStrings.get(loc, 'callNext')),
          onPressed: () async {
            try {
              await widget.auth.client.doctorCallNext();
              await _load();
            } catch (e) {
              if (mounted) setState(() => _notice = e.toString());
            }
          },
        ),
        const SizedBox(height: 12),
        if (_queue.isEmpty)
          const Card(child: ListTile(title: Text('No patients waiting in OPD queue.')))
        else
          ..._queue.map(
            (q) => Card(
              child: ListTile(
                title: Text('${q['token_number'] ?? q['code'] ?? ''} · ${q['patient_name'] ?? ''}'),
                subtitle: Text('UHID: ${q['patient_uhid'] ?? ''} · Status: ${q['status'] ?? ''}'),
              ),
            ),
          ),
      ],
    );
  }

  Widget _buildWardRounds(AppLocale loc, bool nep) {
    if (_admissions.isEmpty) {
      return const Card(child: ListTile(title: Text('No active inpatient admissions on your ward.')));
    }
    return Column(
      children: _admissions.map((adm) {
        final admId = adm['id'].toString();
        final admittedDate = adm['admitted_at']?.toString().substring(0, 10) ?? '';
        return Card(
          child: ListTile(
            title: Text('${adm['patient_name'] ?? ''} (${adm['bed_label'] ?? adm['ward_name'] ?? 'Ward'})'),
            subtitle: Text(
              admittedDate.isNotEmpty
                  ? 'Admitted: ${formatBsFromIso(admittedDate, nepali: nep)}'
                  : 'Status: ${adm['status'] ?? ''}',
            ),
            trailing: TextButton(
              onPressed: () async {
                try {
                  await widget.auth.client.recordVitals(admId, {'pulse': 76, 'temperature_c': '36.8', 'spo2': 98});
                  if (mounted) setState(() => _notice = 'Vitals recorded for ${adm['patient_name'] ?? 'patient'}.');
                } catch (e) {
                  if (mounted) setState(() => _notice = e.toString());
                }
              },
              child: Text(AppStrings.get(loc, 'recordVitals')),
            ),
          ),
        );
      }).toList(),
    );
  }

  Widget _buildNursingMar(AppLocale loc) {
    if (_nursingWorklist.isEmpty) {
      return const Card(child: ListTile(title: Text('No pending nursing doses due right now.')));
    }
    return Column(
      children: _nursingWorklist.map((item) {
        final orderId = (item['order_id'] ?? item['id'] ?? '').toString();
        return Card(
          child: ListTile(
            title: Text('${item['drug_name'] ?? item['medicine'] ?? 'Medication'} · ${item['dose'] ?? ''}'),
            subtitle: Text('${item['patient_name'] ?? ''} · Due: ${item['due_at'] ?? ''}'),
            trailing: FilledButton.tonal(
              onPressed: orderId.isEmpty
                  ? null
                  : () async {
                      try {
                        await widget.auth.client.recordMarDose(orderId, outcome: 'given');
                        await _load();
                      } catch (e) {
                        if (mounted) setState(() => _notice = e.toString());
                      }
                    },
              child: Text(AppStrings.get(loc, 'giveDose')),
            ),
          ),
        );
      }).toList(),
    );
  }
}
