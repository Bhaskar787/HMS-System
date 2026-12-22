import type { ReactNode } from "react";
import { CalendarDays, ShieldCheck, UserRound } from "lucide-react";

export function AuthLayout({ children, panelClass, footerLabel = "Authorized staff only" }: {
  children: ReactNode; panelClass?: string; footerLabel?: string;
}) {
  return (
    <main className="auth-screen">
      <section className="auth-story" aria-label="Hospital Management System">
        <div className="auth-brand">
          <span className="auth-brand-mark" aria-hidden="true">
            <svg viewBox="0 0 40 40" fill="none"><rect width="40" height="40" rx="13" fill="currentColor" /><path d="M18 9h4v9h9v4h-9v9h-4v-9H9v-4h9V9Z" fill="#123B47" /></svg>
          </span>
          <span><strong>HMS</strong><small>Hospital Management System</small></span>
        </div>
        <div className="auth-story-copy">
          <span className="auth-kicker"><span /> CONNECTED CARE OPERATIONS</span>
          <h1>One place for every step of care.</h1>
          <p>Bring your teams together around a clear patient record, coordinated appointments, and secure access at every facility.</p>
        </div>
        <div className="auth-preview" aria-hidden="true">
          <div className="preview-topline"><span className="preview-dot" /> ONE CONNECTED WORKSPACE<span className="preview-date">SECURE STAFF ACCESS</span></div>
          <div className="preview-row"><span className="preview-icon"><UserRound size={17} strokeWidth={1.8}/></span><span><strong>Patient access</strong><small>Registration and records</small></span><span className="preview-check" aria-hidden="true">✓</span></div>
          <div className="preview-row"><span className="preview-icon"><CalendarDays size={17} strokeWidth={1.8}/></span><span><strong>Appointments</strong><small>Schedules and queues</small></span><span className="preview-count">P1</span></div>
          <div className="preview-row preview-row-muted"><span className="preview-icon"><ShieldCheck size={18} strokeWidth={1.8}/></span><span><strong>Secure by role</strong><small>Access matched to your work</small></span><span className="preview-check" aria-hidden="true">✓</span></div>
        </div>
        <p className="auth-story-footer">BUILT FOR THE PEOPLE WHO CARE FOR PEOPLE</p>
      </section>

      <section className={`auth-panel ${panelClass ?? ""}`}>
        <div className="auth-mobile-brand">
          <span className="auth-brand-mark" aria-hidden="true"><svg viewBox="0 0 40 40" fill="none"><rect width="40" height="40" rx="13" fill="currentColor" /><path d="M18 9h4v9h9v4h-9v9h-4v-9H9v-4h9V9Z" fill="#123B47" /></svg></span>
          <span><strong>HMS</strong><small>Hospital Management System</small></span>
        </div>
        <div className="auth-form-wrap">{children}</div>
        <footer className="auth-footer"><span>© 2026 Hospital Management System</span><span>{footerLabel}</span></footer>
      </section>
    </main>
  );
}
