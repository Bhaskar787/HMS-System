import { Suspense } from "react";
import { Navigate, NavLink, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { Badge, Card, LoadingState, PageHeader } from "../../shared/components/ui";
import { visibleLabSections } from "../auth/access";
import "./laboratory.css";

export default function Workspace() {
  const { user, department } = useAuth();
  const section = useLocation().pathname.split("/")[2];
  const allowed = visibleLabSections(user);
  if (!allowed.length || (section && !allowed.some(item => item.key === section))) return <Navigate to="/unauthorized" replace />;
  return <div className="lab-workspace">
    <PageHeader title="Laboratory" description={`${user?.facility} · ${department ?? "Facility-wide context"}`}
      actions={<Badge tone="warning">Synthetic only</Badge>} />
    <nav className="lab-tabs" aria-label="Laboratory workspace">
      <NavLink end to="/laboratory">Overview</NavLink>
      {allowed.map(item => <NavLink key={item.key} to={`/laboratory/${item.key}`}>{item.title}</NavLink>)}
    </nav>
    {(!department && section && section !== "catalogue")
      ? <Card><h2>Select an operational department</h2><p>Use the department selector in the Carepoint toolbar.</p></Card>
      : <Suspense fallback={<LoadingState label="Loading laboratory workspace…" />}><Outlet /></Suspense>}
  </div>;
}
