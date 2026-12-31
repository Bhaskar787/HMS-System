import 'package:flutter/material.dart';

import '../../core/bikram_sambat.dart';
import '../../core/localization.dart';
import '../../core/ui.dart';
import '../auth/auth_controller.dart';
import 'dose_picker.dart';
import 'vitals_dialog.dart';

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

  /// Why a list is missing, by name. A failed list must not read as "no patients".
  final Map<String, String> _failed = {};

  Future<List<Map<String, dynamic>>> _fetch(String name, Future<List<Map<String, dynamic>>> request) async {
    try {
      final rows = await request;
      _failed.remove(name);
      return rows;
    } catch (e) {
      _failed[name] = errorText(e);
      return const [];
    }
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _notice = null;
    });
    final c = widget.auth.client;
    final results = await Future.wait([
      _fetch('queue', c.fetchDoctorQueue()),
      _fetch('admissions', c.fetchAdmissions()),
      _fetch('worklist', c.fetchNursingWorklist()),
    ]);
    if (!mounted) return;
    setState(() {
      _queue = results[0];
      _admissions = results[1];
      _nursingWorklist = results[2];
      _loading = false;
    });
  }

  Future<void> _recordVitals(String admissionId, String patientName) async {
    final saved = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => VitalsDialog(
        patientName: patientName,
        onSave: (measured) => widget.auth.client.recordVitals(admissionId, measured),
      ),
    );
    if (saved == true && mounted) setState(() => _notice = tr('Vitals recorded for {name}.', {'name': patientName}));
  }

  bool _recordingDose = false;

  Future<void> _giveDose(String admissionId, String patientName) async {
    if (_recordingDose) return;
    _recordingDose = true;
    final c = widget.auth.client;
    try {
      final choices = dosesToGive(await c.fetchAdmissionMar(admissionId));
      if (!mounted) return;
      if (choices.isEmpty) {
        setState(() => _notice = tr('No medicine is due for {name}.', {'name': patientName}));
        return;
      }
      final choice = await showDialog<DoseChoice>(
        context: context,
        builder: (_) => DosePicker(patientName: patientName, choices: choices),
      );
      if (choice == null || !mounted) return;
      final sure = await confirmAction(
        context,
        title: tr('Record this dose as given?'),
        message: '$patientName\n${choice.medicine} · ${choice.dose}\n'
            '${[choice.route, choice.timing].where((e) => e.isNotEmpty).join(' · ')}',
        action: tr('Dose given'),
      );
      if (!sure) return;
      await c.recordMarDose(
        choice.orderId,
        outcome: 'given',
        seenRecords: choice.seenRecords,
        scheduledFor: choice.scheduledFor,
        doseGiven: choice.dose,
      );
      await _load();
      if (mounted) setState(() => _notice = tr('Dose given to {name}: {medicine}.', {'name': patientName, 'medicine': choice.medicine}));
    } catch (e) {
      if (mounted) setState(() => _notice = errorText(e));
    } finally {
      _recordingDose = false;
    }
  }

  @override
  Widget build(BuildContext context) {
    final loc = widget.auth.locale;
    final nep = loc == AppLocale.ne;
    final staff = widget.auth.profile?['staff'];
    final staffName = (staff is Map ? staff['full_name'] : null)?.toString() ??
        widget.auth.profile?['username']?.toString() ??
        'Clinician';

    return Scaffold(
      appBar: AppBar(
        title: Text('${AppStrings.get(loc, 'clinicalRounds')} · $staffName', overflow: TextOverflow.ellipsis),
        actions: [
          IconButton(icon: const Icon(Icons.refresh), tooltip: tr('Refresh'), onPressed: _load),
          TextButton(onPressed: widget.auth.toggleLocale, child: Text(nep ? 'EN' : 'नेपाली')),
          IconButton(icon: const Icon(Icons.logout), tooltip: AppStrings.get(loc, 'signOut'), onPressed: widget.auth.signOut),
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
                    Padding(
                      padding: const EdgeInsets.only(bottom: 12),
                      child: MaterialBanner(
                        content: Text(_notice!),
                        actions: [
                          TextButton(onPressed: () => setState(() => _notice = null), child: Text(tr('OK'))),
                        ],
                      ),
                    ),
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
              if (mounted) setState(() => _notice = errorText(e));
            }
          },
        ),
        const SizedBox(height: 12),
        if (_failed['queue'] case final reason?)
          LoadFailedCard(what: tr('The OPD queue'), reason: reason)
        else if (_queue.isEmpty)
          Card(child: ListTile(title: Text(tr('No patients waiting in OPD queue.'))))
        else
          ..._queue.map(
            (q) {
              final token = (q['token'] ?? q['token_number'] ?? q['code'] ?? '').toString();
              final uhid = (q['uhid'] ?? q['patient_uhid'] ?? '').toString();
              final serving = q['_now_serving'] == true;
              return Card(
                child: ListTile(
                  leading: Icon(serving ? Icons.play_circle_outline : Icons.confirmation_number_outlined),
                  title: Text('$token · ${q['patient_name'] ?? ''}'),
                  subtitle: Text(tr('UHID: {uhid} · Status: {status}', {'uhid': uhid, 'status': trStatus(q['status'])})),
                ),
              );
            },
          ),
      ],
    );
  }

  Widget _buildWardRounds(AppLocale loc, bool nep) {
    if (_failed['admissions'] case final reason?) return LoadFailedCard(what: tr('Ward patients'), reason: reason);
    if (_admissions.isEmpty) {
      return Card(child: ListTile(title: Text(tr('No active inpatient admissions on your ward.'))));
    }
    return Column(
      children: _admissions.map((adm) {
        final admId = adm['id'].toString();
        final patientObj = adm['patient'];
        final patientName = (patientObj is Map ? patientObj['name'] : adm['patient_name'])?.toString() ?? '';
        final bedObj = adm['bed'];
        final bedLabel = bedObj is Map
            ? '${bedObj['ward'] ?? ''} · ${bedObj['code'] ?? ''}'
            : (adm['bed_label'] ?? adm['ward_name'] ?? 'Ward').toString();
        final admittedRaw = adm['admitted_at']?.toString() ?? '';
        final admittedDate = admittedRaw.length >= 10 ? admittedRaw.substring(0, 10) : '';
        return Card(
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('$patientName ($bedLabel)', style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 15)),
                const SizedBox(height: 4),
                Text(
                  admittedDate.isNotEmpty
                      ? tr('Admitted: {date}', {'date': formatBsFromIso(admittedDate, nepali: nep)})
                      : tr('Status: {status}', {'status': trStatus(adm['status'])}),
                  style: Theme.of(context).textTheme.bodySmall,
                ),
                const SizedBox(height: 8),
                Align(
                  alignment: Alignment.centerRight,
                  child: FilledButton.tonal(
                    onPressed: () => _recordVitals(admId, patientName),
                    child: Text(AppStrings.get(loc, 'recordVitals')),
                  ),
                ),
              ],
            ),
          ),
        );
      }).toList(),
    );
  }

  Widget _buildNursingMar(AppLocale loc) {
    if (_failed['worklist'] case final reason?) return LoadFailedCard(what: tr('The nursing worklist'), reason: reason);
    if (_nursingWorklist.isEmpty) {
      return Card(child: ListTile(title: Text(tr('No pending nursing doses due right now.'))));
    }
    return Column(
      children: _nursingWorklist.map((item) {
        final patientObj = item['patient'];
        final patientName = (patientObj is Map ? patientObj['name'] : item['patient_name'])?.toString() ?? '';
        final bedObj = item['bed'];
        final bedText = bedObj is Map ? '${bedObj['ward'] ?? ''} · ${bedObj['code'] ?? ''}' : '';
        final dosesDue = item['doses_due'];
        final titleText = item['drug_name'] != null
            ? '${item['drug_name']} · ${item['dose'] ?? ''}'
            : '$patientName${bedText.isNotEmpty ? ' ($bedText)' : ''}';
        final subtitleText = item['due_at'] != null
            ? tr('{name} · Due: {time}', {'name': patientName, 'time': item['due_at']})
            : tr('Doses due: {count} · Admission: {number}', {'count': dosesDue ?? 0, 'number': item['number'] ?? item['id'] ?? ''});
        return Card(
          child: ListTile(
            title: Text(titleText),
            subtitle: Text(subtitleText),
            trailing: FilledButton.tonal(
              onPressed: () => _giveDose(item['id'].toString(), patientName),
              child: Text(AppStrings.get(loc, 'giveDose')),
            ),
          ),
        );
      }).toList(),
    );
  }
}
