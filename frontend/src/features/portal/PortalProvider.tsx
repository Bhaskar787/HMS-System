/* eslint-disable react-refresh/only-export-components */
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { ApiError } from "../../shared/api/session";
import { revokePortalSession, hasPortalSession, portalSession, portalMe, portalCapabilities, savePortalTokens, type PatientAccount, type PortalTokens, type PortalCapabilities } from "./api";

type PortalAuth = {
  capabilities: PortalCapabilities | null; patient: PatientAccount | null;
  status: "initializing" | "authenticated" | "anonymous" | "expired" | "restricted"; loading: boolean;
  accept: (tokens: PortalTokens) => void; signOut: () => Promise<void>; reload: () => Promise<void>;
};
const Context = createContext<PortalAuth | null>(null);
const unavailable: PortalCapabilities = { portal_available: false, registration_available: false,
  appointments_available: false, online_confirmation_available: false, booking_available: false, lab_reports_available: false };

export function PortalProvider({ children }: { children: ReactNode }) {
  const [capabilities, setCapabilities] = useState<PortalCapabilities | null>(null);
  const [patient, setPatient] = useState<PatientAccount | null>(null);
  const [status, setStatus] = useState<PortalAuth["status"]>(() => hasPortalSession() ? "initializing" : "anonymous");
  useEffect(() => {
    let active = true;
    let sequence = 0;
    const refresh = () => {
      const id = ++sequence;
      void portalCapabilities().then(value => { if (active && id === sequence) setCapabilities(value); })
        .catch(() => { if (active && id === sequence) setCapabilities(unavailable); });
    };
    refresh();
    window.addEventListener("hms:portal-capabilities-changed", refresh);
    window.addEventListener("focus", refresh);
    return () => { active = false; window.removeEventListener("hms:portal-capabilities-changed", refresh); window.removeEventListener("focus", refresh); };
  }, []);
  const reload = useCallback(async () => {
    if (!hasPortalSession()) { setPatient(null); setStatus("anonymous"); return; }
    const version = portalSession.version();
    try {
      const account = await portalMe();
      if (version === portalSession.version()) { setPatient(account); setStatus("authenticated"); }
    } catch (error) {
      if (version === portalSession.version()) {
        setPatient(null);
        if ((error instanceof ApiError && (error.status === 403 || error.status >= 500)) ||
            (error instanceof Error && error.message.startsWith("Cannot reach"))) {
          setStatus("restricted");
        } else {
          void revokePortalSession().catch(() => undefined);
          setStatus("expired");
        }
      }
    }
  }, []);
  useEffect(() => {
    let active = true;
    // Defer the initial request so StrictMode's discarded effect does no work.
    if (hasPortalSession()) void Promise.resolve().then(() => { if (active) return reload(); });
    return () => { active = false; };
  }, [reload]);
  const accept = useCallback((tokens: PortalTokens) => {
    savePortalTokens(tokens); setPatient(tokens.account); setStatus("authenticated");
  }, []);
  useEffect(() => {
    const expire = () => { setPatient(null); setStatus("expired"); };
    window.addEventListener("hms:portal-session-expired", expire);
    return () => window.removeEventListener("hms:portal-session-expired", expire);
  }, []);
  const signOut = useCallback(() => {
    const result = revokePortalSession();
    setPatient(null); setStatus("anonymous");
    return result;
  }, []);
  const value = useMemo(() => ({ capabilities, patient, status, loading: status === "initializing", accept, signOut, reload }),
    [capabilities, patient, status, accept, signOut, reload]);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}
export function usePortalAuth() {
  const value = useContext(Context);
  if (!value) throw new Error("usePortalAuth must be used within PortalProvider");
  return value;
}
