/* eslint-disable react-refresh/only-export-components */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { fetchMe, getFacility, isLoggedIn, login, logout, setFacility as persistFacility, type Me } from "./api";
import { switchFacilityContext } from "./facilityContext";

type AuthContextValue = {
  user: Me | null;
  status: "loading" | "authenticated" | "anonymous";
  facility: string;
  updateFacility: (facility: string) => void;
  switchFacility: (facility: string) => Promise<void>;
  signIn: (username: string, password: string, facility: string) => Promise<void>;
  signOut: () => Promise<void>;
  reloadUser: () => Promise<Me>;
  setUser: (user: Me | null) => void;
};
const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<Me | null>(null);
  const [status, setStatus] = useState<AuthContextValue["status"]>(() => isLoggedIn() ? "loading" : "anonymous");
  const [facility, setFacility] = useState(getFacility);
  const facilitySwitchInFlight = useRef(false);

  const reloadUser = useCallback(async () => {
    const profile = await fetchMe();
    const selectedFacility = getFacility();
    if (profile.facility?.toUpperCase() !== selectedFacility.toUpperCase()) {
      setUser(null);
      setStatus("anonymous");
      await logout().catch(() => undefined);
      throw new Error("This account does not have access to the selected facility.");
    }
    setUser(profile);
    setStatus("authenticated");
    setFacility(selectedFacility);
    return profile;
  }, []);

  useEffect(() => {
    if (!isLoggedIn()) return;
    void Promise.resolve().then(reloadUser).catch(() => { setUser(null); setStatus("anonymous"); });
  }, [reloadUser]);

  useEffect(() => {
    const expireSession = () => { setUser(null); setStatus("anonymous"); };
    window.addEventListener("hms:session-expired", expireSession);
    return () => window.removeEventListener("hms:session-expired", expireSession);
  }, []);

  const signIn = useCallback(async (username: string, password: string, facilityCode: string) => {
    await login(username, password, facilityCode);
    const selectedFacility = getFacility();
    setFacility(selectedFacility);
    setStatus("loading");
    try {
      const profile = await fetchMe();
      if (profile.facility?.toUpperCase() !== selectedFacility.toUpperCase()) {
        throw new Error("This account does not have access to the selected facility.");
      }
      setUser(profile);
      setStatus("authenticated");
    } catch (error) {
      setUser(null);
      setStatus("anonymous");
      await logout().catch(() => undefined);
      throw error;
    }
  }, []);

  const signOut = useCallback(async () => {
    setUser(null);
    setStatus("anonymous");
    await logout();
  }, []);

  const updateFacility = useCallback((value: string) => {
    setFacility(value.toUpperCase());
    persistFacility(value.toUpperCase());
  }, []);

  const switchFacility = useCallback(async (value: string) => {
    if (facilitySwitchInFlight.current) throw new Error("A facility change is already in progress.");
    facilitySwitchInFlight.current = true;
    try {
      await switchFacilityContext({
        requestedFacility: value,
        currentFacility: facility,
        currentUser: user,
        fetchProfile: fetchMe,
        persistFacility,
        setFacility,
        setUser,
        setStatus,
      });
    } finally {
      facilitySwitchInFlight.current = false;
    }
  }, [facility, user]);

  const value = useMemo(() => ({ user, status, facility, updateFacility, switchFacility, signIn, signOut, reloadUser, setUser }), [user, status, facility, updateFacility, switchFacility, signIn, signOut, reloadUser]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used within AuthProvider");
  return value;
}
