import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Badge, Card, PageHeader } from "../../shared/components/ui";
import { useAuth } from "../auth/AuthProvider";
import { hasPermission, labGrant } from "../auth/access";
import "../emergency/emergency.css";
import "../ipd/ipd.css";
import AntibiogramPanel from "./AntibiogramPanel";
import ItemPanel from "./ItemPanel";
import ListsPanel from "./ListsPanel";
import WorkPanel from "./WorkPanel";
import "./microbiology.css";

type Tab = "work" | "antibiogram" | "lists";

export default function MicrobiologyPage() {
  const { user, department } = useAuth();
  const [params, setParams] = useSearchParams();
  const can = (action: string) => hasPermission(user, `microbiology.${action}`);
  const bench = (can("write") || can("approve")) && labGrant(user, "worklist_read");
  const tabs: [Tab, string][] = [
    ...(bench ? [["work", "Worklist"] as [Tab, string]] : []),
    ...(can("antibiogram") ? [["antibiogram", "Antibiogram"] as [Tab, string]] : []),
    ...(can("configure") ? [["lists", "Organisms & antibiotics"] as [Tab, string]] : []),
  ];
  const [tab, setTab] = useState<Tab>(tabs[0]?.[0] ?? "antibiogram");
  const item = params.get("item") ?? "";
  const open = (id: string) => setParams(id ? { item: id } : {});

  return <div className="page-stack">
    <PageHeader eyebrow="Laboratory" title="Microbiology & histopathology"
      description="Enter cultures and tissue reports. Orders, specimens, review and release stay in the laboratory."
      actions={<Badge tone="warning">Synthetic only</Badge>} />
    {tabs.length > 1 && <div className="tabs er-tabs" role="tablist" aria-label="Microbiology sections">
      {tabs.map(([key, label]) => <button key={key} type="button" role="tab" aria-selected={tab === key}
        className={tab === key ? "on" : ""} onClick={() => setTab(key)}>{label}</button>)}
    </div>}
    {tab === "work" && bench && (!department
      ? <Card className="er-stack"><h2>Choose the laboratory department</h2><p>Use the department menu at the top of the page.</p></Card>
      : item ? <ItemPanel key={item} id={item} close={() => open("")} /> : <WorkPanel open={open} />)}
    {tab === "antibiogram" && can("antibiogram") && <AntibiogramPanel />}
    {tab === "lists" && <ListsPanel />}
  </div>;
}
