import { amount, paisa } from "../billing/presentation";

export type DraftJournalLine = { account_id: string; debit: string; credit: string };

export function journalBalanced(lines: DraftJournalLine[]): { ok: boolean; debit: string; credit: string; reason: string } {
  if (lines.length < 2) return { ok: false, debit: "0.00", credit: "0.00", reason: "At least two lines are required." };
  let totalDebit = 0;
  let totalCredit = 0;
  for (const line of lines) {
    if (!line.account_id) return { ok: false, debit: "0.00", credit: "0.00", reason: "Choose an account for every line." };
    const d = paisa(line.debit || "0");
    const c = paisa(line.credit || "0");
    if (d === null || c === null || d < 0 || c < 0 || (d > 0 && c > 0) || (d === 0 && c === 0)) {
      return { ok: false, debit: amount(totalDebit), credit: amount(totalCredit), reason: "Each line needs either a positive debit or a positive credit." };
    }
    totalDebit += d;
    totalCredit += c;
  }
  if (totalDebit <= 0 || totalDebit !== totalCredit) {
    return { ok: false, debit: amount(totalDebit), credit: amount(totalCredit), reason: "Debits must equal credits." };
  }
  return { ok: true, debit: amount(totalDebit), credit: amount(totalCredit), reason: "" };
}

export function doctorShareNet(base: string, sharePercent: string, tdsPercent: string): { share: string; tds: string; net: string } | null {
  const b = paisa(base);
  const sp = Number(sharePercent);
  const tp = Number(tdsPercent);
  if (b === null || !Number.isFinite(sp) || !Number.isFinite(tp) || sp < 0 || sp > 100 || tp < 0 || tp > 100) return null;
  const share = Math.round((b * sp) / 100);
  const tds = Math.round((share * tp) / 100);
  return { share: amount(share), tds: amount(tds), net: amount(share - tds) };
}

export function glRowsToCsv(rows: Record<string, string>[]): string {
  const headers = ["journal_number", "entry_date", "period", "status", "entry_description", "account_code", "account_name", "line_description", "debit", "credit"];
  const esc = (v: unknown) => {
    const s = String(v ?? "");
    return /[",\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
  };
  return [headers.join(","), ...rows.map((r) => headers.map((h) => esc(r[h])).join(","))].join("\n");
}
