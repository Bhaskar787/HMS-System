import { useState } from "react";
import { hasPermission } from "../auth/access";
import { useAuth } from "../auth/AuthProvider";
import { PageHeader } from "../../shared/components/ui";
import { AccountsPanel, ApprovalsPanel, FoliosPanel, InvoicesPanel } from "./lists";
import PricesPanel from "./PricesPanel";
import RulesPanel from "./RulesPanel";
import "../emergency/emergency.css";
import "../ipd/ipd.css";
import "./billing.css";

type Tab = "patients" | "folios" | "invoices" | "approvals" | "prices" | "rules";

export default function BillingPage() {
  const { user } = useAuth();
  const tabs: [Tab, string][] = [
    ["patients", "Patients to bill"], ["folios", "Inpatient bills"], ["invoices", "Invoices"],
    ...(hasPermission(user, "billing.approve") ? [["approvals", "Approvals"] as [Tab, string]] : []),
    ["prices", "Price list"], ...(hasPermission(user, "billing.configure") ? [["rules", "Rules, taxes and payers"] as [Tab, string]] : []),
  ];
  const [tab, setTab] = useState<Tab>("patients");
  return <div className="page-stack">
    <PageHeader eyebrow="Billing" title="Billing" description="Price the work done, issue invoices and follow what is due." />
    <div className="tabs er-tabs" role="tablist" aria-label="Billing sections">
      {tabs.map(([key, label]) => <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => setTab(key)}>{label}</button>)}
    </div>
    {tab === "patients" && <AccountsPanel />}
    {tab === "folios" && <FoliosPanel />}
    {tab === "invoices" && <InvoicesPanel />}
    {tab === "approvals" && <ApprovalsPanel />}
    {tab === "prices" && <PricesPanel canChange={hasPermission(user, "billing.configure")} />}
    {tab === "rules" && <RulesPanel />}
  </div>;
}
