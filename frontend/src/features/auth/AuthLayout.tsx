import type { ReactNode } from "react";
import LanguageSwitch from "../../shared/i18n/LanguageSwitch";

const hospitalName = import.meta.env.VITE_HOSPITAL_NAME || "Carepoint";

export function AuthLayout({ children }: { children: ReactNode }) {
  return <main className="auth-screen">
    <div className="auth-brand">
      <svg viewBox="0 0 40 40" aria-hidden="true"><rect width="40" height="40" rx="12" /><path d="M18 9h4v9h9v4h-9v9h-4v-9H9v-4h9z" /></svg>
      <strong>{hospitalName}</strong>
    </div>
    <section className="auth-card">{children}</section>
    <LanguageSwitch />
  </main>;
}
