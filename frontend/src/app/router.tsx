/* eslint-disable react-refresh/only-export-components */
import { createBrowserRouter, Link, useLocation, useNavigate } from "react-router-dom";
import { lazy, Suspense } from "react";
import { useAuth } from "../features/auth/AuthProvider";
import { AdminFeatureAccessRoute, AuthenticatedRoute, BloodBankRoute, ClaimsRoute, EmergencyRoute, FacilityAuditRoute, FinanceRoute, HrRoute, IcuRoute, InpatientsRoute, MicrobiologyRoute, ModuleRoute, NursingRoute, OwnClinicSessionsRoute, OwnPractitionerSetupRoute, PatientAccessRoute, PermissionRoute, PlatformRoute, QueuePermissionRoute, PublicOnlyRoute, RadiologyRoute, ReportsRoute, SupportRoute, SystemSuperuserRoute, TheatreRoute } from "./RouteGuards";
import { NotFoundPage, PasswordChangeRequiredPage, UnauthorizedPage } from "./Pages";
import { routes, staffReturnPath } from "./routePaths";

const AuthenticatedLayout = lazy(() => import("./AuthenticatedLayout"));
const PasswordSetupPage = lazy(() => import("../features/auth/PasswordSetupPage").then(module => ({ default: module.PasswordSetupPage })));
const LoginPage = lazy(() => import("../features/auth/LoginPage"));
const AdministrationPage = lazy(() => import("../features/administration/pages/AdministrationPage"));
const AuditWorkspacePage = lazy(() => import("../features/administration/pages/AuditWorkspacePage"));
const DoctorSetupPage = lazy(() => import("../features/administration/pages/DoctorSetupPage"));
const MyClinicSessionsPage = lazy(() => import("../features/administration/pages/MyClinicSessionsPage"));
const PatientRegistrationPage = lazy(() => import("../features/patients/pages/PatientRegistrationPage"));
const PatientSearchPage = lazy(() => import("../features/patients/pages/PatientSearchPage"));
const PatientAccessPage = lazy(() => import("../features/patients/pages/PatientAccessPage"));
const PatientProfilePage = lazy(() => import("../features/patients/pages/PatientProfilePage"));
const PatientDirectoryPage = lazy(() => import("../features/patients/pages/PatientDirectoryPage"));
const PatientDuplicatesPage = lazy(() => import("../features/patients/PatientDuplicatesPage"));
const AppointmentManagementPage = lazy(() => import("../features/scheduling/AppointmentManagementPage"));
const WalkInDeskPage = lazy(() => import("../features/queue/WalkInDeskPage"));
const DoctorQueuePage = lazy(() => import("../features/queue/DoctorQueuePage"));
const PublicBoardPage = lazy(() => import("../features/queue/PublicBoardPage"));
const VisitPage = lazy(() => import("../features/emr/VisitPage"));
const EmergencyPage = lazy(() => import("../features/emergency/EmergencyPage"));
const EmergencyVisitPage = lazy(() => import("../features/emergency/EmergencyVisitPage"));
const InpatientsPage = lazy(() => import("../features/ipd/InpatientsPage"));
const AdmissionPage = lazy(() => import("../features/ipd/AdmissionPage"));
const NursingPage = lazy(() => import("../features/nursing/NursingPage"));
const TheatrePage = lazy(() => import("../features/theatre/TheatrePage"));
const OperationPage = lazy(() => import("../features/theatre/OperationPage"));
const IcuPage = lazy(() => import("../features/icu/IcuPage"));
const FlowsheetPage = lazy(() => import("../features/icu/FlowsheetPage"));
const PublicTicketPage = lazy(() => import("../features/queue/PublicTicketPage"));
const BoardsAdminPage = lazy(() => import("../features/queue/BoardsAdminPage"));
const FacilityManagementPage = lazy(() => import("../features/administration/pages/FacilityManagementPage"));
const PortalGuard = lazy(() => import("../features/portal/PortalPages").then(m => ({ default: m.PortalGuard })));
const PortalHomePage = lazy(() => import("../features/portal/PortalPages").then(m => ({ default: m.PortalHomePage })));
const PortalBookingPage = lazy(() => import("../features/portal/PortalPages").then(m => ({ default: m.PortalBookingPage })));
const PortalAppointmentsPage = lazy(() => import("../features/portal/PortalPages").then(m => ({ default: m.PortalAppointmentsPage })));
const PortalQueuePage = lazy(() => import("../features/portal/PortalP3Pages").then(m => ({ default: m.PortalQueuePage })));
const PortalPaymentsPage = lazy(() => import("../features/portal/PortalP3Pages").then(m => ({ default: m.PortalPaymentsPage })));
const PortalShareLinksPage = lazy(() => import("../features/portal/PortalP3Pages").then(m => ({ default: m.PortalShareLinksPage })));
const PortalSharedRecordPage = lazy(() => import("../features/portal/PortalP3Pages").then(m => ({ default: m.PortalSharedRecordPage })));
const PortalReportsPage = lazy(() => import("../features/portal/PortalReportsPage"));

