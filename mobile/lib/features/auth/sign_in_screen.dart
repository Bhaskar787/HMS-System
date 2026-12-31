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
            SegmentedButton<AudienceMode>(
              segments: [
                ButtonSegment(
                  value: AudienceMode.patient,
                  icon: const Icon(Icons.person_outline),
                  label: Text(AppStrings.get(loc, 'patientPortal')),
                ),
                ButtonSegment(
                  value: AudienceMode.staff,
                  icon: const Icon(Icons.medical_services_outlined),
                  label: Text(AppStrings.get(loc, 'clinicalRounds')),
                ),
                ButtonSegment(
                  value: AudienceMode.admin,
                  icon: const Icon(Icons.admin_panel_settings_outlined),
                  label: Text(AppStrings.get(loc, 'hospitalAdmin')),
                ),
              ],
              selected: {c.audience},
              onSelectionChanged: (sel) => c.setAudience(sel.first),
            ),
            const SizedBox(height: 16),
            TextField(
              controller: _serverCtrl,
              decoration: InputDecoration(labelText: AppStrings.get(loc, 'baseUrl'), border: const OutlineInputBorder()),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: _facilityCtrl,
              decoration: InputDecoration(labelText: AppStrings.get(loc, 'facilityCode'), border: const OutlineInputBorder()),
            ),
            const SizedBox(height: 16),
            if (c.pendingChallengeId != null && c.audience == AudienceMode.patient) ...[
              TextField(
                controller: _otpCtrl,
                keyboardType: TextInputType.number,
                decoration: InputDecoration(labelText: AppStrings.get(loc, 'otpCode'), border: const OutlineInputBorder()),
              ),
              const SizedBox(height: 12),
              FilledButton(
                onPressed: c.busy ? null : () => c.verifyPatientOtp(_otpCtrl.text),
                child: Text(AppStrings.get(loc, 'verifyOtp')),
              ),
            ] else ...[
              TextField(
                controller: _idCtrl,
                decoration: InputDecoration(
                  labelText: AppStrings.get(loc, c.audience == AudienceMode.patient ? 'phone' : 'username'),
                  border: const OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 12),
              TextField(
                controller: _passCtrl,
                obscureText: true,
                decoration: InputDecoration(labelText: AppStrings.get(loc, 'password'), border: const OutlineInputBorder()),
              ),
              const SizedBox(height: 16),
              FilledButton(
                onPressed: c.busy
                    ? null
                    : () {
                        c.updateServer(baseUrl: _serverCtrl.text, facilityCode: _facilityCtrl.text);
                        if (c.audience == AudienceMode.patient) {
                          c.submitPatientLogin(phone: _idCtrl.text, password: _passCtrl.text);
                        } else {
                          c.submitStaffLogin(username: _idCtrl.text, password: _passCtrl.text);
                        }
                      },
                child: c.busy
                    ? const SizedBox(height: 18, width: 18, child: CircularProgressIndicator(strokeWidth: 2))
                    : Text(AppStrings.get(loc, 'signIn')),
              ),
            ],
            if (c.error != null) ...[
              const SizedBox(height: 12),
              Text(c.error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
            ],
          ],
        ),
      ),
    );
  }
}
