/* eslint-disable react-refresh/only-export-components */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { fetchMe, getFacility, isLoggedIn, login, logout, setupPassword, setFacility as persistFacility, type Me } from "./api";
import { getStaffDepartment, setStaffDepartment, staffSession } from "../../shared/api/client";
import { ApiError, SessionChangedError } from "../../shared/api/session";
import { switchFacilityContext } from "./facilityContext";
import { authorizationScope, defaultStaffDepartment } from "./access";

type AuthContextValue = {
  user: Me | null;
  status: "loading" | "authenticated" | "anonymous" | "expired" | "unavailable";
  facility: string;
  department: string | null;
  switchDepartment: (department: string | null) => Promise<void>;
  switchFacility: (facility: string) => Promise<void>;
  signIn: (username: string, password: string) => Promise<string | null>;
  completePasswordSetup: (token: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  reloadUser: () => Promise<Me>;
};
const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<Me | null>(null);
  const [status, setStatus] = useState<AuthContextValue["status"]>(() => isLoggedIn() ? "loading" : "anonymous");
  const [facility, setFacility] = useState(getFacility);
  const [department, setDepartment] = useState(getStaffDepartment);
  const facilitySwitchInFlight = useRef(false);
  const departmentSwitchInFlight = useRef(false);
  const scope = useRef("");

  const applyUser = useCallback((profile: Me | null) => {
    const next = authorizationScope(profile);
    if (scope.current !== next) {
      scope.current = next;
      staffSession.resetRequests();
    }
    if (!profile) setStaffDepartment(null);
    setDepartment(getStaffDepartment());
    setUser(previous => JSON.stringify(previous) === JSON.stringify(profile) ? previous : profile);
  }, []);

  const reloadUser = useCallback(async () => {
    const version = staffSession.version();
    const selectedFacility = getFacility();
    let profile = await fetchMe();
    const selected = getStaffDepartment();
    const valid = selected && profile.operational_departments?.some(item => item.code === selected);
    const desired = valid ? selected : defaultStaffDepartment(profile);
    if (selected !== desired) {
      setStaffDepartment(desired);
      profile = await fetchMe();
    }
    if (version !== staffSession.version() || selectedFacility !== getFacility()) throw new SessionChangedError();
    if (profile.facility?.toUpperCase() !== selectedFacility.toUpperCase()) {
      throw new Error("This account does not have access to the selected facility.");
    }
    applyUser(profile); setStatus("authenticated"); setFacility(selectedFacility);
    return profile;
  }, [applyUser]);

  const switchDepartment = useCallback(async (next: string | null) => {
    if (departmentSwitchInFlight.current) throw new Error("A department change is already in progress.");
    if (next && !user?.operational_departments?.some(item => item.code === next)) throw new Error("Select an authorized department.");
    if (!next && !user?.facility_wide_scope) throw new Error("Select an assigned department.");
    const previous = getStaffDepartment();
    if (previous === next) return;
    departmentSwitchInFlight.current = true;
    setStaffDepartment(next); setStatus("loading");
    try { await reloadUser(); }
    catch (error) {
      setStaffDepartment(previous);
      try { await reloadUser(); } catch { setStatus("unavailable"); }
      throw error;
    } finally { departmentSwitchInFlight.current = false; }
  }, [user, reloadUser]);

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

  const signIn = useCallback(async (username: string, password: string) => {
    // Status stays unchanged until the profile loads, so the form can show a failure.
    const setupAuthorization = await login(username, password);
    if (setupAuthorization) return setupAuthorization;
    const version = staffSession.version();
    setFacility(getFacility());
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
        fetchProfile: async () => {
          let profile = await fetchMe();
          const current = getStaffDepartment();
          const desired = current && profile.operational_departments?.some(item => item.code === current)
            ? current : defaultStaffDepartment(profile);
          if (current !== desired) { setStaffDepartment(desired); profile = await fetchMe(); }
          return profile;
        }, persistFacility, setFacility, setUser: applyUser, setStatus,
      });
    } finally { facilitySwitchInFlight.current = false; }
  }, [facility, user, applyUser]);
  const value = useMemo(() => ({ user, status, facility, department, switchDepartment, switchFacility, signIn, signOut, reloadUser, completePasswordSetup }),
    [user, status, facility, department, switchDepartment, switchFacility, signIn, signOut, reloadUser, completePasswordSetup]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used within AuthProvider");
  return value;
}
