import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import enMessages from "./locales/en.json";
import neMessages from "./locales/ne.json";
import { loadContent } from "./content";
import { adIsoToBs, formatBsDate } from "../nepali/bikramSambat";

export type LocaleCode = "en" | "ne";
export type CalendarMode = "both" | "bs" | "ad";

const DICTS: Record<LocaleCode, Record<string, string>> = {
  en: enMessages,
  ne: neMessages,
};

// Direct label map so sidebar navigation, headings, and common actions translate cleanly across workspaces.
const UI_LABEL_MAP: Record<string, string> = {
  "Home": "nav.home",
  "Patient care": "nav.groupPatientCare",
  "Billing": "nav.groupBilling",
  "Pharmacy & supply": "nav.groupSupply",
  "Laboratory": "nav.groupLab",
  "Reports": "nav.groupReports",
  "Support": "nav.groupSupport",
  "My setup": "nav.groupOwn",
  "Administration": "nav.groupAdmin",
  "Platform & AI": "nav.groupPlatform",
  "System": "nav.groupSystem",
  "Register patient": "nav.registerPatient",
  "Department access": "nav.departmentAccess",
  "Patients": "nav.patients",
  "Appointments": "nav.appointments",
  "My walk-in queue": "nav.myQueue",
  "Walk-in tickets": "nav.walkIn",
  "Call centre": "nav.callCentre",
  "Emergency": "nav.emergency",
  "Inpatients": "nav.inpatients",
  "Nursing": "nav.nursing",
  "Operating theatre": "nav.theatre",
  "Intensive care": "nav.icu",
  "My clinic hours": "nav.myClinicHours",
  "My practitioner setup": "nav.myPractitionerSetup",
  "Feature modules": "nav.featureModules",
  "Roles & permissions": "nav.rolesPermissions",
  "Staff directory": "nav.staffDirectory",
  "Doctor setup": "nav.doctorSetup",
  "Waiting-hall boards": "nav.boards",
  "Microbiology & tissue": "nav.microbiology",
  "Radiology & PACS": "nav.radiology",
  "Blood bank": "nav.bloodBank",
  "HR, rosters & payroll": "nav.hr",
  "Pharmacy": "nav.pharmacy",
  "Controlled drugs": "nav.narcotics",
  "Stores & stock": "nav.stores",
  "Cashier": "nav.cashier",
  "Insurance claims": "nav.claims",
  "Accounts & GL": "nav.finance",
  "Reports & HMIS": "nav.reports",
  "Support services": "nav.support",
  "Platform workspace": "nav.platformWorkspace",
  "Hospital facilities": "nav.hospitalFacilities",
  "My access": "nav.myAccess",
};

type I18nContextValue = {
  locale: LocaleCode;
  setLocale: (next: LocaleCode) => void;
  calendarMode: CalendarMode;
  setCalendarMode: (next: CalendarMode) => void;
  t: (key: string, vars?: Record<string, string | number>) => string;
  translateLabel: (englishText: string) => string;
  formatDualDate: (adIso: string) => string;
};

// eslint-disable-next-line react-refresh/only-export-components
export const savedLocale = (): LocaleCode => readPref("hms-locale", ["en", "ne"] as const, "en");

function readPref<T extends string>(key: string, allowed: readonly T[], fallback: T): T {
  try {
    const raw = window.localStorage.getItem(key) as T | null;
    return raw && allowed.includes(raw) ? raw : fallback;
  } catch {
    return fallback;
  }
}

const I18nContext = createContext<I18nContextValue>({
  locale: "en",
  setLocale: () => undefined,
  calendarMode: "both",
  setCalendarMode: () => undefined,
  t: (key) => enMessages[key as keyof typeof enMessages] ?? key,
  translateLabel: (text) => text,
  formatDualDate: (adIso) => adIso,
});

export function I18nProvider({ children }: { children: ReactNode }) {
  const [locale, setLocaleState] = useState<LocaleCode>(savedLocale);
  const [calendarMode, setCalendarModeState] = useState<CalendarMode>(() => readPref("hms-calendar-mode", ["both", "bs", "ad"] as const, "both"));

  useEffect(() => {
    if (typeof document !== "undefined") {
      document.documentElement.lang = locale;
    }
  }, [locale]);

  function setLocale(next: LocaleCode) {
    setLocaleState(next);
    // Offline before the first use of Nepali: the menu changes and page text stays in English.
    void loadContent(next).catch(() => undefined);
    try { window.localStorage.setItem("hms-locale", next); } catch { /* ignore */ }
  }

  function setCalendarMode(next: CalendarMode) {
    setCalendarModeState(next);
    try { window.localStorage.setItem("hms-calendar-mode", next); } catch { /* ignore */ }
  }

  const value = useMemo<I18nContextValue>(() => ({
    locale,
    setLocale,
    calendarMode,
    setCalendarMode,
    t: (key, vars) => {
      let text = DICTS[locale][key] ?? DICTS.en[key] ?? key;
      if (vars) {
        for (const [k, v] of Object.entries(vars)) {
          text = text.replaceAll(`{${k}}`, String(v));
        }
      }
      return text;
    },
    translateLabel: (englishText) => {
      if (locale === "en") return englishText;
      const key = UI_LABEL_MAP[englishText];
      return key ? (DICTS[locale][key] ?? englishText) : englishText;
    },
    formatDualDate: (adIso) => {
      if (!adIso) return "—";
      const bsText = formatBsDate(adIso, locale, false);
      if (calendarMode === "ad") return adIso;
      if (calendarMode === "bs") return bsText;
      return adIsoToBs(adIso) ? `${bsText} / ${adIso}` : adIso;
    },
  }), [locale, calendarMode]);

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function useI18n() {
  return useContext(I18nContext);
}
