import { useState } from "react";
import { toast } from "sonner";
import { Navigate, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "../features/auth/AuthProvider";
import { canAccessOwnPractitionerSetup, canUseQueue, canManagePatientAccess, canViewOwnClinicSessions, canOpenBloodBank, canOpenClaims, canOpenEmergency, canOpenFinance, canOpenHr, canOpenIcu, canOpenInpatients, canOpenMicrobiology, canOpenNursing, canOpenPlatform, canOpenRadiology, canOpenReports, canOpenSupport, canOpenTheatre, hasPermission, isModuleEnabled } from "../features/auth/access";
import { routes, staffReturnPath } from "./routePaths";
import { canAccessAdminFeatures } from "./workspaceAccess";

function Loading() { return <main className="shell"><p role="status">Checking your session…</p></main>; }

function SessionUnavailable() {
  const { reloadUser, signOut } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return <main className="shell"><section className="card"><h1>Workspace temporarily unavailable</h1>
    <p>Your session could not be verified. Retry or sign out to continue.</p>
    {error && <p role="alert">{error}</p>}
    <button disabled={busy} onClick={() => { setBusy(true); void reloadUser()
      .catch(() => setError("Your session could not be verified.")).finally(() => setBusy(false)); }}>Retry</button>
    <button onClick={() => void signOut().catch(() => toast.error("Signed out locally. Server revocation could not be confirmed."))}>Sign out</button>
  </section></main>;
}

export function AuthenticatedRoute() {
  const { user, status } = useAuth();
  const location = useLocation();
  if (status === "loading") return <Loading />;
  if (status === "unavailable") return <SessionUnavailable />;
  if (!user) return <Navigate to={routes.login} replace state={{ from: location }} />;
  if (user.must_change_password && location.pathname !== routes.changePassword) return <Navigate to={routes.changePassword} replace />;
  return <Outlet />;
}

export function PermissionRoute({ permission }: { permission: string }) {
  const { user } = useAuth();
  return hasPermission(user, permission) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function QueuePermissionRoute({ permission }: { permission: string }) {
  const { user } = useAuth();
  return canUseQueue(user, permission) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function ModuleRoute({ module }: { module: string }) {
  const { user } = useAuth();
  return isModuleEnabled(user, module) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function EmergencyRoute() {
  const { user } = useAuth();
  return canOpenEmergency(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function InpatientsRoute() {
  const { user } = useAuth();
  return canOpenInpatients(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function MicrobiologyRoute() {
  const { user } = useAuth();
  return canOpenMicrobiology(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function RadiologyRoute() {
  const { user } = useAuth();
  return canOpenRadiology(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function BloodBankRoute() {
  const { user } = useAuth();
  return canOpenBloodBank(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function HrRoute() {
  const { user } = useAuth();
  return canOpenHr(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function SupportRoute() {
  const { user } = useAuth();
  return canOpenSupport(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function NursingRoute() {
  const { user } = useAuth();
  return canOpenNursing(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function TheatreRoute() {
  const { user } = useAuth();
  return canOpenTheatre(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function IcuRoute() {
  const { user } = useAuth();
  return canOpenIcu(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function ClaimsRoute() {
  const { user } = useAuth();
  return canOpenClaims(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function FinanceRoute() {
  const { user } = useAuth();
  return canOpenFinance(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function ReportsRoute() {
  const { user } = useAuth();
  return canOpenReports(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function PlatformRoute() {
  const { user } = useAuth();
  return canOpenPlatform(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function AdminFeatureAccessRoute() {
  const { user } = useAuth();
  return canAccessAdminFeatures(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function PatientAccessRoute() {
  const { user } = useAuth();
  return canManagePatientAccess(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function OwnPractitionerSetupRoute() {
  const { user } = useAuth();
  return canAccessOwnPractitionerSetup(user) ? <Outlet /> : <Navigate to={canViewOwnClinicSessions(user) ? routes.myClinicSessions : routes.unauthorized} replace />;
}

export function OwnClinicSessionsRoute() {
  const { user } = useAuth();
  return canViewOwnClinicSessions(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function SystemSuperuserRoute() {
  const { user } = useAuth();
  return user?.is_superuser ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function FacilityAuditRoute() {
  const { user } = useAuth();
  return user?.facility && user.facility_permissions?.includes("admin.read")
    ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function PublicOnlyRoute() {
  const { user, status } = useAuth();
  const location = useLocation();
  const patientLogin = (location.state as { audience?: string } | null)?.audience === "patient";
  if (patientLogin) return <Outlet />;
  if (status === "loading") return <Loading />;
  if (status === "unavailable") return <SessionUnavailable />;
  if (user) return <Navigate to={user.must_change_password ? routes.changePassword : staffReturnPath(location.state)} replace />;
  return <Outlet />;
}
