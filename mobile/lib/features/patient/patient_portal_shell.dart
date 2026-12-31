import 'package:flutter/material.dart';

import '../../core/bikram_sambat.dart';
import '../../core/localization.dart';
import '../auth/auth_controller.dart';

class PatientPortalShell extends StatefulWidget {
  const PatientPortalShell({super.key, required this.auth});
  final AuthController auth;

  @override
  State<PatientPortalShell> createState() => _PatientPortalShellState();
}

class _PatientPortalShellState extends State<PatientPortalShell> {
  int _tab = 0;
  bool _loading = true;
  String? _message;
  List<Map<String, dynamic>> _appointments = const [];
  List<Map<String, dynamic>> _tokens = const [];
  Map<String, dynamic> _billing = const {};
  List<Map<String, dynamic>> _labReports = const [];
  List<Map<String, dynamic>> _shareLinks = const [];

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _message = null;
    });
    final c = widget.auth.client;
    try {
      final results = await Future.wait([
        c.fetchPortalAppointments(),
        c.fetchPortalQueueTokens(),
        c.fetchPortalBilling(),
        c.fetchPortalLabReports(),
        c.fetchPortalShareLinks(),
      ]);
      if (!mounted) return;
      setState(() {
        _appointments = results[0] as List<Map<String, dynamic>>;
        _tokens = results[1] as List<Map<String, dynamic>>;
        _billing = results[2] as Map<String, dynamic>;
        _labReports = results[3] as List<Map<String, dynamic>>;
        _shareLinks = results[4] as List<Map<String, dynamic>>;
      });
    } catch (e) {
      if (mounted) setState(() => _message = e.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final loc = widget.auth.locale;
    final nep = loc == AppLocale.ne;
    final patientName = widget.auth.profile?['name']?.toString() ?? 'Patient';

    return Scaffold(
      appBar: AppBar(
        title: Text('${AppStrings.get(loc, 'patientPortal')} · $patientName'),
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
                  if (_message != null)
                    Padding(padding: const EdgeInsets.only(bottom: 12), child: Text(_message!)),
                  if (_tab == 0) _buildOverview(nep),
                  if (_tab == 1) _buildAppointments(nep),
                  if (_tab == 2) _buildBilling(),
                  if (_tab == 3) _buildReportsAndShare(loc, nep),
                ],
              ),
            ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tab,
        onDestinationSelected: (idx) => setState(() => _tab = idx),
        destinations: [
          NavigationDestination(icon: const Icon(Icons.home_outlined), label: AppStrings.get(loc, 'overview')),
          NavigationDestination(icon: const Icon(Icons.calendar_today_outlined), label: AppStrings.get(loc, 'appointments')),
          NavigationDestination(icon: const Icon(Icons.receipt_long_outlined), label: AppStrings.get(loc, 'billing')),
          NavigationDestination(icon: const Icon(Icons.share_outlined), label: AppStrings.get(loc, 'records')),
        ],
      ),
    );
  }

  Widget _buildOverview(bool nep) {
    final todayIso = DateTime.now().toIso8601String().substring(0, 10);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Card(
          child: ListTile(
            leading: const Icon(Icons.calendar_month),
            title: Text(formatBsFromIso(todayIso, nepali: nep)),
            subtitle: Text('AD $todayIso'),
          ),
        ),
        const SizedBox(height: 12),
        const Text('Live e-Token Queue', style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
        const SizedBox(height: 6),
        if (_tokens.isEmpty)
          const Card(child: ListTile(title: Text('No active walk-in or appointment tokens today.')))
        else
          ..._tokens.map(
            (t) => Card(
              child: ListTile(
                title: Text('Token ${t['token_number'] ?? t['code'] ?? ''} · ${t['department_name'] ?? ''}'),
                subtitle: Text('Ahead: ${t['ahead_count'] ?? 0} · Status: ${t['status'] ?? ''}'),
              ),
            ),
          ),
      ],
    );
  }

  Widget _buildAppointments(bool nep) {
    if (_appointments.isEmpty) {
      return const Card(child: ListTile(title: Text('No upcoming or past appointments.')));
    }
    return Column(
      children: _appointments
          .map(
            (a) => Card(
              child: ListTile(
                title: Text('${a['doctor_name'] ?? 'Doctor'} · ${a['status'] ?? ''}'),
                subtitle: Text(
                  a['slot_date'] != null
                      ? '${formatBsFromIso(a['slot_date'].toString(), nepali: nep)} (${a['slot_date']})'
                      : (a['scheduled_for']?.toString() ?? ''),
                ),
              ),
            ),
          )
          .toList(),
    );
  }

  Widget _buildBilling() {
    final invoices = (_billing['invoices'] as List?) ?? const [];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Card(
          child: ListTile(
            title: Text('Balance Due: NPR ${_billing['total_due'] ?? '0.00'}'),
            subtitle: Text('Deposit Held: NPR ${_billing['deposit_balance'] ?? '0.00'}'),
          ),
        ),
        const SizedBox(height: 8),
        ...invoices.map((raw) {
          final inv = Map<String, dynamic>.from(raw as Map);
          final invId = inv['id']?.toString() ?? '';
          return Card(
            child: ListTile(
              title: Text('${inv['number'] ?? 'Invoice'} · NPR ${inv['balance'] ?? inv['total'] ?? '0'}'),
              subtitle: Text('Status: ${inv['status'] ?? ''}'),
              trailing: TextButton(
                onPressed: invId.isEmpty
                    ? null
                    : () async {
                        try {
                          await widget.auth.client.initiatePortalInvoicePay(invId, 'esewa');
                          if (mounted) setState(() => _message = 'eSewa payment session initiated.');
                        } catch (e) {
                          if (mounted) setState(() => _message = e.toString());
                        }
                      },
                child: const Text('Pay eSewa'),
              ),
            ),
          );
        }),
      ],
    );
  }

  Widget _buildReportsAndShare(AppLocale loc, bool nep) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        FilledButton.icon(
          icon: const Icon(Icons.link),
          label: Text(AppStrings.get(loc, 'createShareLink')),
          onPressed: () async {
            try {
              await widget.auth.client.createPortalShareLink();
              await _load();
            } catch (e) {
              if (mounted) setState(() => _message = e.toString());
            }
          },
        ),
        const SizedBox(height: 12),
        ..._shareLinks.map(
          (link) => Card(
            child: ListTile(
              title: Text('Share (${link['scope'] ?? 'summary'})'),
              subtitle: Text('Expires: ${link['expires_at'] ?? ''}'),
              trailing: IconButton(
                icon: const Icon(Icons.delete_outline),
                onPressed: () async {
                  await widget.auth.client.revokePortalShareLink(link['id'].toString());
                  await _load();
                },
              ),
            ),
          ),
        ),
        const Divider(height: 24),
        const Text('Authorized Lab Reports', style: TextStyle(fontWeight: FontWeight.bold)),
        ..._labReports.map(
          (r) => Card(
            child: ListTile(
              title: Text('${r['test_name'] ?? 'Lab Report'} (${r['accession'] ?? ''})'),
              subtitle: Text(
                r['authorized_at'] != null
                    ? formatBsFromIso(r['authorized_at'].toString().substring(0, 10), nepali: nep)
                    : '',
              ),
            ),
          ),
        ),
      ],
    );
  }
}
