import 'bs_calendar_data.dart';

class BsDate {
  const BsDate({required this.year, required this.month, required this.day});

  final int year;
  final int month;
  final int day;

  String toIso() =>
      '${year.toString().padLeft(4, '0')}-${month.toString().padLeft(2, '0')}-${day.toString().padLeft(2, '0')}';

  @override
  bool operator ==(Object other) =>
      identical(this, other) ||
      other is BsDate && year == other.year && month == other.month && day == other.day;

  @override
  int get hashCode => Object.hash(year, month, day);

  @override
  String toString() => toIso();
}

const List<String> bsMonthsEn = [
  'Baisakh',
  'Jestha',
  'Ashadh',
  'Shrawan',
  'Bhadra',
  'Ashwin',
  'Kartik',
  'Mangsir',
  'Poush',
  'Magh',
  'Falgun',
  'Chaitra',
];

const List<String> bsMonthsNe = [
  'बैशाख',
  'जेठ',
  'असार',
  'साउन',
  'भदौ',
  'असोज',
  'कात्तिक',
  'मंसिर',
  'पुष',
  'माघ',
  'फागुन',
  'चैत्र',
];

const List<String> _nepaliDigits = ['०', '१', '२', '३', '४', '५', '६', '७', '८', '९'];
final DateTime _anchorAdUtc = DateTime.utc(1918, 4, 13);

String toNepaliDigits(String text) {
  final buffer = StringBuffer();
  for (final codeUnit in text.codeUnits) {
    if (codeUnit >= 48 && codeUnit <= 57) {
      buffer.write(_nepaliDigits[codeUnit - 48]);
    } else {
      buffer.writeCharCode(codeUnit);
    }
  }
  return buffer.toString();
}

int daysInBsMonth(int year, int month) {
  final row = bsMonthDays[year];
  if (row == null || month < 1 || month > 12) return 0;
  return row[month - 1];
}

BsDate? adToBs(DateTime adDate) {
  final utc = DateTime.utc(adDate.year, adDate.month, adDate.day);
  var remaining = utc.difference(_anchorAdUtc).inDays;
  if (remaining < 0) return null;

  for (var year = bsMinYear; year <= bsMaxYear; year++) {
    final months = bsMonthDays[year]!;
    final yearDays = months.fold<int>(0, (sum, item) => sum + item);
    if (remaining >= yearDays) {
      remaining -= yearDays;
      continue;
    }
    for (var month = 1; month <= 12; month++) {
      final mDays = months[month - 1];
      if (remaining < mDays) {
        return BsDate(year: year, month: month, day: remaining + 1);
      }
      remaining -= mDays;
    }
  }
  return null;
}

BsDate? adIsoToBs(String adIso) {
  final parsed = DateTime.tryParse(adIso.trim());
  if (parsed == null) return null;
  return adToBs(parsed);
}

DateTime? bsToAd(int year, int month, int day) {
  final dim = daysInBsMonth(year, month);
  if (year < bsMinYear || year > bsMaxYear || dim == 0 || day < 1 || day > dim) {
    return null;
  }
  var offset = 0;
  for (var y = bsMinYear; y < year; y++) {
    for (final d in bsMonthDays[y]!) {
      offset += d;
    }
  }
  final months = bsMonthDays[year]!;
  for (var m = 1; m < month; m++) {
    offset += months[m - 1];
  }
  offset += day - 1;
  return _anchorAdUtc.add(Duration(days: offset));
}

String formatBsFromIso(String adIso, {bool nepali = false}) {
  final bs = adIsoToBs(adIso);
  if (bs == null) return adIso;
  if (nepali) {
    final base = toNepaliDigits(bs.toIso());
    return '$base बि.सं. (${toNepaliDigits('${bs.day}')} ${bsMonthsNe[bs.month - 1]})';
  }
  return '${bs.toIso()} BS (${bs.day} ${bsMonthsEn[bs.month - 1]})';
}

/// A server date and time, in the phone's own time zone.
String formatWhen(Object? iso, {bool nepali = false}) {
  final at = DateTime.tryParse((iso ?? '').toString())?.toLocal();
  if (at == null) return (iso ?? '').toString();
  String two(int n) => n.toString().padLeft(2, '0');
  final clock = '${two(at.hour)}:${two(at.minute)}';
  final day = formatBsFromIso('${at.year}-${two(at.month)}-${two(at.day)}', nepali: nepali);
  return '$day, ${nepali ? toNepaliDigits(clock) : clock}';
}
