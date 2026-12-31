import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { Suspense, type CSSProperties, useEffect, useState } from "react";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { toast } from "sonner";
import { Check, ChevronDown, ChevronRight, LogOut, Minus, Plus, Type, X, ZoomIn, ZoomOut } from "lucide-react";
import { useAuth } from "../features/auth/AuthProvider";
import { authorizationScope, hasDepartmentChoice } from "../features/auth/access";
import FeedbackMessage from "../shared/components/FeedbackMessage";
import { Icon } from "../shared/components/ui";
import { routes } from "./routePaths";
import { sidebarGroups } from "./workspaceAccess";
import { useI18n, type CalendarMode, type LocaleCode } from "../shared/i18n/I18nProvider";

type DisplayScale = "90" | "100" | "110";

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
  const { locale, setLocale, calendarMode, setCalendarMode, t, translateLabel } = useI18n();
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
  const currentPage = pageNames[location.pathname] ?? (location.pathname.startsWith("/laboratory") ? "Laboratory" : location.pathname.startsWith("/emergency/") ? "Emergency visit" : location.pathname.startsWith("/inpatients/") ? "Admission" : location.pathname.startsWith("/theatre/") ? "Operation" : location.pathname.startsWith("/icu/") ? "ICU flowsheet" : location.pathname.startsWith("/billing/invoices/") ? "Invoice" : location.pathname.startsWith("/billing/") ? "Patient account" : location.pathname.startsWith(`${routes.doctors}/`) || location.pathname.startsWith(`${routes.myClinicalSetup}/`) ? "Doctor setup" : location.pathname.startsWith("/patients/") ? "Patient profile" : location.pathname === routes.staffCreate ? "Add staff member" : location.pathname.startsWith(`${routes.staff}/`) ? "Staff profile" : "Workspace");
  const department = selectedDepartment;
  const facilityName = user.facility_name ?? user.facility ?? facility;
  const departmentName = user.operational_departments?.find(item => item.code === department)?.name ?? department;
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
      <div className="sidebar-brand"><span className="brand-symbol"><svg viewBox="0 0 40 40" aria-hidden="true"><rect width="40" height="40" rx="12"/><path d="M18 9h4v9h9v4h-9v9h-4v-9H9v-4h9z"/></svg></span><span className="brand-copy"><strong>Carepoint</strong><small>Hospital workspace</small></span><button className="collapse-control" type="button" aria-expanded={!collapsed} onClick={() => setCollapsed((value) => !value)} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} title={collapsed ? "Expand sidebar" : "Collapse sidebar"}><ChevronRight size={17} className={collapsed ? "" : "collapse-chevron-open"}/></button>{mobileOpen && <button className="mobile-drawer-close" type="button" aria-label="Close navigation" onClick={() => setMobileOpen(false)}><X size={18}/></button>}</div>
      <div className="sidebar-facility"><span className="facility-mark">{facilityName.slice(0, 1)}</span><span className="facility-copy"><strong>{facilityName}</strong>{departmentName && <small>{departmentName}</small>}</span></div>
      <nav className="sidebar-nav">{groups.map((group) => { const expanded = openGroups[group.title] ?? true; return <div className={`nav-group ${expanded ? "nav-group-expanded" : ""}`} key={group.title}>{group.title && <button className="nav-group-label" type="button" aria-expanded={expanded} onClick={() => setOpenGroups((current) => ({ ...current, [group.title]: !expanded }))}><span>{translateLabel(group.title)}</span>{!collapsed && (expanded ? <ChevronDown size={13}/> : <ChevronRight size={13}/>)}</button>}{expanded && <div className="nav-group-items">{group.items.map((item) => <NavLink key={item.to} to={item.to} end={item.end} onClick={() => setMobileOpen(false)} className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`} title={collapsed ? translateLabel(item.label) : undefined}><Icon name={item.icon}/><span>{translateLabel(item.label)}</span></NavLink>)}</div>}</div>; })}</nav>
    </aside>
    <div className="app-main">
      <header className="topbar">
        <div className="topbar-leading"><button className="mobile-menu" type="button" aria-label="Open navigation" aria-expanded={mobileOpen} onClick={() => setMobileOpen(true)}><Icon name="menu"/></button><div className="breadcrumb"><span>HMS</span><Icon name="chevron" size={14}/><strong>{translateLabel(currentPage)}</strong></div></div>
        <div className="topbar-actions">
          <label className="language-picker"><span className="sr-only">{t("app.language")}</span>
            <select aria-label={t("app.language")} value={locale} onChange={(e) => setLocale(e.target.value as LocaleCode)}>
              <option value="en">EN</option>
              <option value="ne">नेपाली</option>
            </select>
          </label>
          <label className="language-picker"><span className="sr-only">{t("app.calendar")}</span>
            <select aria-label={t("app.calendar")} value={calendarMode} onChange={(e) => setCalendarMode(e.target.value as CalendarMode)}>
              <option value="both">{t("app.calendarBoth")}</option>
              <option value="bs">BS</option>
              <option value="ad">AD</option>
            </select>
          </label>
          {hasDepartmentChoice(user) && <label className="language-picker"><span className="sr-only">Operational department</span>
            <select aria-label="Operational department" value={department ?? ""} onChange={event => {
              void switchDepartment(event.target.value || null).catch(reason => toast.error(reason instanceof Error ? reason.message : "Could not change department."));
            }}>
              {user.facility_wide_scope && <option value="">All departments</option>}
              {user.operational_departments?.map(item => <option key={item.code} value={item.code}>{item.name}</option>)}
            </select></label>}<DropdownMenu.Root><DropdownMenu.Trigger asChild><button className="display-trigger" type="button" aria-label="Display settings" title="Display settings"><Type size={17}/></button></DropdownMenu.Trigger><DropdownMenu.Portal><DropdownMenu.Content className="display-dropdown" align="end" sideOffset={9}><DropdownMenu.Label className="display-dropdown-title">Display settings</DropdownMenu.Label><DropdownMenu.Separator className="profile-separator"/><DropdownMenu.Label className="display-setting-label">Text size</DropdownMenu.Label><DropdownMenu.RadioGroup value={textScale} onValueChange={(value) => updateDisplayPreference("text", value as DisplayScale)} className="display-options">{(["90", "100", "110"] as const).map((value) => <DropdownMenu.RadioItem className="display-option" key={`text-${value}`} value={value}><span>{value === "90" ? <Minus size={14}/> : value === "110" ? <Plus size={14}/> : <Type size={14}/>} {value === "90" ? "Smaller" : value === "110" ? "Larger" : "Default"}</span><small>{value}%</small><DropdownMenu.ItemIndicator><Check size={14}/></DropdownMenu.ItemIndicator></DropdownMenu.RadioItem>)}</DropdownMenu.RadioGroup><DropdownMenu.Separator className="profile-separator"/><DropdownMenu.Label className="display-setting-label">Dashboard scale</DropdownMenu.Label><DropdownMenu.RadioGroup value={pageScale} onValueChange={(value) => updateDisplayPreference("page", value as DisplayScale)} className="display-options">{(["90", "100", "110"] as const).map((value) => <DropdownMenu.RadioItem className="display-option" key={`page-${value}`} value={value}><span>{value === "90" ? <ZoomOut size={14}/> : value === "110" ? <ZoomIn size={14}/> : <Type size={14}/>} {value === "90" ? "Zoom out" : value === "110" ? "Zoom in" : "Default"}</span><small>{value}%</small><DropdownMenu.ItemIndicator><Check size={14}/></DropdownMenu.ItemIndicator></DropdownMenu.RadioItem>)}</DropdownMenu.RadioGroup></DropdownMenu.Content></DropdownMenu.Portal></DropdownMenu.Root><DropdownMenu.Root><DropdownMenu.Trigger asChild><button className="profile-trigger" type="button" aria-label="Open account menu"><span className="avatar">{(user.staff?.full_name ?? user.username).slice(0, 1).toUpperCase()}</span><span className="profile-copy"><strong>{user.staff?.full_name ?? user.username}</strong><small>{user.username}</small></span><ChevronDown size={15} className="profile-caret"/></button></DropdownMenu.Trigger><DropdownMenu.Portal><DropdownMenu.Content className="profile-dropdown" align="end" sideOffset={10}><DropdownMenu.Label className="profile-dropdown-head"><strong>{user.staff?.full_name ?? user.username}</strong><span>{user.roles.map((role) => role.role).join(", ") || "Staff account"}</span></DropdownMenu.Label><DropdownMenu.Separator className="profile-separator"/><DropdownMenu.Group className="profile-context"><DropdownMenu.Label className="profile-context-label">CURRENT FACILITY</DropdownMenu.Label><div className="profile-context-value"><span>Facility</span><strong>{facilityName}</strong></div>{departmentName && <div className="profile-context-value"><span>Department</span><strong>{departmentName}</strong></div>}</DropdownMenu.Group><DropdownMenu.Separator className="profile-separator"/><DropdownMenu.Item className="profile-logout" onSelect={() => void logout()}><LogOut size={16}/>Sign out</DropdownMenu.Item></DropdownMenu.Content></DropdownMenu.Portal></DropdownMenu.Root></div>
      </header>
      <main id="main-content" tabIndex={-1} className="content-area" key={authorizationScope(user) + ":" + (department ?? "")}>{error && <FeedbackMessage kind="error">{error}</FeedbackMessage>}<Suspense fallback={<p className="loading-state" role="status">Loading page…</p>}><Outlet /></Suspense></main>
      <footer className="app-footer"><span>Authorized hospital staff only</span><span>{facilityName}</span></footer>
    </div>
  </div>;
}
