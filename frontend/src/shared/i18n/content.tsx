/* eslint-disable react-refresh/only-export-components */
/* Looks up page text in Nepali. The build adds these calls (see i18n/transform.mjs); pages are written in plain English. */
import { Fragment, createElement, useSyncExternalStore, type ReactNode } from "react";

let words: Record<string, string> = {};
let nepali = false;
const listeners = new Set<() => void>();

/** Page text, plus the status words and error messages the server sends. */
async function nepaliWords(): Promise<Record<string, string>> {
  const [page, server] = await Promise.all([import("./locales/ne-content.json"), import("./locales/ne-server.json")]);
  return { ...server.default, ...page.default };
}

/** Loads the Nepali text only when someone chooses Nepali. */
export async function loadContent(locale: "en" | "ne"): Promise<void> {
  const next = locale === "ne" ? await nepaliWords() : {};
  words = next;
  nepali = locale === "ne";
  listeners.forEach((listener) => listener());
}

const names = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((match) => match[1]);

/** English in, Nepali out. Text without a translation stays in English. */
export function tr(key: string, values?: unknown[]): string {
  const text = words[key] ?? key;
  if (!values) return text;
  const order = names(key);
  return text.replace(/\{(\w+)\}/g, (all, name: string) => { const at = order.indexOf(name); return at < 0 ? all : String(values[at]); });
}

/** The same for text with values or links inside it, which Nepali may put in another order. */
export function trNodes(key: string, values: ReactNode[]): ReactNode {
  const order = names(key);
  return createElement(Fragment, null, ...(words[key] ?? key).split(/(\{\w+\})/).map((part) => {
    const at = order.indexOf(/^\{(\w+)\}$/.exec(part)?.[1] ?? "");
    return at < 0 ? part : values[at];
  }));
}

/** Fixed status words and error messages from the server. Anything not in the list is shown as it is. */
export function trStatus<T>(value: T): T | string {
  if (typeof value !== "string") return value;
  return words[`status:${value.replaceAll("_", " ").toLowerCase()}`] ?? words[value] ?? value;
}

/** A word in a badge: "Open" there means still open, not a button that opens something. */
export const trState = (key: string, values?: unknown[]) => words[`status:${key.toLowerCase()}`] ?? tr(key, values);

/** English plural endings have no place in a Nepali sentence. */
export const trEnding = (ending: string) => nepali ? "" : ending;

/** Text in tables that are built once: read again each time, so it follows the chosen language. */
export function trLazy<T extends unknown[]>(list: T, at: number[]): T {
  for (const index of at) {
    const english = list[index] as string;
    Object.defineProperty(list, index, { enumerable: true, configurable: true, get: () => tr(english) });
  }
  return list;
}

const MONTHS = ["जनवरी", "फेब्रुअरी", "मार्च", "अप्रिल", "मे", "जुन", "जुलाई", "अगस्ट", "सेप्टेम्बर", "अक्टोबर", "नोभेम्बर", "डिसेम्बर"];
const DAYS: Record<string, string> = { Sun: "आइतबार", Mon: "सोमबार", Tue: "मङ्गलबार", Wed: "बुधबार", Thu: "बिहिबार", Fri: "शुक्रबार", Sat: "शनिबार" };
const MONTH_KEYS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Dates with month and weekday names in the chosen language. Digits stay 0-9 in both.
 * The names are written here because Chrome has no Nepali dates of its own and falls back to English. */
export function dateFormat(english: string | undefined, options: Intl.DateTimeFormatOptions): Pick<Intl.DateTimeFormat, "format"> {
  return { format: (date) => {
    if (!nepali) return new Intl.DateTimeFormat(english, options).format(date);
    return new Intl.DateTimeFormat("en-GB", options).formatToParts(date).map(({ type, value }) =>
      type === "month" ? MONTHS[MONTH_KEYS.indexOf(value.slice(0, 3))] ?? value : type === "weekday" ? DAYS[value.slice(0, 3)] ?? value : value).join("");
  } };
}

const subscribe = (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; };
/** Redraws a component when the language changes. */
export function useContentLanguage(): void { useSyncExternalStore(subscribe, () => words); }

/** Text in elements created before the app starts, such as routes. */
export function Tr({ k, v }: { k: string; v?: ReactNode[] }) { useContentLanguage(); return trNodes(k, v ?? []); }
