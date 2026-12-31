import 'package:flutter/material.dart';

import '../../core/bikram_sambat.dart';
import '../../core/localization.dart';
import '../../core/ui.dart';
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

  /// Why a section is missing, by name. One closed service must not empty the others.
  final Map<String, String> _failed = {};

  Future<T> _fetch<T>(String name, Future<T> request, T empty) async {
    try {
      final result = await request;
      _failed.remove(name);
      return result;
    } catch (e) {
      _failed[name] = errorText(e);
      return empty;
    }
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _message = null;
    });
    final c = widget.auth.client;
    const noRows = <Map<String, dynamic>>[];
    await Future.wait([
      _fetch('appointments', c.fetchPortalAppointments(), noRows).then((v) => _appointments = v),
      _fetch('tokens', c.fetchPortalQueueTokens(), noRows).then((v) => _tokens = v),
      _fetch('billing', c.fetchPortalBilling(), const <String, dynamic>{}).then((v) => _billing = v),
      _fetch('reports', c.fetchPortalLabReports(), noRows).then((v) => _labReports = v),
      _fetch('links', c.fetchPortalShareLinks(), noRows).then((v) => _shareLinks = v),
    ]);
    if (mounted) setState(() => _loading = false);
  }

  bool _paying = false;

  Future<void> _pay(String invoiceId, String number, String amount) async {
    if (_paying) return;
    _paying = true;
    // One key for this attempt, so a repeated request can never pay twice.
    final key = 'mob-$invoiceId-${DateTime.now().microsecondsSinceEpoch}';
    try {
      if (!await confirmAction(context,
          title: 'Pay with eSewa?', message: '$number · NPR $amount', action: 'Pay NPR $amount')) {
        return;
      }
      await widget.auth.client.initiatePortalInvoicePay(invoiceId, 'esewa', amount: amount, idempotencyKey: key);
      await _load();
      if (mounted) setState(() => _message = 'Payment recorded for $number.');
    } catch (e) {
      if (mounted) setState(() => _message = errorText(e));
    } finally {
      _paying = false;
    }
  }

  @override
  Widget build(BuildContext context) {
    final loc = widget.auth.locale;
    final nep = loc == AppLocale.ne;
    final patientName = widget.auth.profile?['name']?.toString() ?? 'Patient';

    return Scaffold(
      appBar: AppBar(
        title: Text('${AppStrings.get(loc, 'patientPortal')} · $patientName', overflow: TextOverflow.ellipsis),
        actions: [
          IconButton(icon: const Icon(Icons.refresh), tooltip: 'Refresh', onPressed: _load),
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
                  if (_message != null)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 12),
                      child: MaterialBanner(
                        content: Text(_message!),
                        actions: [
                          TextButton(onPressed: () => setState(() => _message = null), child: const Text('OK')),
                        ],
                      ),
                    ),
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
        if (_failed['tokens'] case final reason?)
          LoadFailedCard(what: 'Your queue token', reason: reason)
        else if (_tokens.isEmpty)
          const Card(child: ListTile(title: Text('No active walk-in or appointment tokens today.')))
        else
          ..._tokens.map(
            (t) {
              final tokenLabel = (t['token'] ?? t['token_number'] ?? t['code'] ?? '').toString();
              final dept = (t['department'] ?? t['department_name'] ?? '').toString();
              final ahead = t['people_ahead'] ?? t['ahead_count'] ?? 0;
              final statusText = (t['status_text'] ?? t['status'] ?? '').toString();
              final doctor = (t['doctor'] ?? '').toString();
              return Card(
                child: ListTile(
                  leading: CircleAvatar(child: Text(tokenLabel.isEmpty ? '?' : tokenLabel.substring(0, tokenLabel.length > 3 ? 3 : tokenLabel.length))),
                  title: Text('Token $tokenLabel · $dept'),
                  subtitle: Text('${doctor.isNotEmpty ? '$doctor · ' : ''}Ahead: $ahead · $statusText'),
                ),
              );
            },
          ),
      ],
    );
  }

  Widget _buildAppointments(bool nep) {
    if (_failed['appointments'] case final reason?) return LoadFailedCard(what: 'Your visits', reason: reason);
    if (_appointments.isEmpty) {
      return const Card(child: ListTile(title: Text('No upcoming or past appointments.')));
    }
    return Column(
      children: _appointments.map((a) {
        final doc = (a['doctor'] ?? a['doctor_name'] ?? 'Doctor').toString();
        final dept = (a['department'] ?? '').toString();
        final rawDate = (a['appointment_date'] ?? a['slot_date'] ?? '').toString();
        return Card(
          child: ListTile(
            title: Text('$doc · ${a['status'] ?? ''}'),
            subtitle: Text(
              rawDate.isNotEmpty
                  ? '${dept.isNotEmpty ? '$dept · ' : ''}${formatBsFromIso(rawDate, nepali: nep)} ($rawDate)'
                  : (a['scheduled_for']?.toString() ?? a['start_at']?.toString() ?? ''),
            ),
          ),
        );
      }).toList(),
    );
  }

  Widget _buildBilling() {
    if (_failed['billing'] case final reason?) return LoadFailedCard(what: 'Your bills', reason: reason);
    final canPay = _billing['online_payments_enabled'] == true;
    final invoices = (_billing['invoices'] as List?) ?? const [];
    final computedDue = invoices.fold<double>(0.0, (sum, raw) {
      final inv = raw as Map;
      return sum + (double.tryParse((inv['balance'] ?? '0').toString()) ?? 0.0);
    });
    final totalDue = _billing['total_due']?.toString() ?? computedDue.toStringAsFixed(2);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Card(
          child: ListTile(
            leading: const Icon(Icons.account_balance_wallet_outlined),
            title: Text('Balance Due: NPR $totalDue'),
            subtitle: Text('Deposit Held: NPR ${_billing['deposit_balance'] ?? '0.00'}'),
          ),
        ),
        const SizedBox(height: 8),
        ...invoices.map((raw) {
          final inv = Map<String, dynamic>.from(raw as Map);
          final invId = inv['id']?.toString() ?? '';
          final payAmount = (inv['balance'] ?? inv['total'] ?? '0').toString();
          return Card(
            child: ListTile(
              title: Text('${inv['number'] ?? 'Invoice'} · NPR $payAmount'),
              subtitle: Text('Total: NPR ${inv['total'] ?? payAmount} · Paid: NPR ${inv['paid'] ?? '0.00'}'),
              trailing: !canPay || invId.isEmpty || (double.tryParse(payAmount) ?? 0) <= 0
                  ? null
                  : FilledButton.tonal(
                      onPressed: () => _pay(invId, (inv['number'] ?? 'Invoice').toString(), payAmount),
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
              final created = await widget.auth.client.createPortalShareLink();
              await _load();
              if (mounted) {
                setState(() => _message = 'Share link ready: ${created['share_path'] ?? created['token_prefix'] ?? 'ok'}');
              }
            } catch (e) {
              if (mounted) setState(() => _message = errorText(e));
            }
          },
        ),
        const SizedBox(height: 12),
        if (_failed['links'] case final reason?) LoadFailedCard(what: 'Your share links', reason: reason),
        ..._shareLinks.map(
          (link) => Card(
            child: ListTile(
              title: Text('Share (${link['scope'] ?? 'summary'}) · ${link['token_prefix'] ?? ''}'),
              subtitle: Text('Expires: ${link['expires_at'] ?? ''}'),
              trailing: IconButton(
                icon: const Icon(Icons.delete_outline),
                onPressed: () async {
                  try {
                    await widget.auth.client.revokePortalShareLink(link['id'].toString());
                    await _load();
                  } catch (e) {
                    if (mounted) setState(() => _message = errorText(e));
                  }
                },
              ),
            ),
          ),
        ),
        const Divider(height: 24),
        const Text('Authorized Lab Reports', style: TextStyle(fontWeight: FontWeight.bold)),
        if (_failed['reports'] case final reason?)
          LoadFailedCard(what: 'Your lab reports', reason: reason)
        else if (_labReports.isEmpty)
          const Card(child: ListTile(title: Text('No authorized lab reports yet.')))
        else
          ..._labReports.map((r) {
            final title = (r['report_number'] ?? r['test_name'] ?? 'Lab Report').toString();
            final rawDate = (r['issued_at'] ?? r['authorized_at'] ?? '').toString();
            final iso = rawDate.length >= 10 ? rawDate.substring(0, 10) : '';
            return Card(
              child: ListTile(
                title: Text('$title (${r['accession'] ?? ''})'),
                subtitle: Text(
                  '${r['department'] != null ? '${r['department']} · ' : ''}${iso.isNotEmpty ? formatBsFromIso(iso, nepali: nep) : ''}',
                ),
              ),
            );
          }),
      ],
    );
  }
}
