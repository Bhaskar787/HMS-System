import 'package:flutter/material.dart';

import '../../core/bikram_sambat.dart';
import '../../core/localization.dart';
import '../../core/ui.dart';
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

  /// Why a section is missing, by name. A failed total must not read as zero.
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
      _notice = null;
    });
    final c = widget.auth.client;
    const none = <String, dynamic>{};
    const noRows = <Map<String, dynamic>>[];
    await Future.wait([
      _fetch('census', c.fetchAdminCensus(), none).then((v) => _census = v),
      _fetch('collections', c.fetchAdminCollections(), none).then((v) => _collections = v),
      _fetch('unbilled', c.fetchAdminUnbilled(), none).then((v) => _unbilled = v),
      _fetch('stock', c.fetchAdminStockAlerts(), none).then((v) => _stockAlerts = v),
      _fetch('corrections', c.fetchBatchCorrections(), noRows).then((v) => _batchCorrections = v),
      _fetch('orders', c.fetchPurchaseOrders(), noRows).then((v) => _purchaseOrders = v),
      _fetch('refunds', c.fetchBillingApprovals(), none).then((v) => _billingApprovals = v),
      _fetch('modules', c.fetchFeatureModules(), noRows).then((v) => _modules = v),
      _fetch('events', c.fetchOutboxEvents(), noRows).then((v) => _outboxEvents = v),
    ]);
    if (mounted) setState(() => _loading = false);
  }

  bool _busy = false;

  /// With [ask], the person confirms first: these decisions move money or switch parts of the hospital off.
  Future<void> _run(Future<void> Function() task, String okMsg, {String? ask, String? action}) async {
    if (_busy) return;
    _busy = true;
    try {
      final yes = action ?? AppStrings.get(widget.auth.locale, 'approve');
      if (ask != null && !await confirmAction(context, title: '$yes?', message: ask, action: yes)) return;
      await task();
      await _load();
      if (mounted) setState(() => _notice = okMsg);
    } catch (e) {
      if (mounted) setState(() => _notice = errorText(e));
    } finally {
      _busy = false;
    }
  }

  /// A rejection always carries the approver's own reason.
  Future<void> _reject(String question, Future<void> Function(String reason) task, String okMsg) async {
    final reason = await askReason(context, question: question, action: AppStrings.get(widget.auth.locale, 'reject'));
    if (reason != null) await _run(() => task(reason), okMsg);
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
            subtitle: Text(tr('Facility {facility} · AD {date}', {'facility': widget.auth.client.facilityCode, 'date': todayIso})),
          ),
        ),
        const SizedBox(height: 10),
        if (_failed['census'] case final reason?)
          LoadFailedCard(what: tr('Patient numbers'), reason: reason)
        else Card(
          child: ListTile(
            title: Text(
              tr('OPD: {opd} · ER: {er} · IPD: {ipd}', {'opd': _census['opd_visits'] ?? 0, 'er': _census['er_visits'] ?? 0, 'ipd': _census['ipd_current_admitted'] ?? 0}),
            ),
            subtitle: Text(
              tr('Beds occupied: {used}/{total} · OT: {ot}', {'used': _census['beds_occupied'] ?? 0, 'total': _census['beds_total_active'] ?? 0, 'ot': _census['ot_operations'] ?? 0}),
            ),
          ),
        ),
        if (_failed['collections'] case final reason?)
          LoadFailedCard(what: tr('Collections'), reason: reason)
        else Card(
          child: ListTile(
            title: Text(tr('Collections: NPR {amount}', {'amount': totals['payments'] ?? '0.00'})),
            subtitle: Text(tr('Refunds: NPR {refunds} · Deposits held: NPR {deposits}', {'refunds': totals['refunds'] ?? '0.00', 'deposits': totals['deposit_balance_held'] ?? '0.00'})),
          ),
        ),
        if (_failed['unbilled'] ?? _failed['stock'] case final reason?)
          LoadFailedCard(what: tr('Unbilled charges and stock alerts'), reason: reason)
        else Card(
          child: ListTile(
            title: Text(tr('Unbilled pending charges: {count}', {'count': unbilledSummary['total_pending'] ?? 0})),
            subtitle: Text(
              tr('Stock expired: {expired} · Below reorder: {low}', {'expired': stockSummary['expired_count'] ?? 0, 'low': stockSummary['below_reorder_count'] ?? 0}),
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
        Text(tr('Stores Batch Corrections'), style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
        const SizedBox(height: 6),
        if (_failed['corrections'] case final reason?)
          LoadFailedCard(what: tr('Batch corrections'), reason: reason)
        else if (pendingCorrections.isEmpty)
          Card(child: ListTile(title: Text(tr('No pending batch correction requests.'))))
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
                      tr('Cost {cost} → {newCost} · MRP {mrp} → {newMrp}\nReason: {reason}', {'cost': c['old_unit_cost'], 'newCost': c['new_unit_cost'], 'mrp': c['old_mrp'], 'newMrp': c['new_mrp'], 'reason': c['reason'] ?? ''}),
                    ),
                    const SizedBox(height: 8),
                    Wrap(
                      spacing: 8,
                      children: [
                        FilledButton.tonal(
                          onPressed: () => _run(
                            () => widget.auth.client.decideBatchCorrection(c['id'].toString(), approve: true),
                            tr('Batch correction approved.'),
                            ask: tr('Change the cost and price of {item} [{batch}]?', {'item': c['item_name'], 'batch': c['batch_no']}),
                          ),
                          child: Text(AppStrings.get(loc, 'approve')),
                        ),
                        OutlinedButton(
                          onPressed: () => _reject(
                            tr('Reject the correction for {item} [{batch}]?', {'item': c['item_name'], 'batch': c['batch_no']}),
                            (reason) => widget.auth.client
                                .decideBatchCorrection(c['id'].toString(), approve: false, decisionNote: reason),
                            tr('Batch correction rejected.'),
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
        Text(tr('Draft Purchase Orders'), style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
        const SizedBox(height: 6),
        if (_failed['orders'] case final reason?)
          LoadFailedCard(what: tr('Purchase orders'), reason: reason)
        else if (draftPos.isEmpty)
          Card(child: ListTile(title: Text(tr('No draft purchase orders awaiting approval.'))))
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
                    Text(tr('Store: {store} · NPR {amount}', {'store': po['store_code'] ?? '', 'amount': po['total_amount'] ?? '0'})),
                    const SizedBox(height: 8),
                    Align(
                      alignment: Alignment.centerRight,
                      child: FilledButton.tonal(
                        onPressed: () => _run(
                          () => widget.auth.client.approvePurchaseOrder(po['id'].toString()),
                          tr('Approved PO {number}.', {'number': po['po_number']}),
                    ask: '${po['po_number']} · ${po['vendor_name'] ?? ''} · NPR ${po['total_amount'] ?? '0'}',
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
        Text(tr('Billing Refund Approvals'), style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
        const SizedBox(height: 6),
        if (_failed['refunds'] case final reason?)
          LoadFailedCard(what: tr('Refunds'), reason: reason)
        else if (pendingRefunds.isEmpty)
          Card(child: ListTile(title: Text(tr('No high-value refunds awaiting approval.'))))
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
                    if (r['requested_by_me'] == true)
                      Text(tr('You asked for this refund, so another person must decide it.'))
                    else
                      Wrap(
                        spacing: 8,
                        children: [
                          FilledButton.tonal(
                            onPressed: () => _run(
                              () => widget.auth.client.decideBillingRefund(r['id'].toString(), approve: true),
                              tr('Refund approved.'),
                              ask: tr('Refund NPR {amount} to {name}?', {'amount': r['amount'] ?? '0', 'name': r['patient_name'] ?? ''}),
                            ),
                            child: Text(AppStrings.get(loc, 'approve')),
                          ),
                          OutlinedButton(
                            onPressed: () => _reject(
                              tr('Reject the refund of NPR {amount} to {name}?', {'amount': r['amount'] ?? '0', 'name': r['patient_name'] ?? ''}),
                              (reason) => widget.auth.client
                                  .decideBillingRefund(r['id'].toString(), approve: false, note: reason),
                              tr('Refund rejected.'),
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
      ],
    );
  }

  Widget _buildModulesAndOps() {
    final deadEvents = _outboxEvents.where((e) => e['status'] == 'dead_letter' || e['status'] == 'failed').toList();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(tr('Feature Modules'), style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
        const SizedBox(height: 6),
        if (_failed['modules'] case final reason?)
          LoadFailedCard(what: tr('Modules'), reason: reason)
        else if (_modules.isEmpty)
          Card(child: ListTile(title: Text(tr('No module list returned.'))))
        else
          ..._modules.map((m) {
            final code = (m['code'] ?? m['module'] ?? '').toString();
            final enabled = m['is_enabled'] == true;
            return Card(
              child: SwitchListTile(
                title: Text('${m['name'] ?? code} ($code)'),
                subtitle: Text(tr('Phase {phase} · {area}', {'phase': m['phase'] ?? '', 'area': m['domain'] ?? ''})),
                value: enabled,
                onChanged: code.isEmpty
                    ? null
                    : (next) => _run(
                          () => widget.auth.client.toggleFeatureModule(code, isEnabled: next),
                          next ? tr('Module {code} switched on.', {'code': code}) : tr('Module {code} switched off.', {'code': code}),
                          ask: tr(
                            next
                                ? '{name} will be available to everyone at this hospital.'
                                : '{name} will be hidden from everyone at this hospital.',
                            {'name': m['name'] ?? code},
                          ),
                          action: next ? tr('Switch on') : tr('Switch off'),
                        ),
              ),
            );
          }),
        const SizedBox(height: 12),
        Text(tr('Outbox Failed / Dead-letter Events'), style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
        const SizedBox(height: 6),
        if (_failed['events'] case final reason?)
          LoadFailedCard(what: tr('Outbox events'), reason: reason)
        else if (deadEvents.isEmpty)
          Card(child: ListTile(title: Text(tr('No failed or dead-letter outbox events.'))))
        else
          ...deadEvents.map(
            (ev) => Card(
              child: ListTile(
                title: Text('${ev['event_type'] ?? ''} (${ev['status'] ?? ''})'),
                subtitle: Text('${ev['last_error'] ?? ''}'),
                trailing: TextButton(
                  onPressed: () => _run(
                    () => widget.auth.client.replayOutboxEvent(ev['id'].toString()),
                    tr('Queued event for replay.'),
                  ),
                  child: Text(tr('Replay')),
                ),
              ),
            ),
          ),
      ],
    );
  }
}
