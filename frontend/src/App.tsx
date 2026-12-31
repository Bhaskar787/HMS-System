import { Suspense } from "react";
import { RouterProvider } from "react-router-dom";
import { AuthProvider } from "./features/auth/AuthProvider";
import { router } from "./app/router";
import { Toaster } from "sonner";
import { PortalProvider } from "./features/portal/PortalProvider";
import { I18nProvider } from "./shared/i18n/I18nProvider";
import "./App.css";
import "./styles/components.css";
import "./styles/shell.css";
import "./features/portal/portal.css";
import "./features/auth/auth.css";

export default function App() {
  return <I18nProvider><AuthProvider><PortalProvider><Suspense fallback={<main role="status" className="shell">Loading workspace…</main>}><RouterProvider router={router} /></Suspense><Toaster position="top-right" richColors closeButton duration={4500} /></PortalProvider></AuthProvider></I18nProvider>;
}
