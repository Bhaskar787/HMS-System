/* eslint-disable react-refresh/only-export-components */
import { useEffect, useState } from "react";
import { fetchDepartments, type DepartmentChoice } from "../administration/api";
import { readLab, type CatalogueVersion, type LabPage } from "./api";

type Choice = { id: string; code: string; name?: string; symbol?: string };
export type Entry = Record<string, unknown>;
export type Section = "members" | "parameters" | "specimen_requirements" | "reference_rules";

async function allPages<T>(path: string, signal: AbortSignal): Promise<T[]> {
  const rows: T[] = [];
  for (let page = 1; ; page++) {
    const data = await readLab<LabPage<T>>(`${path}${path.includes("?") ? "&" : "?"}page=${page}`, signal, true);
    rows.push(...data.results);
    if (!data.next) return rows;
  }
}

export function useCatalogueChoices() {
  type Data = { categories: Choice[]; units: Choice[]; tests: CatalogueVersion[]; departments: DepartmentChoice[] };
  const [result, setResult] = useState<{ revision: number; data?: Data; error?: string }>();
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([
      allPages<Choice>("catalogue/categories/", controller.signal),
      allPages<Choice>("catalogue/units/", controller.signal),
      allPages<CatalogueVersion>("catalogue/?scope=history", controller.signal),
      fetchDepartments(),
    ]).then(([categories, units, tests, departments]) => {
      if (!controller.signal.aborted) setResult({ revision, data: { categories, units, tests, departments } });
    }).catch(() => { if (!controller.signal.aborted) setResult({ revision, error: "Could not load catalogue choices. Check your access and retry." }); });
    return () => controller.abort();
  }, [revision]);
  const current = result?.revision === revision ? result : undefined;
  return {
    data: current?.data, error: current?.error, retry: () => setRevision(n => n + 1),
    addCategory: (category: Choice) => setResult(previous => previous?.data && previous.revision === revision
      ? { ...previous, data: { ...previous.data, categories: [...previous.data.categories.filter(c => c.id !== category.id), category] } }
      : previous),
  };
}

const sectionInfo: Record<Section, { title: string; help: string }> = {
  members: { title: "Panel members", help: "Choose published tests included in this panel." },
  parameters: { title: "Result parameters", help: "Define the measurements or values reported by the test." },
  specimen_requirements: { title: "Specimen requirements", help: "Describe the sample and container needed for collection." },
  reference_rules: { title: "Reference and critical limits", help: "Add approved limits and their source for a parameter and specimen." },
};
export const sections: Section[] = ["members", "parameters", "specimen_requirements", "reference_rules"];
export function cleanEntries(entries: object[]): Entry[] {
  return entries.map(entry => Object.fromEntries(Object.entries(entry).filter(([key]) =>
    !["id", "approved_at", "approved_by_id"].includes(key))));
}

