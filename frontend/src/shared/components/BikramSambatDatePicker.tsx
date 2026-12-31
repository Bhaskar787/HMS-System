import { useMemo, useState } from "react";
import { Calendar } from "lucide-react";
import { useI18n } from "../i18n/I18nProvider";
import {
  BS_MAX_YEAR, BS_MIN_YEAR, BS_MONTH_NAMES_EN, BS_MONTH_NAMES_NE,
  BS_WEEKDAYS_EN, BS_WEEKDAYS_NE, adIsoToBs, bsMonthFirstWeekday, bsToAdIso,
  daysInBsMonth, formatBsDate, todayAdIso, toNepaliDigits,
} from "../nepali/bikramSambat";

type Props = {
  value: string;
  onChange: (adIso: string) => void;
  id?: string;
  required?: boolean;
  disabled?: boolean;
  allowClear?: boolean;
  "aria-label"?: string;
};

export function BikramSambatDatePicker({
  value,
  onChange,
  id,
  required,
  disabled,
  allowClear = true,
  "aria-label": ariaLabel,
}: Props) {
  const { locale, calendarMode, t } = useI18n();
  const [open, setOpen] = useState(false);

  const activeBs = useMemo(() => {
    const parsed = adIsoToBs(value || todayAdIso());
    return parsed ?? { year: 2083, month: 9, day: 16 };
  }, [value]);

  const [viewYear, setViewYear] = useState<number>(activeBs.year);
  const [viewMonth, setViewMonth] = useState<number>(activeBs.month);

  function toggleOpen() {
    if (disabled) return;
    if (!open) {
      setViewYear(activeBs.year);
      setViewMonth(activeBs.month);
    }
    setOpen((prev) => !prev);
  }

  const monthDays = daysInBsMonth(viewYear, viewMonth);
  const firstWeekday = bsMonthFirstWeekday(viewYear, viewMonth);
  const monthNames = locale === "ne" ? BS_MONTH_NAMES_NE : BS_MONTH_NAMES_EN;
  const weekdays = locale === "ne" ? BS_WEEKDAYS_NE : BS_WEEKDAYS_EN;
  const cells = Array.from({ length: firstWeekday + monthDays }, (_, idx) =>
    idx < firstWeekday ? null : idx - firstWeekday + 1
  );

  function selectDay(day: number) {
    const iso = bsToAdIso(viewYear, viewMonth, day);
    if (iso) onChange(iso);
    setOpen(false);
  }

  const years = useMemo(
    () => Array.from({ length: BS_MAX_YEAR - BS_MIN_YEAR + 1 }, (_, i) => BS_MIN_YEAR + i),
    [],
  );

  return (
    <div style={{ position: "relative", display: "grid", gap: 4 }}>
      <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
        <input
          id={id}
          type="date"
          className="text-input"
          value={value}
          required={required}
          disabled={disabled}
          aria-label={ariaLabel}
          onChange={(e) => onChange(e.target.value)}
          style={{ flex: 1 }}
        />
        <button
          type="button"
          className="button button-secondary"
          disabled={disabled}
          onClick={toggleOpen}
          title={t("date.pickBs")}
          aria-expanded={open}
          style={{ display: "inline-flex", alignItems: "center", gap: 4, paddingInline: 10 }}
        >
          <Calendar size={15} />
          <span>{locale === "ne" ? "बि.सं." : "BS"}</span>
        </button>
      </div>
      {calendarMode !== "ad" && value && (
        <span className="hint" style={{ fontSize: "0.78rem" }}>
          {formatBsDate(value, locale)}
        </span>
      )}
      {open && (
        <div
          role="dialog"
          aria-label={t("date.pickBs")}
          style={{
            position: "absolute",
            top: "100%",
            left: 0,
            zIndex: 40,
            marginTop: 4,
            width: 280,
            background: "var(--surface, #fff)",
            border: "1px solid var(--border, #cbd5e1)",
            borderRadius: 10,
            padding: 10,
            boxShadow: "0 10px 28px rgba(15, 23, 42, 0.16)",
          }}
        >
          <div style={{ display: "flex", gap: 6, marginBottom: 8 }}>
            <select
              aria-label={t("date.month")}
              className="select-input"
              value={viewMonth}
              onChange={(e) => setViewMonth(Number(e.target.value))}
              style={{ flex: 1 }}
            >
              {monthNames.map((label, idx) => (
                <option key={label} value={idx + 1}>{label}</option>
              ))}
            </select>
            <select
              aria-label={t("date.year")}
              className="select-input"
              value={viewYear}
              onChange={(e) => setViewYear(Number(e.target.value))}
              style={{ width: 92 }}
            >
              {years.map((y) => (
                <option key={y} value={y}>{locale === "ne" ? toNepaliDigits(y) : y}</option>
              ))}
            </select>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(7, 1fr)", gap: 2, textAlign: "center", fontSize: "0.74rem", fontWeight: 600, marginBottom: 4 }}>
            {weekdays.map((wd) => <div key={wd}>{wd}</div>)}
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(7, 1fr)", gap: 2 }}>
            {cells.map((day, idx) => {
              if (day === null) return <span key={`empty-${idx}`} />;
              const cellIso = bsToAdIso(viewYear, viewMonth, day);
              const isSelected = cellIso === value;
              return (
                <button
                  key={day}
                  type="button"
                  onClick={() => selectDay(day)}
                  style={{
                    padding: "5px 0",
                    borderRadius: 6,
                    border: "none",
                    cursor: "pointer",
                    fontSize: "0.82rem",
                    background: isSelected ? "var(--accent, #0f766e)" : "transparent",
                    color: isSelected ? "#fff" : "inherit",
                    fontWeight: isSelected ? 700 : 400,
                  }}
                >
                  {locale === "ne" ? toNepaliDigits(day) : day}
                </button>
              );
            })}
          </div>
          <div style={{ display: "flex", justifyContent: "space-between", marginTop: 8, paddingTop: 6, borderTop: "1px solid var(--border, #e2e8f0)" }}>
            <button type="button" className="button button-quiet" onClick={() => { onChange(todayAdIso()); setOpen(false); }}>
              {t("common.today")}
            </button>
            <div style={{ display: "flex", gap: 4 }}>
              {allowClear && !required && (
                <button type="button" className="button button-quiet" onClick={() => { onChange(""); setOpen(false); }}>
                  {t("common.clear")}
                </button>
              )}
              <button type="button" className="button button-quiet" onClick={() => setOpen(false)}>
                {t("common.cancel")}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
