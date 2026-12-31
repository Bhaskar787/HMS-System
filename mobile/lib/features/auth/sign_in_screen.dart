import 'package:flutter/material.dart';

import '../../core/localization.dart';
import 'auth_controller.dart';

class SignInScreen extends StatefulWidget {
  const SignInScreen({super.key, required this.controller});
  final AuthController controller;

  @override
  State<SignInScreen> createState() => _SignInScreenState();
}

class _SignInScreenState extends State<SignInScreen> {
  final _serverCtrl = TextEditingController();
  final _facilityCtrl = TextEditingController();
  final _idCtrl = TextEditingController();
  final _passCtrl = TextEditingController();
  final _otpCtrl = TextEditingController();

  @override
  void initState() {
    super.initState();
    _serverCtrl.text = widget.controller.client.baseUrl;
    _facilityCtrl.text = widget.controller.client.facilityCode;
  }

  @override
  void dispose() {
    _serverCtrl.dispose();
    _facilityCtrl.dispose();
    _idCtrl.dispose();
    _passCtrl.dispose();
    _otpCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final c = widget.controller;
    final loc = c.locale;

    return Scaffold(
      appBar: AppBar(
        title: Text(AppStrings.get(loc, 'appTitle')),
        actions: [
          TextButton(
            onPressed: c.toggleLocale,
            child: Text(loc == AppLocale.en ? 'नेपाली' : 'EN'),
          ),
        ],
      ),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            Card(
              elevation: 0,
              color: Theme.of(context).colorScheme.primaryContainer.withAlpha(90),
              child: Padding(
                padding: const EdgeInsets.all(14),
                child: Row(
                  children: [
                    Icon(Icons.local_hospital_outlined, size: 32, color: Theme.of(context).colorScheme.primary),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            AppStrings.get(loc, 'appTitle'),
                            style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
                          ),
                          const SizedBox(height: 2),
                          Text(
                            AppStrings.get(loc, 'appSubtitle'),
                            style: Theme.of(context).textTheme.bodySmall,
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 16),
            SegmentedButton<AudienceMode>(
              showSelectedIcon: false,
              segments: [
                ButtonSegment(
                  value: AudienceMode.patient,
                  icon: const Icon(Icons.person_outline, size: 18),
                  label: Text(AppStrings.get(loc, 'patientPortal'), maxLines: 1, overflow: TextOverflow.ellipsis),
                ),
                ButtonSegment(
                  value: AudienceMode.staff,
                  icon: const Icon(Icons.medical_services_outlined, size: 18),
                  label: Text(AppStrings.get(loc, 'clinicalRounds'), maxLines: 1, overflow: TextOverflow.ellipsis),
                ),
                ButtonSegment(
                  value: AudienceMode.admin,
                  icon: const Icon(Icons.admin_panel_settings_outlined, size: 18),
                  label: Text(AppStrings.get(loc, 'hospitalAdmin'), maxLines: 1, overflow: TextOverflow.ellipsis),
                ),
              ],
              selected: {c.audience},
              onSelectionChanged: (sel) => c.setAudience(sel.first),
            ),
            const SizedBox(height: 16),
            Row(
              children: [
                Expanded(
                  flex: 3,
                  child: TextField(
                    key: const Key('server_url_field'),
                    controller: _serverCtrl,
                    keyboardType: TextInputType.url,
                    decoration: InputDecoration(labelText: AppStrings.get(loc, 'baseUrl'), border: const OutlineInputBorder()),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  flex: 1,
                  child: TextField(
                    key: const Key('facility_code_field'),
                    controller: _facilityCtrl,
                    textCapitalization: TextCapitalization.characters,
                    decoration: InputDecoration(labelText: AppStrings.get(loc, 'facilityCode'), border: const OutlineInputBorder()),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 16),
            if (c.pendingChallengeId != null && c.audience == AudienceMode.patient) ...[
              TextField(
                key: const Key('otp_field'),
                controller: _otpCtrl,
                keyboardType: TextInputType.number,
                decoration: InputDecoration(
                  labelText: AppStrings.get(loc, 'otpCode'),
                  hintText: '123456',
                  border: const OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 12),
              Row(
                children: [
                  Expanded(
                    child: FilledButton(
                      onPressed: c.busy ? null : () => c.verifyPatientOtp(_otpCtrl.text),
                      child: c.busy
                          ? const SizedBox(height: 18, width: 18, child: CircularProgressIndicator(strokeWidth: 2))
                          : Text(AppStrings.get(loc, 'verifyOtp')),
                    ),
                  ),
                  const SizedBox(width: 8),
                  TextButton(
                    onPressed: c.busy ? null : c.cancelOtpChallenge,
                    child: Text(AppStrings.get(loc, 'changeNumber')),
                  ),
                ],
              ),
            ] else ...[
              TextField(
                key: const Key('identifier_field'),
                controller: _idCtrl,
                keyboardType: c.audience == AudienceMode.patient ? TextInputType.phone : TextInputType.text,
                decoration: InputDecoration(
                  labelText: AppStrings.get(loc, c.audience == AudienceMode.patient ? 'phone' : 'username'),
                  hintText: c.audience == AudienceMode.patient ? '9800000001' : 'username',
                  border: const OutlineInputBorder(),
                ),
              ),
              if (c.audience != AudienceMode.patient) ...[
                const SizedBox(height: 12),
                TextField(
                  key: const Key('password_field'),
                  controller: _passCtrl,
                  obscureText: true,
                  decoration: InputDecoration(labelText: AppStrings.get(loc, 'password'), border: const OutlineInputBorder()),
                ),
              ],
              const SizedBox(height: 16),
              FilledButton(
                onPressed: c.busy
                    ? null
                    : () {
                        if (!c.updateServer(baseUrl: _serverCtrl.text, facilityCode: _facilityCtrl.text)) return;
                        if (c.audience == AudienceMode.patient) {
                          c.submitPatientLogin(phone: _idCtrl.text);
                        } else {
                          c.submitStaffLogin(username: _idCtrl.text, password: _passCtrl.text);
                        }
                      },
                child: c.busy
                    ? const SizedBox(height: 18, width: 18, child: CircularProgressIndicator(strokeWidth: 2))
                    : Text(AppStrings.get(loc, c.audience == AudienceMode.patient ? 'sendOtp' : 'signIn')),
              ),
            ],
            if (c.error != null) ...[
              const SizedBox(height: 12),
              Card(
                elevation: 0,
                color: Theme.of(context).colorScheme.errorContainer,
                child: Padding(
                  padding: const EdgeInsets.all(12),
                  child: Text(c.error!, style: TextStyle(color: Theme.of(context).colorScheme.onErrorContainer)),
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