export function DefinitionSection({ section, entries, change, choices, parameters, specimens }: {
  section: Section; entries: Entry[]; change: (entries: Entry[]) => void;
  choices: NonNullable<ReturnType<typeof useCatalogueChoices>["data"]>; parameters: Entry[]; specimens: Entry[];
}) {
  function update(index: number, key: string, value: unknown) {
    change(entries.map((entry, i) => {
      if (i !== index) return entry;
      const next = { ...entry, [key]: value };
      if (section === "reference_rules" && key === "parameter_code") {
        next.unit_id = parameters.find(p => p.code === value)?.unit_id ?? null;
      }
      if (section === "reference_rules" && key === "specimen_code") {
        next.method = specimens.find(p => p.code === value)?.method ?? "";
      }
      if (section === "parameters" && key === "value_type") {
        next.precision = value === "decimal" ? 2 : null;
        next.unit_id = null;
        next.allowed_values = [];
      }
      return next;
    }));
  }
  function add() {
    const defaults: Record<Section, Entry> = {
      members: { member_version_id: "", position: Math.max(-1, ...entries.map(entry => Number(entry.position) || 0)) + 1, required: true },
      parameters: { code: "", name: "", position: Math.max(-1, ...entries.map(entry => Number(entry.position) || 0)) + 1, required: true, value_type: "decimal", unit_id: null, precision: 2, allowed_values: [] },
      specimen_requirements: { code: "", specimen_type: "", container_type: "", sharing_group: "", method: "", instructions: "", required: true },
      reference_rules: { parameter_code: "", specimen_code: "", unit_id: null, kind: "reference", method: "", effective_from: "", effective_until: null, lower: null, upper: null, lower_inclusive: true, upper_inclusive: true, coded_values: [], provenance: "" },
    };
    change([...entries, defaults[section]]);
  }
  const info = sectionInfo[section];
  return <section className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
    <div><h3 className="text-base font-semibold text-slate-800">{info.title}</h3><p className="text-sm text-slate-600">{info.help}</p></div>
    {entries.map((entry, index) => {
      const field = (key: string, label: string, placeholder = "", options: { value: string; label: string }[] | undefined = undefined, type = "text", optional = false) => {
        const value = entry[key];
        return <label key={key} className="block text-sm font-medium text-slate-700">{label}
          {options ? <select className="text-input mt-1 w-full" value={String(value ?? "")} onChange={e => update(index, key, e.target.value || (optional ? null : ""))} required={!optional}>
            <option value="">{optional ? "None" : "Select " + label.toLowerCase()}</option>
            {options.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select> : <input className="text-input mt-1 w-full" type={type} placeholder={placeholder}
            min={type === "number" && ["precision", "position"].includes(key) ? 0 : undefined} max={key === "precision" ? 8 : key === "position" ? 10000 : undefined}
            step={type === "number" ? "any" : undefined} required={!optional}
            {...(key === "allowed_values" || key === "coded_values"
              ? { defaultValue: Array.isArray(value) ? value.join(", ") : "" }
              : { value: String(value ?? "") })}
            onChange={e => {
              const v = e.target.value;
              update(index, key, key === "allowed_values" || key === "coded_values" ? v.split(",").map(s => s.trim()).filter(Boolean) :
                type === "number" && key !== "lower" && key !== "upper" ? (v === "" ? null : Number(v)) : v || (optional && !["method", "sharing_group", "instructions"].includes(key) ? null : ""));
            }} />}
        </label>;
      };
      const check = (key: string, label: string) => <label className="flex items-center gap-2 text-sm text-slate-700">
        <input type="checkbox" checked={Boolean(entry[key])} onChange={e => update(index, key, e.target.checked)} />{label}</label>;
      const units = choices.units.map(u => ({ value: u.id, label: `${u.code} · ${u.symbol ?? ""}` }));
      return <div key={index} className="space-y-3 rounded-lg border border-slate-200 bg-white p-3">
        <div className="flex items-center justify-between"><strong>Entry {index + 1}</strong>
          <button type="button" className="text-sm font-semibold text-red-700" onClick={() => change(entries.filter((_, i) => i !== index))}>Remove</button></div>
        <div className="grid gap-3 sm:grid-cols-2">
          {section === "members" && <>
            {field("member_version_id", "Published test", "", choices.tests.filter(t => t.kind === "single").map(t => ({ value: t.id, label: `${t.code} · ${t.name} (v${t.number})` })))}
            {field("position", "Display order", "0", undefined, "number")}{check("required", "Required member")}
          </>}
          {section === "parameters" && <>
            {field("code", "Parameter code", "e.g. GLU")}{field("name", "Parameter name", "e.g. Glucose")}
            {field("position", "Display order", "0", undefined, "number")}
            {field("value_type", "Result type", "", [{ value: "decimal", label: "Numeric" }, { value: "coded", label: "Coded choice" }, { value: "text", label: "Text" }])}
            {entry.value_type === "decimal" && field("unit_id", "Measurement unit", "", units, "text", true)}
            {entry.value_type === "decimal" && field("precision", "Decimal places", "0–8", undefined, "number")}
            {entry.value_type === "coded" && field("allowed_values", "Allowed codes (comma separated)", "e.g. POS, NEG", undefined, "text", true)}
            {check("required", "Required result")}
          </>}
          {section === "specimen_requirements" && <>
            {field("code", "Requirement code", "e.g. SERUM")}{field("specimen_type", "Specimen type code", "e.g. SERUM")}
            {field("container_type", "Container code", "e.g. VIAL")}{field("sharing_group", "Sharing group code", "Optional", undefined, "text", true)}
            {field("method", "Collection method code", "Optional", undefined, "text", true)}
            {field("instructions", "Collection instructions", "Optional guidance", undefined, "text", true)}{check("required", "Required specimen")}
          </>}
          {section === "reference_rules" && <>
            {field("parameter_code", "Parameter", "", parameters.map(p => ({ value: String(p.code), label: `${p.name} · ${p.code}` })))}
            {field("specimen_code", "Specimen requirement", "", specimens.map(p => ({ value: String(p.code), label: String(p.code) })))}
            {field("kind", "Rule type", "", [{ value: "reference", label: "Reference interval" }, { value: "critical", label: "Critical decision limits" }])}
            <p className="text-sm text-slate-600 sm:col-span-2">Unit and method follow the selected parameter and specimen.</p>
            {field("effective_from", "Effective from", "", undefined, "date")}{field("effective_until", "Effective until", "", undefined, "date", true)}
            {field("lower", "Lower limit", "Optional", undefined, "number", true)}{field("upper", "Upper limit", "Optional", undefined, "number", true)}
            {check("lower_inclusive", "Include lower limit")}{check("upper_inclusive", "Include upper limit")}
            {field("coded_values", "Coded values (comma separated)", "Optional", undefined, "text", true)}
            {field("provenance", "Source of limits", "e.g. Approved laboratory protocol")}
          </>}
        </div>
      </div>;
    })}
    <button type="button" className="rounded-lg border border-blue-300 bg-white px-3 py-2 text-sm font-semibold text-blue-700" onClick={add}>Add {section === "members" ? "member" : section === "parameters" ? "parameter" : section === "specimen_requirements" ? "specimen" : "rule"}</button>
  </section>;
}
