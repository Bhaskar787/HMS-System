import 'package:flutter/material.dart';

import '../../core/bikram_sambat.dart';
import '../../core/localization.dart';
import '../auth/auth_controller.dart';

class HospitalAdminShell extends StatefulWidget {
  const HospitalAdminShell({super.key, required this.auth});
  final AuthController auth;

  @override
  State<HospitalAdminShell> createState() => _HospitalAdminShellState();
}

class _HospitalAdminShellState extends State<HospitalAdminShell> {
  int _tab = 0;
  bool _loading = true;
  String? _notice;
  Map<String, dynamic> _census = const {};
  Map<String, dynamic> _collections = const {};
  Map<String, dynamic> _unbilled = const {};
  Map<String, dynamic> _stockAlerts = const {};
  List<Map<String, dynamic>> _batchCorrections = const [];
  List<Map<String, dynamic>> _purchaseOrders = const [];
  Map<String, dynamic> _billingApprovals = const {};
  List<Map<String, dynamic>> _modules = const [];
  List<Map<String, dynamic>> _outboxEvents = const [];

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
        c.fetchAdminCensus().catchError((_) => <String, dynamic>{}),
        c.fetchAdminCollections().catchError((_) => <String, dynamic>{}),
        c.fetchAdminUnbilled().catchError((_) => <String, dynamic>{}),
        c.fetchAdminStockAlerts().catchError((_) => <String, dynamic>{}),
        c.fetchBatchCorrections().catchError((_) => <Map<String, dynamic>>[]),
        c.fetchPurchaseOrders().catchError((_) => <Map<String, dynamic>>[]),
        c.fetchBillingApprovals().catchError((_) => <String, dynamic>{}),
        c.fetchFeatureModules().catchError((_) => <Map<String, dynamic>>[]),
        c.fetchOutboxEvents().catchError((_) => <Map<String, dynamic>>[]),
      ]);
      if (!mounted) return;
      setState(() {
        _census = results[0] as Map<String, dynamic>;
        _collections = results[1] as Map<String, dynamic>;
        _unbilled = results[2] as Map<String, dynamic>;
        _stockAlerts = results[3] as Map<String, dynamic>;
        _batchCorrections = results[4] as List<Map<String, dynamic>>;
        _purchaseOrders = results[5] as List<Map<String, dynamic>>;
        _billingApprovals = results[6] as Map<String, dynamic>;
        _modules = results[7] as List<Map<String, dynamic>>;
        _outboxEvents = results[8] as List<Map<String, dynamic>>;
      });
    } catch (e) {
      if (mounted) setState(() => _notice = e.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _run(Future<void> Function() task, String okMsg) async {
    try {
      await task();
      if (mounted) setState(() => _notice = okMsg);
      await _load();
    } catch (e) {
      if (mounted) setState(() => _notice = e.toString());
    }
  }

  @override
  Widget build(BuildContext context) {
    final loc = widget.auth.locale;
    final nep = loc == AppLocale.ne;
    final staff = widget.auth.profile?['staff'];
    final adminName = (staff is Map ? staff['full_name'] : null)?.toString() ??
        widget.auth.profile?['username']?.toString() ??
        'Admin';

    return Scaffold(
      appBar: AppBar(
        title: Text('${AppStrings.get(loc, 'hospitalAdmin')} · $adminName', overflow: TextOverflow.ellipsis),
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
                  if (_notice != null)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 12),
                      child: MaterialBanner(
                        content: Text(_notice!),
                        actions: [
                          TextButton(onPressed: () => setState(() => _notice = null), child: const Text('OK')),
                        ],
                      ),
                    ),
                  if (_tab == 0) _buildSummary(nep),
                  if (_tab == 1) _buildApprovals(loc),
                  if (_tab == 2) _buildModulesAndOps(),
                ],
              ),
            ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tab,
        onDestinationSelected: (idx) => setState(() => _tab = idx),
        destinations: [
          NavigationDestination(
            icon: const Icon(Icons.analytics_outlined),
            label: AppStrings.get(loc, 'executiveSummary'),
          ),
          NavigationDestination(
            icon: const Icon(Icons.fact_check_outlined),
            label: AppStrings.get(loc, 'approvals'),
          ),
          NavigationDestination(
            icon: const Icon(Icons.tune_outlined),
            label: AppStrings.get(loc, 'modules'),
          ),
        ],
      ),
    );
  }

  Widget _buildSummary(bool nep) {
    final todayIso = DateTime.now().toIso8601String().substring(0, 10);
    final totals = Map<String, dynamic>.from((_collections['totals'] as Map?) ?? {});
    final unbilledSummary = Map<String, dynamic>.from((_unbilled['summary'] as Map?) ?? {});
    final stockSummary = Map<String, dynamic>.from((_stockAlerts['summary'] as Map?) ?? {});

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Card(
          child: ListTile(
            leading: const Icon(Icons.calendar_today),
            title: Text(formatBsFromIso(todayIso, nepali: nep)),
            subtitle: Text('Facility ${widget.auth.client.facilityCode} · AD $todayIso'),
          ),
        ),
        const SizedBox(height: 10),
        Card(
          child: ListTile(
            title: Text(
              'OPD: ${_census['opd_visits'] ?? 0} · ER: ${_census['er_visits'] ?? 0} · IPD: ${_census['ipd_current_admitted'] ?? 0}',
            ),
            subtitle: Text(
              'Beds occupied: ${_census['beds_occupied'] ?? 0}/${_census['beds_total_active'] ?? 0} · OT: ${_census['ot_operations'] ?? 0}',
            ),
          ),
        ),
        Card(
          child: ListTile(
            title: Text('Collections: NPR ${totals['payments'] ?? '0.00'}'),
            subtitle: Text('Refunds: NPR ${totals['refunds'] ?? '0.00'} · Deposits held: NPR ${totals['deposit_balance_held'] ?? '0.00'}'),
          ),
        ),
        Card(
          child: ListTile(
            title: Text('Unbilled pending charges: ${unbilledSummary['total_pending'] ?? 0}'),
            subtitle: Text(
              'Stock expired: ${stockSummary['expired_count'] ?? 0} · Below reorder: ${stockSummary['below_reorder_count'] ?? 0}',
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildApprovals(AppLocale loc) {
    final pendingCorrections = _batchCorrections.where((c) => c['status'] == 'pending').toList();
    final draftPos = _purchaseOrders.where((po) => po['status'] == 'draft').toList();
    final pendingRefunds = ((_billingApprovals['refunds'] as List?) ?? const [])
        .map((e) => Map<String, dynamic>.from(e as Map))
        .toList();

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text('Stores Batch Corrections', style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
        const SizedBox(height: 6),
        if (pendingCorrections.isEmpty)
          const Card(child: ListTile(title: Text('No pending batch correction requests.')))
        else
          ...pendingCorrections.map(
            (c) => Card(
              child: Padding(
                padding: const EdgeInsets.all(14),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      '${c['sku'] ?? ''} · ${c['item_name'] ?? ''} [${c['batch_no'] ?? ''}]',
                      style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 15),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      'Cost ${c['old_unit_cost']} → ${c['new_unit_cost']} · MRP ${c['old_mrp']} → ${c['new_mrp']}\nReason: ${c['reason'] ?? ''}',
                    ),
                    const SizedBox(height: 8),
                    Wrap(
                      spacing: 8,
                      children: [
                        FilledButton.tonal(
                          onPressed: () => _run(
                            () => widget.auth.client.decideBatchCorrection(c['id'].toString(), approve: true),
                            'Batch correction approved.',
                          ),
                          child: Text(AppStrings.get(loc, 'approve')),
                        ),
                        OutlinedButton(
                          onPressed: () => _run(
                            () => widget.auth.client.decideBatchCorrection(
                              c['id'].toString(),
                              approve: false,
                              decisionNote: 'Rejected from admin mobile',
                            ),
                            'Batch correction rejected.',
                          ),
                          child: Text(AppStrings.get(loc, 'reject')),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ),
          ),
        const SizedBox(height: 12),
        const Text('Draft Purchase Orders', style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
        const SizedBox(height: 6),
        if (draftPos.isEmpty)
          const Card(child: ListTile(title: Text('No draft purchase orders awaiting approval.')))
        else
          ...draftPos.map(
            (po) => Card(
              child: Padding(
                padding: const EdgeInsets.all(14),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      '${po['po_number'] ?? ''} · ${po['vendor_name'] ?? ''}',
                      style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 15),
                    ),
                    const SizedBox(height: 4),
                    Text('Store: ${po['store_code'] ?? ''} · NPR ${po['total_amount'] ?? '0'}'),
                    const SizedBox(height: 8),
                    Align(
                      alignment: Alignment.centerRight,
                      child: FilledButton.tonal(
                        onPressed: () => _run(
                          () => widget.auth.client.approvePurchaseOrder(po['id'].toString()),
                          'Approved PO ${po['po_number']}.',
                        ),
                        child: Text(AppStrings.get(loc, 'approve')),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        const SizedBox(height: 12),
        const Text('Billing Refund Approvals', style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
        const SizedBox(height: 6),
        if (pendingRefunds.isEmpty)
          const Card(child: ListTile(title: Text('No high-value refunds awaiting approval.')))
        else
          ...pendingRefunds.map(
            (r) => Card(
              child: Padding(
                padding: const EdgeInsets.all(14),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'NPR ${r['amount'] ?? '0'} · ${r['patient_name'] ?? ''}',
                      style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 15),
                    ),
                    const SizedBox(height: 4),
                    Text('${r['reason'] ?? ''}'),
                    const SizedBox(height: 8),
                    Align(
                      alignment: Alignment.centerRight,
                      child: FilledButton.tonal(
                        onPressed: () => _run(
                          () => widget.auth.client.decideBillingRefund(r['id'].toString(), approve: true),
                          'Refund approved.',
                        ),
                        child: Text(AppStrings.get(loc, 'approve')),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
      ],
    );
  }

  Widget _buildModulesAndOps() {
    final deadEvents = _outboxEvents.where((e) => e['status'] == 'dead_letter' || e['status'] == 'failed').toList();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text('Feature Modules', style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
        const SizedBox(height: 6),
        if (_modules.isEmpty)
          const Card(child: ListTile(title: Text('No module list returned.')))
        else
          ..._modules.map((m) {
            final code = (m['code'] ?? m['module'] ?? '').toString();
            final enabled = m['is_enabled'] == true;
            return Card(
              child: SwitchListTile(
                title: Text('${m['name'] ?? code} ($code)'),
                subtitle: Text('Phase ${m['phase'] ?? ''} · ${m['domain'] ?? ''}'),
                value: enabled,
                onChanged: code.isEmpty
                    ? null
                    : (next) => _run(
                          () => widget.auth.client.toggleFeatureModule(code, isEnabled: next),
                          'Module $code ${next ? 'enabled' : 'disabled'}.',
                        ),
              ),
            );
          }),
        const SizedBox(height: 12),
        const Text('Outbox Failed / Dead-letter Events', style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
        const SizedBox(height: 6),
        if (deadEvents.isEmpty)
          const Card(child: ListTile(title: Text('No failed or dead-letter outbox events.')))
        else
          ...deadEvents.map(
            (ev) => Card(
              child: ListTile(
                title: Text('${ev['event_type'] ?? ''} (${ev['status'] ?? ''})'),
                subtitle: Text('${ev['last_error'] ?? ''}'),
                trailing: TextButton(
                  onPressed: () => _run(
                    () => widget.auth.client.replayOutboxEvent(ev['id'].toString()),
                    'Queued event for replay.',
                  ),
                  child: const Text('Replay'),
                ),
              ),
            ),
          ),
      ],
    );
  }
}