const LabWorkspace = lazy(() => import("../features/laboratory/Workspace"));
const LabOverview = lazy(() => import("../features/laboratory/Overview"));
const LabCatalogue = lazy(() => import("../features/laboratory/Catalogue"));
const LabOrders = lazy(() => import("../features/laboratory/Orders"));
const LabCollection = lazy(() => import("../features/laboratory/Collection"));
const LabReceiving = lazy(() => import("../features/laboratory/Receiving"));
const LabWorklist = lazy(() => import("../features/laboratory/Worklist"));
const LabAnalyzerDevices = lazy(() => import("../features/laboratory/AnalyzerDevices"));
const LabAnalyzerInbox = lazy(() => import("../features/laboratory/AnalyzerInbox"));
const LabReview = lazy(() => import("../features/laboratory/Review"));
const LabCritical = lazy(() => import("../features/laboratory/Critical"));
const LabReports = lazy(() => import("../features/laboratory/Reports"));
const BillingPage = lazy(() => import("../features/billing/BillingPage"));
const BillingAccountPage = lazy(() => import("../features/billing/AccountPage"));
const BillingInvoicePage = lazy(() => import("../features/billing/InvoicePage"));
const CashierPage = lazy(() => import("../features/cashier/CashierPage"));
const ClaimsPage = lazy(() => import("../features/claims/ClaimsPage"));
const FinancePage = lazy(() => import("../features/finance/FinancePage"));
const ReportsPage = lazy(() => import("../features/reports/ReportsPage"));
const MicrobiologyPage = lazy(() => import("../features/microbiology/MicrobiologyPage"));
const RadiologyPage = lazy(() => import("../features/radiology/RadiologyPage"));
const BloodBankPage = lazy(() => import("../features/blood_bank/BloodBankPage"));
const HrPage = lazy(() => import("../features/hr/HrPage"));
const CallCentrePage = lazy(() => import("../features/call_centre/CallCentrePage"));
const StoresWorkspacePage = lazy(() => import("../features/stores/StoresWorkspacePage"));
const PharmacyWorkspacePage = lazy(() => import("../features/pharmacy/PharmacyWorkspacePage"));
const NarcoticsPage = lazy(() => import("../features/pharmacy/NarcoticsPage"));
const SupportWorkspacePage = lazy(() => import("../features/support/SupportWorkspacePage"));
const PlatformWorkspacePage = lazy(() => import("../features/platform/PlatformWorkspacePage"));

const DashboardPage = lazy(() => import("./DashboardPage"));

function LoginRoute() {
  const { signIn, signOut, user } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const state = location.state as { audience?: string; from?: unknown } | null;
  const patientFrom = typeof state?.from === "string" && /^\/portal(?:[/?]|$)/.test(state.from) ? state.from : routes.portal;
  return <LoginPage staffName={user ? user.staff?.full_name ?? user.username : null}
    patientReturn={state?.audience === "patient" ? patientFrom : null}
    onPatientSignedIn={() => navigate(patientFrom, { replace: true })}
    onStaffSignIn={async (username, password) => {
      if (user) await signOut().catch(() => undefined);
      const setup = await signIn(username, password);
      if (setup) navigate(routes.setupPassword, { replace: true, state: { setupAuthorization: setup } });
      else navigate(staffReturnPath(state), { replace: true });
    }} />;
}

