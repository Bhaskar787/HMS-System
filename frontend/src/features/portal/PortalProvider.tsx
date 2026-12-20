/* eslint-disable react-refresh/only-export-components */
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { clearPortalTokens, hasPortalSession, portalMe, savePortalTokens, type PatientAccount, type PortalTokens } from "./api";

type PortalAuth = { patient: PatientAccount | null; loading: boolean; accept: (tokens: PortalTokens) => void; signOut: () => void; reload: () => Promise<void> };
const Context = createContext<PortalAuth | null>(null);

export function PortalProvider({ children }: { children: ReactNode }) {
  const [patient, setPatient] = useState<PatientAccount | null>(null);
  const [loading, setLoading] = useState(() => hasPortalSession());
  const reload = useCallback(async () => {
    if (!hasPortalSession()) { setPatient(null); setLoading(false); return; }
    setLoading(true);
    try { setPatient(await portalMe()); }
    catch { clearPortalTokens(); setPatient(null); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => {
    if (!hasPortalSession()) return;
    let active = true;
    portalMe()
      .then(account => { if (active) setPatient(account); })
      .catch(() => { if (active) { clearPortalTokens(); setPatient(null); } })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);
  const accept = useCallback((tokens: PortalTokens) => { savePortalTokens(tokens); setPatient(tokens.account); }, []);
  const signOut = useCallback(() => { clearPortalTokens(); setPatient(null); }, []);
  const value = useMemo(() => ({ patient, loading, accept, signOut, reload }), [patient, loading, accept, signOut, reload]);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export function usePortalAuth() {
  const value = useContext(Context);
  if (!value) throw new Error("usePortalAuth must be used within PortalProvider");
  return value;
}
