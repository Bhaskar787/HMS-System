import 'package:flutter/material.dart';

import 'features/admin/hospital_admin_shell.dart';
import 'features/auth/auth_controller.dart';
import 'features/auth/sign_in_screen.dart';
import 'features/clinical/clinical_rounds_shell.dart';
import 'features/patient/patient_portal_shell.dart';

void main() {
  runApp(const HmsMobileApp());
}

class HmsMobileApp extends StatefulWidget {
  const HmsMobileApp({super.key, this.authController});
  final AuthController? authController;

  @override
  State<HmsMobileApp> createState() => _HmsMobileAppState();
}

class _HmsMobileAppState extends State<HmsMobileApp> {
  late final AuthController _auth;

  @override
  void initState() {
    super.initState();
    _auth = widget.authController ?? AuthController();
    _auth.addListener(_onAuthChanged);
  }

  @override
  void dispose() {
    _auth.removeListener(_onAuthChanged);
    if (widget.authController == null) {
      _auth.dispose();
    }
    super.dispose();
  }

  void _onAuthChanged() {
    if (mounted) setState(() {});
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'HMS Mobile',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        colorSchemeSeed: const Color(0xFF0F766E),
        useMaterial3: true,
      ),
      home: !_auth.signedIn
          ? SignInScreen(controller: _auth)
          : switch (_auth.audience) {
              AudienceMode.patient => PatientPortalShell(auth: _auth),
              AudienceMode.staff => ClinicalRoundsShell(auth: _auth),
              AudienceMode.admin => HospitalAdminShell(auth: _auth),
            },
    );
  }
}
