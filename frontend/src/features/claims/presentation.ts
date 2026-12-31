import { amount, paisa } from "../billing/presentation";
import type { InsuranceClaim } from "./api";

export function claimSplit(grossInput: string, copayPercentInput: string): { gross: string; copay: string; claimed: string } | null {
  const grossPaisa = paisa(grossInput);
  const pct = Number(copayPercentInput);
  if (grossPaisa === null || !Number.isFinite(pct) || pct < 0 || pct > 100) return null;
  const copayPaisa = Math.round((grossPaisa * pct) / 100);
  const claimedPaisa = grossPaisa - copayPaisa;
  return { gross: amount(grossPaisa), copay: amount(copayPaisa), claimed: amount(claimedPaisa) };
}

export function missingRequiredDocs(required: string[], attachedTypes: string[]): string[] {
  const have = new Set(attachedTypes.map((t) => t.trim()));
  return required.filter((doc) => doc.trim() && !have.has(doc.trim()));
}

export function claimStatusTone(status: InsuranceClaim["status"]): "neutral" | "success" | "warning" | "info" {
  if (status === "approved" || status === "settled") return "success";
  if (status === "rejected" || status === "partially_approved") return "warning";
  if (status === "submitted" || status === "appealed") return "info";
  return "neutral";
}

export function remittanceNet(settled: string, disallowed: string, tds: string): string | null {
  const s = paisa(settled);
  const d = paisa(disallowed || "0");
  const t = paisa(tds || "0");
  if (s === null || d === null || t === null || s <= 0 || d < 0 || t < 0 || d + t > s) return null;
  return amount(s - d - t);
}
