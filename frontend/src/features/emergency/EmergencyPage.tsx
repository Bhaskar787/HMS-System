import { useState } from "react";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import { PageHeader } from "../../shared/components/ui";
import BedsPanel from "./BedsPanel";
import BoardPanel from "./BoardPanel";
import ClosedPanel from "./ClosedPanel";
import RegisterPanel from "./RegisterPanel";
import SettingsPanel from "./SettingsPanel";
import "./emergency.css";

type Tab = "board" | "register" | "beds" | "closed" | "setup";

export default function EmergencyPage() {
  const { user } = useAuth();
  const can = (action: string) => hasPermission(user, `emergency.${action}`);
  const tabs: [Tab, string][] = [
    ...(can("read") ? [["board", "Live board"] as [Tab, string]] : []),
    ...(can("register") ? [["register", "Register arrival"] as [Tab, string]] : []),
    ...(can("read") ? [["beds", "Beds"], ["closed", "Past visits"]] as [Tab, string][] : []),
    ...(can("configure") ? [["setup", "Setup"] as [Tab, string]] : []),
  ];
  const [tab, setTab] = useState<Tab>(tabs[0]?.[0] ?? "board");

  return <div className="page-stack">
    <PageHeader eyebrow="Patient care" title="Emergency" description="Register arrivals, triage, and follow every patient until they leave the ER." />
    {tabs.length > 1 && <div className="tabs er-tabs" role="tablist" aria-label="Emergency sections">
      {tabs.map(([key, label]) => <button key={key} type="button" role="tab" aria-selected={tab === key}
        className={tab === key ? "on" : ""} onClick={() => setTab(key)}>{label}</button>)}
    </div>}
    {tab === "board" && <BoardPanel />}
    {tab === "register" && <RegisterPanel />}
    {tab === "beds" && <BedsPanel canConfigure={can("configure")} />}
    {tab === "closed" && <ClosedPanel canCancel={can("write") && Boolean(user?.roles.some((role) => role.role === "Doctor"))} />}
    {tab === "setup" && <><SettingsPanel /><BedsPanel canConfigure /></>}
  </div>;
}
