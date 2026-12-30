import { useState } from "react";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission } from "../auth/access";
import { PageHeader } from "../../shared/components/ui";
import "../emergency/emergency.css";
import "../ipd/ipd.css";
import BookPanel from "./BookPanel";
import ListPanel from "./ListPanel";
import RecallPanel from "./RecallPanel";
import SetupPanel from "./SetupPanel";
import "./theatre.css";

type Tab = "list" | "book" | "recall" | "setup";

export default function TheatrePage() {
  const { user } = useAuth();
  const tabs = ([["list", "Operation list", "read"], ["book", "Book", "book"], ["recall", "Implant recall", "recall"], ["setup", "Setup", "configure"]] as [Tab, string, string][])
    .filter(([, , action]) => hasPermission(user, `ot.${action}`));
  const [tab, setTab] = useState<Tab>(tabs[0]?.[0] ?? "list");
  return <div className="page-stack">
    <PageHeader eyebrow="Patient care" title="Operating theatre" description="Bookings, safety checklists, anaesthesia, implants and recovery." />
    {tabs.length > 1 && <div className="tabs er-tabs" role="tablist" aria-label="Theatre sections">
      {tabs.map(([key, label]) => <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => setTab(key)}>{label}</button>)}
    </div>}
    {tab === "list" && <ListPanel />}
    {tab === "book" && <BookPanel />}
    {tab === "recall" && <RecallPanel />}
    {tab === "setup" && <SetupPanel />}
  </div>;
}
