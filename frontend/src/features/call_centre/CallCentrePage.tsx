import { useState } from "react";
import { PageHeader } from "../../shared/components/ui";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission, isModuleEnabled } from "../auth/access";
import "../emergency/emergency.css";
import "../ipd/ipd.css";
import DoctorTimesPanel from "./DoctorTimesPanel";
import EnquiriesPanel from "./EnquiriesPanel";
import EnquiryPanel from "./EnquiryPanel";
import LogCallPanel from "./LogCallPanel";
import "./call-centre.css";

type Tab = "callbacks" | "log" | "doctors" | "all";

export default function CallCentrePage() {
  const { user } = useAuth();
  const canWrite = hasPermission(user, "call_centre.write");
  const tabs: [Tab, string][] = [
    ["callbacks", "Call backs"],
    ...(canWrite ? [["log", "Log a call"] as [Tab, string]] : []),
    ...(isModuleEnabled(user, "appointments") ? [["doctors", "Doctor times"] as [Tab, string]] : []),
    ["all", "All calls"],
  ];
  const [tab, setTab] = useState<Tab>("callbacks");
  const [opened, setOpened] = useState("");
  const show = (next: Tab) => { setTab(next); setOpened(""); };
  return <div className="page-stack">
    <PageHeader eyebrow="Patient access" title="Call centre" description="Write down each call, ring people back on time, and book for them while they wait." />
    <div className="tabs er-tabs" role="tablist" aria-label="Call centre sections">
      {tabs.map(([key, label]) => <button key={key} type="button" role="tab" aria-selected={tab === key}
        className={tab === key ? "on" : ""} onClick={() => show(key)}>{label}</button>)}
    </div>
    {opened ? <EnquiryPanel key={opened} id={opened} canWrite={canWrite} close={() => setOpened("")} />
      : tab === "log" ? <LogCallPanel open={setOpened} />
        : tab === "doctors" ? <DoctorTimesPanel />
          : <EnquiriesPanel key={tab} openOnly={tab === "callbacks"} open={setOpened} />}
  </div>;
}
