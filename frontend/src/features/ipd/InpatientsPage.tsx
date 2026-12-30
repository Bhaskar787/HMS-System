import { useState } from "react";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import { PageHeader } from "../../shared/components/ui";
import AdmitPanel from "./AdmitPanel";
import AdmittedPanel from "./AdmittedPanel";
import BedBoardPanel from "./BedBoardPanel";
import LeavingPanel from "./LeavingPanel";
import SetupPanel from "./SetupPanel";
import "../emergency/emergency.css";
import "./ipd.css";

type Tab = "board" | "patients" | "admit" | "leaving" | "setup";

export default function InpatientsPage() {
  const { user } = useAuth();
  const can = (action: string) => hasPermission(user, `ipd.${action}`);
  const reads = can("read") || can("admit");
  const tabs: [Tab, string][] = [
    ...(reads || can("configure") ? [["board", "Bed board"] as [Tab, string]] : []),
    ...(reads ? [["patients", "Patients"] as [Tab, string]] : []),
    ...(can("admit") ? [["admit", "Admit"] as [Tab, string]] : []),
    ...(can("clear_settlement") || can("gate_pass") || can("read") ? [["leaving", "Clearance and gate pass"] as [Tab, string]] : []),
    ...(can("configure") ? [["setup", "Setup"] as [Tab, string]] : []),
  ];
  const [tab, setTab] = useState<Tab>(tabs[0]?.[0] ?? "board");
  return <div className="page-stack">
    <PageHeader eyebrow="Patient care" title="Inpatients" description="Beds, admissions, transfers and discharge." />
    {tabs.length > 1 && <div className="tabs er-tabs" role="tablist" aria-label="Inpatient sections">
      {tabs.map(([key, label]) => <button key={key} type="button" role="tab" aria-selected={tab === key}
        className={tab === key ? "on" : ""} onClick={() => setTab(key)}>{label}</button>)}
    </div>}
    {tab === "board" && <BedBoardPanel />}
    {tab === "patients" && <AdmittedPanel />}
    {tab === "admit" && <AdmitPanel />}
    {tab === "leaving" && <LeavingPanel />}
    {tab === "setup" && <SetupPanel />}
  </div>;
}
