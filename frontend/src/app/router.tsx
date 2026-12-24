/* eslint-disable react-refresh/only-export-components */
import { createBrowserRouter, useLocation, useNavigate } from "react-router-dom";
import { lazy, Suspense, useState } from "react";
import LoginPage from "../features/auth/LoginPage";
import { useAuth } from "../features/auth/AuthProvider";
import { AdministrationPage } from "../features/administration";
import DoctorSetupPage from "../features/administration/pages/DoctorSetupPage";
import PatientRegistrationPage from "../features/patients/pages/PatientRegistrationPage";
import PatientSearchPage from "../features/patients/pages/PatientSearchPage";
import PatientProfilePage from "../features/patients/pages/PatientProfilePage";
import PatientDirectoryPage from "../features/patients/pages/PatientDirectoryPage";
import AppointmentManagementPage from "../features/scheduling/AppointmentManagementPage";
import WalkInDeskPage from "../features/queue/WalkInDeskPage";
import DoctorQueuePage from "../features/queue/DoctorQueuePage";
import PublicBoardPage from "../features/queue/PublicBoardPage";
import PublicTicketPage from "../features/queue/PublicTicketPage";
import BoardsAdminPage from "../features/queue/BoardsAdminPage";
import AuthenticatedLayout from "./AuthenticatedLayout";
import { AdminFeatureAccessRoute, AuthenticatedRoute, ModuleRoute, OwnPractitionerSetupRoute, PermissionRoute, PublicOnlyRoute, SystemSuperuserRoute } from "./RouteGuards";
import { NotFoundPage, PasswordChangeRequiredPage, PasswordSetupPage, UnauthorizedPage } from "./Pages";
import FacilityManagementPage from "../features/administration/pages/FacilityManagementPage";
import { routes } from "./routePaths";
import { PortalAppointmentsPage, PortalBookingPage, PortalGuard, PortalHomePage } from "../features/portal/PortalPages";

const DashboardPage = lazy(() => import("./DashboardPage"));

function LoginRoute() {
  const { signIn, facility, updateFacility } = useAuth();
  const [error, setError] = useState<string | null>(null);
  const location = useLocation();
  const [audience, setAudience] = useState<"staff" | "patient">(() => (location.state as { audience?: string } | null)?.audience === "patient" ? "patient" : "staff");
  const from = (location.state as { from?: { pathname?: string } } | null)?.from?.pathname;
  const navigate = useNavigate();
  return <LoginPage facility={facility} audience={audience} onAudienceChange={setAudience} externalError={error} onFacilityChange={updateFacility} onSubmit={async (username, password) => { try { await signIn(username, password, facility); navigate(from ?? routes.home, { replace: true }); } catch (reason) { setError(reason instanceof Error ? reason.message : "Login failed"); throw reason; } }} />;
}

export const router = createBrowserRouter([
  { path: routes.portal, element: <PortalGuard />, children: [
    { index: true, element: <PortalHomePage /> },
    { path: "book", element: <PortalBookingPage /> },
    { path: "appointments", element: <PortalAppointmentsPage /> },
  ] },
  { path: routes.setupPassword, element: <PasswordSetupPage /> },
    // Public walk-in pages: no login (the secret code in the link is the key).
  { path: routes.boardScreen, element: <PublicBoardPage /> },
  { path: routes.ticketStatus, element: <PublicTicketPage /> },

  { element: <PublicOnlyRoute />, children: [{ path: routes.login, element: <LoginRoute /> }] },
  { element: <AuthenticatedRoute />, children: [{ element: <AuthenticatedLayout />, children: [
    { index: true, element: <Suspense fallback={<main className="dashboard-route-loading" role="status">Loading your hospital workspace…</main>}><DashboardPage /></Suspense> },
    { element: <SystemSuperuserRoute />, children: [{ path: routes.facilities, element: <FacilityManagementPage /> }] },
    { element: <ModuleRoute module="admin" />, children: [
      { element: <AdminFeatureAccessRoute />, children: [{ path: routes.modules, element: <AdministrationPage /> }] },
      { element: <PermissionRoute permission="admin.read" />, children: [{ path: routes.matrix, element: <AdministrationPage /> }] },
      { element: <PermissionRoute permission="admin.write" />, children: [{ path: routes.staff, element: <AdministrationPage /> }] },
      { element: <PermissionRoute permission="admin.write" />, children: [{ path: routes.staffCreate, element: <AdministrationPage /> }] },
      { element: <PermissionRoute permission="admin.write" />, children: [{ path: routes.staffProfile, element: <AdministrationPage /> }] },
      { element: <PermissionRoute permission="admin.write" />, children: [{ path: routes.doctors, element: <DoctorSetupPage scope="facility" /> }] },
      { element: <PermissionRoute permission="admin.write" />, children: [{ path: routes.doctorSetupWorkflow, element: <DoctorSetupPage scope="facility" /> }] },
      { path: routes.access, element: <AdministrationPage /> },
    ] },
    { element: <ModuleRoute module="registration" />, children: [
      { element: <PermissionRoute permission="registration.read" />, children: [
        { element: <PermissionRoute permission="registration.write" />, children: [{ path: routes.patientRegister, element: <PatientRegistrationPage /> }] },
      ] },
      { element: <PermissionRoute permission="registration.read" />, children: [{ path: routes.patientDirectory, element: <PatientDirectoryPage /> }] },
      { element: <PermissionRoute permission="registration.read" />, children: [{ path: routes.patientSearch, element: <PatientSearchPage /> }] },
      { element: <PermissionRoute permission="registration.read" />, children: [{ path: routes.patientProfile, element: <PatientProfilePage /> }] },
    ] },
    { element: <ModuleRoute module="appointments" />, children: [{ element: <PermissionRoute permission="appointments.read" />, children: [{ path: routes.appointments, element: <AppointmentManagementPage /> }] }] },
    { element: <ModuleRoute module="queue" />, children: [
      { element: <PermissionRoute permission="queue.read" />, children: [{ path: routes.walkIn, element: <WalkInDeskPage /> }] },
      { element: <PermissionRoute permission="emr.write" />, children: [{ path: routes.myQueue, element: <DoctorQueuePage /> }] },
      { element: <PermissionRoute permission="admin.write" />, children: [{ path: routes.boards, element: <BoardsAdminPage /> }] },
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
