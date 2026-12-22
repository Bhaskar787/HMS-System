import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { useAuth } from "../../auth/AuthProvider";
import { hasPermission, isModuleEnabled } from "../../auth/access";
import { toggleModule, type ModuleFlag } from "../api";
import { useAdministration } from "../useAdministration";
import { ModuleManagement } from "../components/ModuleManagement";
import { RBACMatrix } from "../components/RBACMatrix";
import { StaffAccountManagement } from "../components/StaffAccountManagement";
import { PermissionsOverview } from "../components/PermissionsOverview";
import { AccessAuditHistory } from "../components/AccessAuditHistory";
import FeedbackMessage from "../../../shared/components/FeedbackMessage";
import { PageHeader } from "../../../shared/components/ui";

function tabFor(path: string) { return path.endsWith("/rbac") ? "matrix" : path.startsWith("/administration/assignments") ? "staff" : path.endsWith("/access") ? "access" : "modules"; }
export default function AdministrationPage() {
  const { user, reloadUser } = useAuth();
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const location = useLocation();
  const admin = useAdministration({ onError: setError, onNotice: setNotice, onAccessChanged: reloadUser });
  const load = admin.load;
  useEffect(() => { if (user && !location.pathname.endsWith("/access")) void load(user).catch((reason: Error) => setError(reason.message)); }, [user, load, location.pathname]);
  if (!user) return null;
  const canAdmin = hasPermission(user, "admin.write");
  const canReadAdmin = hasPermission(user, "admin.read");
  const currentTab = tabFor(location.pathname);
  const isCreatingStaff = location.pathname === "/administration/assignments/new";
  const viewingStaffProfile = location.pathname !== "/administration/assignments" && !isCreatingStaff && currentTab === "staff";

  async function onToggle(module: ModuleFlag, enabled: boolean) {
    setError(null); setNotice(null);
    try {
      const updated = await toggleModule(module.code, enabled);
      admin.setModules((rows) => rows.map((row) => row.code === updated.code ? updated : row));
      await reloadUser();
      setNotice(enabled ? `${updated.name} is on. Staff with that role can use it again.` : `${updated.name} is off. Permissions for this module are hidden until you turn it back on.`);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not update module"); }
  }

  return <div className="page-stack"><PageHeader eyebrow={viewingStaffProfile || isCreatingStaff ? "Facility staff" : "Workspace settings"} title={isCreatingStaff ? "Add staff member" : viewingStaffProfile ? "Staff profile" : currentTab === "matrix" ? "Roles & permissions" : currentTab === "staff" ? "Staff directory" : currentTab === "access" ? "My access" : "Administration"} description={isCreatingStaff ? "Create a staff login and assign the initial facility role." : viewingStaffProfile ? "Review this staff member’s account details and facility role history." : currentTab === "staff" ? "Find staff, review their access, and manage role assignments from each staff profile." : "Manage facility modules, staff accounts, and access granted by role."}/>
    {error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}{notice && <FeedbackMessage kind="notice">{notice}</FeedbackMessage>}
    {currentTab === "modules" && <ModuleManagement modules={admin.modules} canAdmin={canAdmin && Boolean(user.administration) && !user.administration?.department} onToggle={(module, enabled) => void onToggle(module, enabled)} />}
    {currentTab === "matrix" && canReadAdmin && <><RBACMatrix admin={admin} canAdmin={user.is_superuser} /><AccessAuditHistory facilityCode={user.facility ?? ""} globalHistory={user.is_superuser} facilityHistory={Boolean(user.administration) && !user.administration?.department} /></>}
    {currentTab === "staff" && canAdmin && <StaffAccountManagement admin={admin} />}
    {currentTab === "access" && <PermissionsOverview permissions={user.permissions} />}
    {!isModuleEnabled(user, "admin") && <p className="hint">Administration module access is currently disabled.</p>}
  </div>;
}
