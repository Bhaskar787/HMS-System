import { useEffect, useState } from "react";
import { useAuth } from "../features/auth/AuthProvider";
import { fetchFacilities, type FacilityRow } from "../features/administration/api";

export default function DashboardFacilitySelector() {
  const { user, facility, switchFacility } = useAuth();
  const [rows, setRows] = useState<FacilityRow[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const system = Boolean(user?.is_superuser);
  useEffect(() => {
    if (!system) return;
    let active = true;
    void fetchFacilities().then(data => { if (active) setRows(data.filter(row => row.is_active)); })
      .catch(() => { if (active) setError("Facilities could not be loaded."); });
    return () => { active = false; };
  }, [system]);
  if (!system) return null;
  return <div className="dashboard-facility-select">
    <label>Facility<select value={facility} disabled={busy || !rows.length} onChange={event => {
      const next = event.target.value;
      setBusy(true); setError("");
      void switchFacility(next).catch(() => setError("Could not switch facility. Check your operational access.")).finally(() => setBusy(false));
    }}>
      {!rows.some(row => row.code === facility) && <option value={facility}>{facility}</option>}
      {rows.map(row => <option key={row.code} value={row.code}>{row.name} · {row.code}</option>)}
    </select></label>
    {error && <small role="alert">{error}</small>}
  </div>;
}
