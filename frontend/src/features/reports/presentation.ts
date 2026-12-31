import type { HmisExport } from "./api";

export function occupancyPercent(occupied: number, total: number): string {
  if (total <= 0) return "0%";
  return `${Math.round((occupied / total) * 100)}%`;
}

export function hmisExportToCsv(exp: HmisExport): string {
  const esc = (v: unknown) => {
    const s = String(v ?? "");
    return /[",\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
  };
  const lines = [["export_number", "period", "org_unit", "data_set", "data_element", "category_option_combo", "value"].join(",")];
  const values = exp.payload_json.dataValues ?? [];
  if (values.length > 0) {
    for (const item of values) {
      lines.push([exp.export_number, exp.period, exp.org_unit_code, exp.data_set_code, item.dataElement, item.categoryOptionCombo ?? "", item.value].map(esc).join(","));
    }
  } else {
    for (const [k, v] of Object.entries(exp.counts_json)) {
      lines.push([exp.export_number, exp.period, exp.org_unit_code, exp.data_set_code, k, "", v].map(esc).join(","));
    }
  }
  return lines.join("\n");
}

export function triggerDownload(filename: string, content: string, mimeType: string): void {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}
