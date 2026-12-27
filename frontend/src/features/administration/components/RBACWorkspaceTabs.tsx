import { NavLink } from "react-router-dom";
import { routes } from "../../../app/routePaths";
import type { Me } from "../../auth/api";

export function RBACWorkspaceTabs({ user }: { user: Me }) {
  return <nav className="rbac-workspace-tabs" aria-label="Roles and permissions workspace">
    <NavLink end to={routes.matrix}>Role permissions</NavLink>
    {user.is_superuser && <NavLink to={routes.permissionHistory}>Permission history</NavLink>}
    {Boolean(user.facility && user.facility_permissions?.includes("admin.read")) &&
      <NavLink to={routes.securityEvents}>Security events</NavLink>}
  </nav>;
}