export const router = createBrowserRouter([
  { path: routes.portalSharedRecord, element: <PortalSharedRecordPage /> },
  { path: routes.portal, element: <PortalGuard />, children: [
    { index: true, element: <PortalHomePage /> },
    { path: "book", element: <PortalBookingPage /> },
    { path: "appointments", element: <PortalAppointmentsPage /> },
    { path: "queue", element: <PortalQueuePage /> },
    { path: "payments", element: <PortalPaymentsPage /> },
    { path: "share", element: <PortalShareLinksPage /> },
    { path: "reports", element: <PortalReportsPage /> },
    { path: "reports/:versionId", element: <PortalReportsPage /> },
    { path: "*", element: <section className="portal-panel"><h1>Page not found</h1><p className="portal-muted">We couldn’t find that patient portal page.</p><div className="portal-actions"><Link className="portal-secondary" to="/portal">Back to portal</Link></div></section> },
  ] },
  { path: routes.setupPassword, element: <PasswordSetupPage /> },
  { path: routes.legacySetupPassword, element: <PasswordSetupPage /> },
  // Public walk-in pages: no login (the secret code in the link is the key).
  { path: routes.boardScreen, element: <PublicBoardPage /> },
  { path: routes.ticketStatus, element: <PublicTicketPage /> },
  { element: <PublicOnlyRoute />, children: [{ path: routes.login, element: <LoginRoute /> }] },
  { element: <AuthenticatedRoute />, children: [{ element: <AuthenticatedLayout />, children: [
    { index: true, element: <Suspense fallback={<div className="dashboard-route-loading" role="status">Loading your hospital workspace…</div>}><DashboardPage /></Suspense> },
    { element: <SystemSuperuserRoute />, children: [{ path: routes.access, element: <AdministrationPage /> }] },
    { element: <SystemSuperuserRoute />, children: [{ path: routes.facilities, element: <FacilityManagementPage /> }] },
    { element: <ModuleRoute module="admin" />, children: [
      { element: <AdminFeatureAccessRoute />, children: [{ path: routes.modules, element: <AdministrationPage /> }] },
      { element: <PermissionRoute permission="admin.read" />, children: [{ path: routes.matrix, element: <AdministrationPage /> }] },
      { element: <PermissionRoute permission="admin.read" />, children: [
        { element: <SystemSuperuserRoute />, children: [{ path: routes.permissionHistory, element: <AuditWorkspacePage kind="history" /> }] },
        { element: <FacilityAuditRoute />, children: [{ path: routes.securityEvents, element: <AuditWorkspacePage kind="events" /> }] },
      ] },
      { element: <PermissionRoute permission="admin.write" />, children: [{ path: routes.staff, element: <AdministrationPage /> }] },
      { element: <PermissionRoute permission="admin.write" />, children: [{ path: routes.staffCreate, element: <AdministrationPage /> }] },
      { element: <PermissionRoute permission="admin.write" />, children: [{ path: routes.staffProfile, element: <AdministrationPage /> }] },
      { element: <PermissionRoute permission="admin.write" />, children: [{ path: routes.doctors, element: <DoctorSetupPage scope="facility" /> }] },
      { element: <PermissionRoute permission="admin.write" />, children: [{ path: routes.doctorSetupWorkflow, element: <DoctorSetupPage scope="facility" /> }] },

    ] },
    { element: <ModuleRoute module="registration" />, children: [
      { element: <PermissionRoute permission="registration.read" />, children: [
        { element: <PermissionRoute permission="registration.write" />, children: [{ path: routes.patientRegister, element: <PatientRegistrationPage /> }] },
      ] },
      { element: <PatientAccessRoute />, children: [{ path: routes.patientAccess, element: <PatientAccessPage /> }] },
      { element: <PermissionRoute permission="registration.read" />, children: [{ path: routes.patientDirectory, element: <PatientDirectoryPage /> }] },
      { element: <PermissionRoute permission="registration.read" />, children: [{ path: "/patients/duplicates", element: <PatientDuplicatesPage /> }] },
      { element: <PermissionRoute permission="registration.read" />, children: [{ path: routes.patientSearch, element: <PatientSearchPage /> }] },
      { element: <PermissionRoute permission="registration.read" />, children: [{ path: routes.patientProfile, element: <PatientProfilePage /> }] },
    ] },
    { element: <ModuleRoute module="appointments" />, children: [{ element: <PermissionRoute permission="appointments.read" />, children: [{ path: routes.appointments, element: <AppointmentManagementPage /> }, { element: <PermissionRoute permission="appointments.write" />, children: [{ path: routes.appointmentBook, element: <AppointmentManagementPage mode="book" /> }] }] }] },
    { element: <OwnClinicSessionsRoute />, children: [{ path: routes.myClinicSessions, element: <MyClinicSessionsPage /> }] },
    { path: "/laboratory", element: <LabWorkspace />, children: [
      { index: true, element: <LabOverview /> },
      { path: "catalogue", element: <LabCatalogue /> },
      { path: "orders", element: <LabOrders /> },
      { path: "collection", element: <LabCollection /> },
      { path: "receiving", element: <LabReceiving /> },
      { path: "worklist", element: <LabWorklist /> },
      { path: "review", element: <LabReview /> },
      { path: "analyzer", element: <LabAnalyzerInbox /> },
      { path: "devices", element: <LabAnalyzerDevices /> },
      { path: "critical", element: <LabCritical /> },
      { path: "reports", element: <LabReports /> },
    ] },
    { element: <ModuleRoute module="queue" />, children: [
      { element: <QueuePermissionRoute permission="queue.read" />, children: [{ path: routes.walkIn, element: <WalkInDeskPage /> }] },
      { element: <QueuePermissionRoute permission="emr.write" />, children: [{ path: routes.myQueue, element: <DoctorQueuePage /> }] },
      { element: <QueuePermissionRoute permission="admin.write" />, children: [{ path: routes.boards, element: <BoardsAdminPage /> }] },
    ] },
    { element: <ModuleRoute module="emr" />, children: [
      { element: <PermissionRoute permission="emr.read" />, children: [{ path: routes.visit, element: <VisitPage /> }] },
    ] },
    { element: <EmergencyRoute />, children: [
      { path: routes.emergency, element: <EmergencyPage /> },
      { element: <PermissionRoute permission="emergency.read" />, children: [{ path: routes.emergencyVisit, element: <EmergencyVisitPage /> }] },
    ] },
    { element: <InpatientsRoute />, children: [
      { path: routes.inpatients, element: <InpatientsPage /> },
      { element: <PermissionRoute permission="ipd.read" />, children: [{ path: routes.admission, element: <AdmissionPage /> }] },
    ] },
    { element: <NursingRoute />, children: [{ path: routes.nursing, element: <NursingPage /> }] },
    { element: <ModuleRoute module="billing" />, children: [
      { element: <PermissionRoute permission="billing.read" />, children: [
        { path: routes.billing, element: <BillingPage /> },
        { path: routes.billingAccount, element: <BillingAccountPage /> },
        { path: routes.billingInvoice, element: <BillingInvoicePage /> },
      ] },
    ] },
    { element: <ModuleRoute module="cashier" />, children: [
      { element: <PermissionRoute permission="cashier.read" />, children: [{ path: routes.cashier, element: <CashierPage /> }] },
    ] },
    { element: <ClaimsRoute />, children: [{ path: routes.claims, element: <ClaimsPage /> }] },
    { element: <FinanceRoute />, children: [{ path: routes.finance, element: <FinancePage /> }] },
    { element: <ReportsRoute />, children: [{ path: routes.reports, element: <ReportsPage /> }] },
    { element: <TheatreRoute />, children: [
      { path: routes.theatre, element: <TheatrePage /> },
      { element: <PermissionRoute permission="ot.read" />, children: [{ path: routes.operation, element: <OperationPage /> }] },
    ] },
    { element: <IcuRoute />, children: [
      { path: routes.icu, element: <IcuPage /> },
      { element: <PermissionRoute permission="icu.read" />, children: [{ path: routes.icuFlowsheet, element: <FlowsheetPage /> }] },
    ] },
    { element: <MicrobiologyRoute />, children: [{ path: routes.microbiology, element: <MicrobiologyPage /> }] },
    { element: <RadiologyRoute />, children: [{ path: routes.radiology, element: <RadiologyPage /> }] },
    { element: <BloodBankRoute />, children: [{ path: routes.bloodBank, element: <BloodBankPage /> }] },
    { element: <HrRoute />, children: [{ path: routes.hr, element: <HrPage /> }] },
    { element: <ModuleRoute module="call_centre" />, children: [
      { element: <PermissionRoute permission="call_centre.read" />, children: [{ path: routes.callCentre, element: <CallCentrePage /> }] },
    ] },
    { element: <ModuleRoute module="stores" />, children: [
      { element: <PermissionRoute permission="stores.read" />, children: [{ path: routes.stores, element: <StoresWorkspacePage /> }] },
    ] },
    { element: <ModuleRoute module="pharmacy" />, children: [
      { element: <PermissionRoute permission="pharmacy.read" />, children: [{ path: routes.pharmacy, element: <PharmacyWorkspacePage /> }] },
    ] },
    { element: <ModuleRoute module="narcotics" />, children: [
      { element: <PermissionRoute permission="narcotics.read" />, children: [{ path: routes.narcotics, element: <NarcoticsPage /> }] },
    ] },
    { element: <SupportRoute />, children: [{ path: routes.support, element: <SupportWorkspacePage /> }] },
    { element: <PlatformRoute />, children: [
      { path: routes.platform, element: <PlatformWorkspacePage /> },
    ] },
    { element: <OwnPractitionerSetupRoute />, children: [
      { path: routes.myClinicalSetup, element: <DoctorSetupPage scope="self" /> },
      { path: routes.myClinicalSetupWorkflow, element: <DoctorSetupPage scope="self" /> },
    ] },
    { path: routes.changePassword, element: <PasswordChangeRequiredPage /> },
    { path: routes.unauthorized, element: <UnauthorizedPage /> },
    { path: routes.notFound, element: <NotFoundPage /> },
  ] }] },
]);
