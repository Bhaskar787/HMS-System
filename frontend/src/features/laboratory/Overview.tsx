import { Link } from "react-router-dom";
import { Card } from "../../shared/components/ui";
import { useAuth } from "../auth/AuthProvider";
import { labGrant, visibleLabSections } from "../auth/access";
import { LoadState, useLab } from "./components";
import type { LabPage, LabRow } from "./api";

function Metric({ title, path }: { title: string; path: string | null }) {
  const state = useLab<LabPage<LabRow>>(path);
  return <Card><h2>{title}</h2>{path ? <LoadState state={state}>{page => <p className="lab-count">{page.count}</p>}</LoadState>
    : <p className="lab-muted">Select an operational department.</p>}</Card>;
}

export default function Overview() {
  const { user, department } = useAuth();
  const entries = {
    catalogue: "catalogue/?scope=current",
    orders: `orders/?scope=${labGrant(user, "clinical_read") ? "clinical" : "worklist"}`,
    collection: "collection/?",
    receiving: "receiving/?",
    worklist: "worklists/?",
    review: "review-worklist/?",
    analyzer: "analyzers/inbox/?",
    devices: "instruments/?",
    critical: `critical-notifications/?audience=${labGrant(user, "critical_notify") ? "laboratory" : "recipient"}`,
    reports: labGrant(user, "report_internal_read") ? "reports/?" : null,
  };
  return <div className="lab-grid">{visibleLabSections(user).map(section => {
    const path = entries[section.key];
    return <div key={section.key} className="lab-metric">
      {(path || section.key !== "reports") && <Metric title={section.title}
        path={path && (department || section.key === "catalogue") ? path + (path.endsWith("?") ? "" : "&") + "page_size=1" : null} />}
      <Link to={`/laboratory/${section.key}`}>Open {section.title.toLowerCase()}</Link>
    </div>;
  })}</div>;
}
