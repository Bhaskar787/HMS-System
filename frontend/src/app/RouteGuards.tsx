import { Navigate, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "../features/auth/AuthProvider";
import { canAccessOwnPractitionerSetup, hasPermission, isModuleEnabled } from "../features/auth/access";
import { routes } from "./routePaths";
import { canAccessAdminFeatures } from "./workspaceAccess";

function Loading() { return <main className="shell"><p role="status">Checking your session…</p></main>; }

export function AuthenticatedRoute() {
  const { user, status } = useAuth();
  const location = useLocation();
  if (status === "loading") return <Loading />;
  if (!user) return <Navigate to={routes.login} replace state={{ from: location }} />;
  if (user.must_change_password && location.pathname !== routes.changePassword) return <Navigate to={routes.changePassword} replace />;
  return <Outlet />;
}

export function PermissionRoute({ permission }: { permission: string }) {
  const { user } = useAuth();
  return hasPermission(user, permission) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function ModuleRoute({ module }: { module: string }) {
  const { user } = useAuth();
  return isModuleEnabled(user, module) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function AdminFeatureAccessRoute() {
  const { user } = useAuth();
  return canAccessAdminFeatures(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function OwnPractitionerSetupRoute() {
  const { user } = useAuth();
  return canAccessOwnPractitionerSetup(user) ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function SystemSuperuserRoute() {
  const { user } = useAuth();
  return user?.is_superuser ? <Outlet /> : <Navigate to={routes.unauthorized} replace />;
}

export function PublicOnlyRoute() {
  const { user, status } = useAuth();
  if (status === "loading") return <Loading />;
  if (user) return <Navigate to={user.must_change_password ? routes.changePassword : routes.home} replace />;
  return <Outlet />;
}
