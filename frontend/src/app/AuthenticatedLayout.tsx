import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { Suspense, type CSSProperties, useEffect, useState } from "react";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { toast } from "sonner";
import { ChevronDown, ChevronRight, LogOut, X } from "lucide-react";
import { useAuth } from "../features/auth/AuthProvider";
import { authorizationScope, hasDepartmentChoice } from "../features/auth/access";
import FeedbackMessage from "../shared/components/FeedbackMessage";
import HmsCommandDialog from "../shared/components/HmsCommandDialog";
import { Icon, LoadingState } from "../shared/components/ui";
import DisplayMenu, { type DisplayScale } from "./DisplayMenu";
import NavIcon from "./NavIcon";
import { routes } from "./routePaths";
import StaffTabBar from "./PhoneTabBar";
import { commandItems, phoneTabs, sidebarGroups } from "./workspaceAccess";
import { useI18n } from "../shared/i18n/I18nProvider";

function readDisplayPreference(key: string, allowed: readonly string[], fallback: string) {
  try {
    const value = window.localStorage.getItem(key);
    return value && allowed.includes(value) ? value : fallback;
  } catch {
    return fallback;
  }
}

export default function AuthenticatedLayout() {
  const { user, facility, department: selectedDepartment, switchDepartment, signOut } = useAuth();
  const { translateLabel } = useI18n();
  const navigate = useNavigate();
  const location = useLocation();
  const [error, setError] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>({});
  const [textScale, setTextScale] = useState(() => readDisplayPreference("hms-text-scale", ["90", "100", "110"], "100") as DisplayScale);
  const [pageScale, setPageScale] = useState(() => readDisplayPreference("hms-page-scale", ["90", "100", "110"], "100") as DisplayScale);
  useEffect(() => {
    // Portalled menus live outside the workspace element.
    const root = document.documentElement;
    root.style.setProperty("--hms-text-scale", String(Number(textScale) / 100));
    root.style.setProperty("--hms-page-scale", String(Number(pageScale) / 100));
    return () => {
      root.style.removeProperty("--hms-text-scale");
      root.style.removeProperty("--hms-page-scale");
    };
  }, [textScale, pageScale]);
  useEffect(() => {
    if (!mobileOpen) return;
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") setMobileOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mobileOpen]);
  const groups = sidebarGroups(user);
  if (!user) return null;

  const pageNames: Record<string, string> = {
    [routes.home]: "Home", [routes.modules]: "Feature modules", [routes.matrix]: "Roles & permissions",
    [routes.permissionHistory]: "Permission history", [routes.securityEvents]: "Security events",
    [routes.staff]: "Staff directory", [routes.access]: "My access", [routes.patientRegister]: "Patient registration",
    [routes.patientDirectory]: "Patients", [routes.patientAccess]: "Department access",
    [routes.patientSearch]: "Patient search", "/patients/duplicates": "Duplicate review",
    [routes.doctors]: "Doctor setup",
    [routes.myClinicalSetup]: "My practitioner setup",
    [routes.myClinicSessions]: "My clinic hours",
    [routes.appointments]: "Appointments", [routes.appointmentBook]: "Book appointment",
    [routes.emergency]: "Emergency",
    [routes.inpatients]: "Inpatients", [routes.nursing]: "Nursing",
    [routes.billing]: "Billing", [routes.cashier]: "Cashier",
    [routes.claims]: "Insurance claims", [routes.finance]: "Accounts & GL", [routes.reports]: "Reports & HMIS",
    [routes.theatre]: "Operating theatre", [routes.icu]: "Intensive care",
    [routes.callCentre]: "Call centre", [routes.microbiology]: "Microbiology & histopathology",
    [routes.radiology]: "Radiology & imaging", [routes.bloodBank]: "Blood bank", [routes.hr]: "HR & payroll",
    [routes.stores]: "Stores & procurement", [routes.pharmacy]: "Pharmacy", [routes.narcotics]: "Controlled drugs",
    [routes.support]: "Support services",
    [routes.platform]: "Platform & AI",
    [routes.unauthorized]: "Access restricted",
    [routes.changePassword]: "Password update required",
    [routes.facilities]: "Hospital facilities",
  };
  const currentPage = pageNames[location.pathname] ?? (location.pathname.startsWith("/laboratory") ? "Laboratory" : location.pathname.startsWith("/emergency/") ? "Emergency visit" : location.pathname.startsWith("/inpatients/") ? "Admission" : location.pathname.startsWith("/theatre/") ? "Operation" : location.pathname.startsWith("/icu/") ? "ICU flowsheet" : location.pathname.startsWith("/billing/invoices/") ? "Invoice" : location.pathname.startsWith("/billing/") ? "Patient account" : location.pathname.startsWith(`${routes.doctors}/`) || location.pathname.startsWith(`${routes.myClinicalSetup}/`) ? "Doctor setup" : location.pathname.startsWith("/patients/") ? "Patient profile" : location.pathname === routes.staffCreate ? "Add staff member" : location.pathname.startsWith(`${routes.staff}/`) ? "Staff profile" : groups.flatMap(group => group.items).find(item => item.to === location.pathname)?.label ?? "Workspace");
  const department = selectedDepartment;
  const facilityName = user.facility_name ?? user.facility ?? facility;
  const departmentName = user.operational_departments?.find(item => item.code === department)?.name ?? department;
  const section = groups.find(group => group.title && group.items.some(item => location.pathname === item.to || location.pathname.startsWith(`${item.to}/`)));
  const parent = section?.items.find(item => location.pathname.startsWith(`${item.to}/`) && translateLabel(item.label) !== translateLabel(currentPage));
  const departmentOptions = [
    ...(user.facility_wide_scope ? [{ value: "", label: "All departments" }] : []),
    ...(user.operational_departments ?? []).map(item => ({ value: item.code, label: item.name })),
  ];
  function changeDepartment(value: string) {
    void switchDepartment(value || null).catch(reason => toast.error(reason instanceof Error ? reason.message : "Could not change department."));
  }
  const displayStyle = {
    "--hms-text-scale": Number(textScale) / 100,
    "--hms-page-scale": Number(pageScale) / 100,
  } as CSSProperties;

  function updateDisplayPreference(kind: "text" | "page", value: DisplayScale) {
    if (kind === "text") setTextScale(value);
    else setPageScale(value);
    try { window.localStorage.setItem(kind === "text" ? "hms-text-scale" : "hms-page-scale", value); } catch { /* Keep the setting for this session if storage is unavailable. */ }
  }

  function logout() {
    setError(null);
    const result = signOut();
    navigate(routes.login, { replace: true });
    void result.catch(() => toast.error("Signed out on this device. Server session revocation could not be confirmed."));
  }

  return <div className={`app-frame ${collapsed ? "sidebar-collapsed" : ""}`} style={displayStyle}>
    <a className="skip-link" href="#main-content">Skip to main content</a>
    {mobileOpen && <button type="button" className="mobile-scrim" aria-label="Close navigation" onClick={() => setMobileOpen(false)} />}
    <aside className={`app-sidebar ${mobileOpen ? "mobile-open" : ""}`} aria-label="Main navigation">
      <div className="sidebar-brand"><span className="brand-symbol"><svg viewBox="0 0 40 40" aria-hidden="true"><rect width="40" height="40" rx="12"/><path d="M18 9h4v9h9v4h-9v9h-4v-9H9v-4h9z"/></svg></span><span className="brand-copy"><strong>Carepoint</strong><small title={facilityName}>{facilityName}</small></span><button className="collapse-control" type="button" aria-expanded={!collapsed} onClick={() => setCollapsed((value) => !value)} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} title={collapsed ? "Expand sidebar" : "Collapse sidebar"}><ChevronRight size={17} className={collapsed ? "" : "collapse-chevron-open"}/></button>{mobileOpen && <button className="mobile-drawer-close" type="button" aria-label="Close navigation" onClick={() => setMobileOpen(false)}><X size={18}/></button>}</div>
      <nav className="sidebar-nav" aria-label="Workspaces">{groups.map((group) => { const expanded = openGroups[group.title] ?? true; return <div className={`nav-group ${expanded ? "nav-group-expanded" : ""}`} key={group.title}>{group.title && <button className="nav-group-label" type="button" aria-expanded={expanded} onClick={() => setOpenGroups((current) => ({ ...current, [group.title]: !expanded }))}><span>{translateLabel(group.title)}</span>{!collapsed && (expanded ? <ChevronDown size={13}/> : <ChevronRight size={13}/>)}</button>}{expanded && <div className="nav-group-items">{group.items.map((item) => <NavLink key={item.to} to={item.to} end={item.end} onClick={() => setMobileOpen(false)} className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`} title={collapsed ? translateLabel(item.label) : undefined}><NavIcon to={item.to}/><span>{translateLabel(item.label)}</span></NavLink>)}</div>}</div>; })}</nav>
    </aside>
    <div className="app-main">
      <header className="topbar">
        <div className="topbar-leading"><nav className="breadcrumb" aria-label="Breadcrumb"><ol>
          {section && translateLabel(section.title) !== translateLabel(currentPage) && <li>{translateLabel(section.title)}<Icon name="chevron" size={14}/></li>}
          {parent && <li><Link to={parent.to}>{translateLabel(parent.label)}</Link><Icon name="chevron" size={14}/></li>}
          <li><span aria-current="page">{translateLabel(currentPage)}</span></li></ol></nav></div>
        <div className="topbar-actions">
          <HmsCommandDialog items={commandItems(user)} />
          {hasDepartmentChoice(user) && <label className="language-picker"><span className="sr-only">Operational department</span>
            <select aria-label="Operational department" value={department ?? ""} onChange={event => changeDepartment(event.target.value)}>
              {departmentOptions.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}
            </select></label>}
          <DisplayMenu textScale={textScale} pageScale={pageScale} onScale={updateDisplayPreference}
            department={hasDepartmentChoice(user) ? { value: department ?? "", options: departmentOptions, onChange: changeDepartment } : undefined} />
          <DropdownMenu.Root><DropdownMenu.Trigger asChild><button className="profile-trigger" type="button" aria-label="Open account menu"><span className="avatar">{(user.staff?.full_name ?? user.username).slice(0, 1).toUpperCase()}</span><span className="profile-copy"><strong>{user.staff?.full_name ?? user.username}</strong><small>{user.username}</small></span><ChevronDown size={15} className="profile-caret"/></button></DropdownMenu.Trigger><DropdownMenu.Portal><DropdownMenu.Content className="profile-dropdown" align="end" sideOffset={10}><DropdownMenu.Label className="profile-dropdown-head"><strong>{user.staff?.full_name ?? user.username}</strong><span>{user.roles.map((role) => role.role).join(", ") || "Staff account"}</span></DropdownMenu.Label><DropdownMenu.Separator className="profile-separator"/><DropdownMenu.Group className="profile-context"><div className="profile-context-value"><span>Facility</span><strong>{facilityName}</strong></div>{departmentName && <div className="profile-context-value"><span>Department</span><strong>{departmentName}</strong></div>}</DropdownMenu.Group><DropdownMenu.Separator className="profile-separator"/><DropdownMenu.Item className="profile-logout" onSelect={() => void logout()}><LogOut size={16}/>Sign out</DropdownMenu.Item></DropdownMenu.Content></DropdownMenu.Portal></DropdownMenu.Root></div>
      </header>
      <main id="main-content" tabIndex={-1} className="content-area" key={authorizationScope(user) + ":" + (department ?? "")}>{error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}<Suspense fallback={<LoadingState label="Loading page…" />}><Outlet /></Suspense></main>
      <footer className="app-footer"><span>Authorized hospital staff only</span><span>{facilityName}</span></footer>
    </div>
    <StaffTabBar items={phoneTabs(user)} menuOpen={mobileOpen} onMenu={() => setMobileOpen(true)} />
  </div>;
}
