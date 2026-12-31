import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { Check, Settings2 } from "lucide-react";
import { useI18n, type CalendarMode, type LocaleCode } from "../shared/i18n/I18nProvider";

export type DisplayScale = "90" | "100" | "110";
type Option = { value: string; label: string; detail?: string };
type Group = { label: string; value: string; options: Option[]; onChange: (value: string) => void; className?: string };

const scales = (small: string, large: string): Option[] => [
  { value: "90", label: small, detail: "90%" }, { value: "100", label: "Default", detail: "100%" }, { value: "110", label: large, detail: "110%" },
];

/** Settings people change rarely, kept behind one button so the top bar stays a single line on every screen. */
export default function DisplayMenu({ textScale, pageScale, onScale, department }: {
  textScale: DisplayScale; pageScale: DisplayScale; onScale: (kind: "text" | "page", value: DisplayScale) => void;
  /** Shown here on phones, where the top bar has no room for it. */
  department?: { value: string; options: Option[]; onChange: (value: string) => void };
}) {
  const { locale, setLocale, calendarMode, setCalendarMode, t } = useI18n();
  const groups: Group[] = [
    ...(department ? [{ label: "Department", className: "menu-department", ...department }] : []),
    { label: t("app.language"), value: locale, onChange: value => setLocale(value as LocaleCode),
      options: [{ value: "en", label: "English" }, { value: "ne", label: "नेपाली" }] },
    { label: t("app.calendar"), value: calendarMode, onChange: value => setCalendarMode(value as CalendarMode),
      options: [{ value: "both", label: t("app.calendarBoth") }, { value: "bs", label: t("app.calendarBs") }, { value: "ad", label: t("app.calendarAd") }] },
    { label: "Text size", value: textScale, onChange: value => onScale("text", value as DisplayScale), options: scales("Smaller", "Larger") },
    { label: "Page zoom", value: pageScale, onChange: value => onScale("page", value as DisplayScale), options: scales("Zoom out", "Zoom in") },
  ];
  return <DropdownMenu.Root>
    <DropdownMenu.Trigger asChild>
      <button className="display-trigger" type="button" aria-label="Language and display settings" title="Language and display settings"><Settings2 size={18} /></button>
    </DropdownMenu.Trigger>
    <DropdownMenu.Portal><DropdownMenu.Content className="display-dropdown" align="end" sideOffset={9}>
      {groups.map((group, index) => <div key={group.label} className={group.className}>
        {index > 0 && !groups[index - 1].className && <DropdownMenu.Separator className="profile-separator" />}
        <DropdownMenu.Label className="display-setting-label">{group.label}</DropdownMenu.Label>
        <DropdownMenu.RadioGroup value={group.value} onValueChange={group.onChange} className="display-options">
          {group.options.map(option => <DropdownMenu.RadioItem className="display-option" key={option.value} value={option.value}>
            <span>{option.label}</span>{option.detail && <small>{option.detail}</small>}
            <DropdownMenu.ItemIndicator className="display-check"><Check size={16} /></DropdownMenu.ItemIndicator>
          </DropdownMenu.RadioItem>)}
        </DropdownMenu.RadioGroup>
      </div>)}
    </DropdownMenu.Content></DropdownMenu.Portal>
  </DropdownMenu.Root>;
}
