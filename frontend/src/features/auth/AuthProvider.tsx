/* eslint-disable react-refresh/only-export-components */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { fetchMe, getFacility, isLoggedIn, login, logout, setupPassword, setFacility as persistFacility, type Me } from "./api";
import { setStaffDepartment, staffSession } from "../../shared/api/client";
import { ApiError, SessionChangedError } from "../../shared/api/session";
import { switchFacilityContext } from "./facilityContext";
import { authorizationScope } from "./access";

type AuthContextValue = {
  user: Me | null;
  status: "loading" | "authenticated" | "anonymous" | "expired" | "unavailable";
  facility: string;
  switchFacility: (facility: string) => Promise<void>;
  signIn: (username: string, password: string, facility: string) => Promise<string | null>;
  completePasswordSetup: (token: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  reloadUser: () => Promise<Me>;
};
const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<Me | null>(null);
  const [status, setStatus] = useState<AuthContextValue["status"]>(() => isLoggedIn() ? "loading" : "anonymous");
  const [facility, setFacility] = useState(getFacility);
  const facilitySwitchInFlight = useRef(false);
  const scope = useRef("");

  const applyUser = useCallback((profile: Me | null) => {
    const next = authorizationScope(profile);
    if (scope.current !== next) {
      scope.current = next;
      staffSession.resetRequests();
    }
    setStaffDepartment(profile?.staff?.facility === profile?.facility ? profile?.staff?.department ?? null : null);
    setUser(previous => JSON.stringify(previous) === JSON.stringify(profile) ? previous : profile);
  }, []);

  const reloadUser = useCallback(async () => {
    const version = staffSession.version();
    const selectedFacility = getFacility();
    const profile = await fetchMe();
    if (version !== staffSession.version() || selectedFacility !== getFacility()) throw new SessionChangedError();
    if (profile.facility?.toUpperCase() !== selectedFacility.toUpperCase()) {
      throw new Error("This account does not have access to the selected facility.");
    }
    applyUser(profile); setStatus("authenticated"); setFacility(selectedFacility);
    return profile;
  }, [applyUser]);

  useEffect(() => {
    let active = true;
    const version = staffSession.version();
    if (isLoggedIn()) void Promise.resolve().then(async () => {
      if (!active) return;
      try { await reloadUser(); }
      catch (error) {
        if (active && version === staffSession.version()) {
          setUser(null);
          if ((error instanceof ApiError && (error.status === 403 || error.status >= 500)) ||
              (error instanceof Error && error.message.startsWith("Cannot reach"))) {
            setStatus("unavailable");
          } else {
            void logout().catch(() => undefined);
            setStatus("expired");
          }
        }
      }
    });
    return () => { active = false; };
  }, [reloadUser]);
  useEffect(() => {
    const expire = () => { applyUser(null); setStatus("expired"); };
    window.addEventListener("hms:session-expired", expire);
    return () => window.removeEventListener("hms:session-expired", expire);
  }, [applyUser]);

  useEffect(() => {
    if (status !== "authenticated") return;
    let active = true;
    let checking = false;
    const revalidate = async () => {
      if (checking || document.visibilityState === "hidden") return;
      checking = true;
      const version = staffSession.version();
      try { await reloadUser(); }
      catch (error) {
        if (active && version === staffSession.version() && !(error instanceof SessionChangedError) &&
            !(error instanceof Error && error.name === "AbortError")) {
          applyUser(null);
          setStatus("unavailable");
        }
      } finally { checking = false; }
    };
    const check = () => { void revalidate(); };
    const timer = window.setInterval(check, 60_000);
    window.addEventListener("focus", check);
    document.addEventListener("visibilitychange", check);
    return () => {
      active = false;
      window.clearInterval(timer);
      window.removeEventListener("focus", check);
      document.removeEventListener("visibilitychange", check);
    };
  }, [status, reloadUser, applyUser]);

  const signIn = useCallback(async (username: string, password: string, facilityCode: string) => {
    const setupAuthorization = await login(username, password, facilityCode);
    if (setupAuthorization) return setupAuthorization;
    const version = staffSession.version();
    setFacility(getFacility()); setStatus("loading");
    try { await reloadUser(); }
    catch (error) {
      if (version === staffSession.version()) {
        setUser(null); setStatus("anonymous");
        await logout().catch(() => undefined);
      }
      throw error;
    }
    return null;
  }, [reloadUser]);

  const signOut = useCallback(() => {
    const result = logout();
    applyUser(null); setStatus("anonymous");
    return result;
  }, [applyUser]);

  const completePasswordSetup = useCallback(async (token: string, password: string) => {
    const session = await setupPassword(token, password);
    if (!session?.access || !session.refresh || !session.facility) {
      throw new Error("Password saved. Please sign in to continue.");
    }
    // End any previous local session before installing the newly authorized staff session.
    if (isLoggedIn()) await logout().catch(() => undefined);
    persistFacility(session.facility);
    staffSession.save({ access: session.access, refresh: session.refresh });
    setFacility(session.facility); setStatus("loading");
    try { await reloadUser(); }
    catch {
      if (!isLoggedIn()) throw new Error("Password saved. Please sign in to continue.");
      setStatus("unavailable");
    }
  }, [reloadUser]);

  const switchFacility = useCallback(async (value: string) => {
    if (facilitySwitchInFlight.current) throw new Error("A facility change is already in progress.");
    if (!user?.is_superuser) throw new Error("Only a system administrator can switch facility context.");
    facilitySwitchInFlight.current = true;
    const version = staffSession.version();
    try {
      await switchFacilityContext({
        requestedFacility: value, currentFacility: facility, currentUser: user,
        isCurrent: () => version === staffSession.version(),
        revalidatePrevious: true, onRestoreFailed: () => staffSession.clear(true),
        fetchProfile: fetchMe, persistFacility, setFacility, setUser: applyUser, setStatus,
      });
    } finally { facilitySwitchInFlight.current = false; }
  }, [facility, user, applyUser]);
  const value = useMemo(() => ({ user, status, facility, switchFacility, signIn, signOut, reloadUser, completePasswordSetup }),
    [user, status, facility, switchFacility, signIn, signOut, reloadUser, completePasswordSetup]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used within AuthProvider");
  return value;
}
