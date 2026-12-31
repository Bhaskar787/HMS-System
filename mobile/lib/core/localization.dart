enum AppLocale { en, ne }

class AppStrings {
  const AppStrings._();

  static const Map<String, Map<AppLocale, String>> _values = {
    'appTitle': {AppLocale.en: 'HMS Mobile', AppLocale.ne: 'अस्पताल मोबाइल'},
    'patientPortal': {AppLocale.en: 'Patient', AppLocale.ne: 'बिरामी'},
    'clinicalRounds': {AppLocale.en: 'Doctor / Nurse', AppLocale.ne: 'डाक्टर / नर्स'},
    'hospitalAdmin': {AppLocale.en: 'Hospital Admin', AppLocale.ne: 'अस्पताल प्रशासन'},
    'executiveSummary': {AppLocale.en: 'Summary', AppLocale.ne: 'सारांश'},
    'approvals': {AppLocale.en: 'Approvals', AppLocale.ne: 'स्वीकृति'},
    'modules': {AppLocale.en: 'Modules & Ops', AppLocale.ne: 'मोड्युल र अप्स'},
    'approve': {AppLocale.en: 'Approve', AppLocale.ne: 'स्वीकृत गर्नुहोस्'},
    'reject': {AppLocale.en: 'Reject', AppLocale.ne: 'अस्वीकार गर्नुहोस्'},
    'baseUrl': {AppLocale.en: 'Server Base URL', AppLocale.ne: 'सर्भर URL'},
    'facilityCode': {AppLocale.en: 'Facility Code', AppLocale.ne: 'शाखा कोड'},
    'phone': {AppLocale.en: 'Mobile Number', AppLocale.ne: 'मोबाइल नम्बर'},
    'password': {AppLocale.en: 'Password', AppLocale.ne: 'पासवर्ड'},
    'username': {AppLocale.en: 'Staff Username', AppLocale.ne: 'कर्मचारी प्रयोगकर्ता नाम'},
    'otpCode': {AppLocale.en: 'Verification OTP', AppLocale.ne: 'OTP कोड'},
    'signIn': {AppLocale.en: 'Sign In', AppLocale.ne: 'लगइन गर्नुहोस्'},
    'verifyOtp': {AppLocale.en: 'Verify OTP', AppLocale.ne: 'OTP प्रमाणित गर्नुहोस्'},
    'signOut': {AppLocale.en: 'Sign Out', AppLocale.ne: 'बाहिर निस्कनुहोस्'},
    'overview': {AppLocale.en: 'Overview', AppLocale.ne: 'सारांश'},
    'appointments': {AppLocale.en: 'Visits', AppLocale.ne: 'भेटघाट'},
    'billing': {AppLocale.en: 'Bills & Pay', AppLocale.ne: 'बिल र भुक्तानी'},
    'records': {AppLocale.en: 'Reports & Share', AppLocale.ne: 'रिपोर्ट र सेयर'},
    'opdQueue': {AppLocale.en: 'OPD Queue', AppLocale.ne: 'OPD पालो'},
    'wardBeds': {AppLocale.en: 'Ward Rounds', AppLocale.ne: 'वार्ड राउन्ड'},
    'nursingMar': {AppLocale.en: 'MAR & Vitals', AppLocale.ne: 'MAR र भाइटल्स'},
    'callNext': {AppLocale.en: 'Call Next Patient', AppLocale.ne: 'अर्को बिरामी बोलाउनुहोस्'},
    'createShareLink': {AppLocale.en: 'Create 24h Share Link', AppLocale.ne: '२४ घण्टे सेयर लिङ्क बनाउनुहोस्'},
    'recordVitals': {AppLocale.en: 'Record Vitals', AppLocale.ne: 'भाइटल्स राख्नुहोस्'},
    'giveDose': {AppLocale.en: 'Give Dose', AppLocale.ne: 'औषधि दिनुहोस्'},
  };

  static String get(AppLocale locale, String key) {
    return _values[key]?[locale] ?? _values[key]?[AppLocale.en] ?? key;
  }
}
