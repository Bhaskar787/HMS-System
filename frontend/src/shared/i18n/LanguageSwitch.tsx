import { useI18n } from "./I18nProvider";

/** One button naming the other language in that language, for screens without the display menu. */
export default function LanguageSwitch() {
  const { locale, setLocale } = useI18n();
  const next = locale === "ne" ? "en" : "ne";
  return <button type="button" className="language-switch" lang={next} onClick={() => setLocale(next)}>{next === "ne" ? "नेपाली" : "English"}</button>;
}
