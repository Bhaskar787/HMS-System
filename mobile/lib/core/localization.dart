import 'nepali.dart';

enum AppLocale { en, ne }

/// The language on screen. Changed only by AuthController, which then redraws the app.
AppLocale appLocale = AppLocale.en;

/// The app's own text in the chosen language. Names, amounts and other data go in through [values],
/// for `{name}` in the text, and are never translated.
String tr(String english, [Map<String, Object?> values = const {}]) {
  final text = appLocale == AppLocale.ne ? nepaliText[english] ?? english : english;
  return text.replaceAllMapped(
    RegExp(r'\{(\w+)\}'),
    (m) => values.containsKey(m[1]) ? '${values[m[1]]}' : m[0]!,
  );
}

/// A status or choice as the server writes it, such as `in_consultation`.
String trStatus(Object? value) {
  final words = (value ?? '').toString().replaceAll('_', ' ').trim();
  if (words.isEmpty) return '';
  if (appLocale == AppLocale.ne) return nepaliStatus[words.toLowerCase()] ?? words;
  return words[0].toUpperCase() + words.substring(1);
}

class AppStrings {
  const AppStrings._();

  static const Map<String, Map<AppLocale, String>> _values = {
    'appTitle': {AppLocale.en: 'HMS Mobile', AppLocale.ne: 'अस्पताल मोबाइल'},
    'appSubtitle': {
      AppLocale.en: 'Patient Portal, Doctor & Nurse Rounds, and Hospital Admin',
      AppLocale.ne: 'बिरामी पोर्टल, डाक्टर/नर्स राउन्ड र अस्पताल प्रशासन',
    },
    'patientPortal': {AppLocale.en: 'Patient', AppLocale.ne: 'बिरामी'},
    'clinicalRounds': {AppLocale.en: 'Doctor / Nurse', AppLocale.ne: 'डाक्टर / नर्स'},
    'hospitalAdmin': {AppLocale.en: 'Hospital Admin', AppLocale.ne: 'अस्पताल प्रशासन'},
    'executiveSummary': {AppLocale.en: 'Summary', AppLocale.ne: 'सारांश'},
    'approvals': {AppLocale.en: 'Approvals', AppLocale.ne: 'स्वीकृति'},
    'modules': {AppLocale.en: 'Modules', AppLocale.ne: 'मोड्युल'},
    'approve': {AppLocale.en: 'Approve', AppLocale.ne: 'स्वीकृत गर्नुहोस्'},
    'reject': {AppLocale.en: 'Reject', AppLocale.ne: 'अस्वीकार गर्नुहोस्'},
    'baseUrl': {AppLocale.en: 'Server URL', AppLocale.ne: 'सर्भर URL'},
    'facilityCode': {AppLocale.en: 'Facility', AppLocale.ne: 'शाखा'},
    'phone': {AppLocale.en: 'Mobile Number', AppLocale.ne: 'मोबाइल नम्बर'},
    'password': {AppLocale.en: 'Password', AppLocale.ne: 'पासवर्ड'},
    'username': {AppLocale.en: 'Staff Username', AppLocale.ne: 'कर्मचारी प्रयोगकर्ता नाम'},
    'otpCode': {AppLocale.en: '6-digit Verification OTP', AppLocale.ne: '६ अंकको OTP कोड'},
    'signIn': {AppLocale.en: 'Sign In', AppLocale.ne: 'लगइन गर्नुहोस्'},
    'sendOtp': {AppLocale.en: 'Send OTP', AppLocale.ne: 'OTP पठाउनुहोस्'},
    'verifyOtp': {AppLocale.en: 'Verify OTP', AppLocale.ne: 'OTP प्रमाणित गर्नुहोस्'},
    'changeNumber': {AppLocale.en: 'Change Number', AppLocale.ne: 'नम्बर बदल्नुहोस्'},
    'signOut': {AppLocale.en: 'Sign Out', AppLocale.ne: 'बाहिर निस्कनुहोस्'},
    'overview': {AppLocale.en: 'Overview', AppLocale.ne: 'सारांश'},
    'appointments': {AppLocale.en: 'Visits', AppLocale.ne: 'भेटघाट'},
    'billing': {AppLocale.en: 'Billing', AppLocale.ne: 'बिल'},
    'records': {AppLocale.en: 'Reports', AppLocale.ne: 'रिपोर्ट'},
    'opdQueue': {AppLocale.en: 'OPD Queue', AppLocale.ne: 'OPD पालो'},
    'wardBeds': {AppLocale.en: 'Ward Rounds', AppLocale.ne: 'वार्ड राउन्ड'},
    'nursingMar': {AppLocale.en: 'MAR', AppLocale.ne: 'MAR'},
    'callNext': {AppLocale.en: 'Call Next Patient', AppLocale.ne: 'अर्को बिरामी बोलाउनुहोस्'},
    'createShareLink': {AppLocale.en: 'Create 24h Share Link', AppLocale.ne: '२४ घण्टे सेयर लिङ्क बनाउनुहोस्'},
    'recordVitals': {AppLocale.en: 'Record Vitals', AppLocale.ne: 'भाइटल्स राख्नुहोस्'},
    'giveDose': {AppLocale.en: 'Give Dose', AppLocale.ne: 'औषधि दिनुहोस्'},
  };

  static String get(AppLocale locale, String key) {
    return _values[key]?[locale] ?? _values[key]?[AppLocale.en] ?? key;
  }
}
