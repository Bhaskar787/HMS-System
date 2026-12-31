/* Usage: node i18n/keys.mjs   Lists text that has no Nepali yet, and Nepali nothing uses any more. */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { translatable, translateSource } from "./transform.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

/** Every piece of English the build translates, with the files that use it. */
export function collectKeys() {
  const keys = new Map();
  for (const name of fs.readdirSync(path.join(root, "src"), { recursive: true }).sort()) {
    const file = path.join(root, "src", name);
    if (translatable(file)) translateSource(fs.readFileSync(file, "utf8"), file, (key) => keys.set(key, (keys.get(key) ?? new Set()).add(`src/${name}`)));
  }
  return keys;
}
export const readLocale = (name) => JSON.parse(fs.readFileSync(path.join(root, "src/shared/i18n/locales", name), "utf8"));

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const keys = collectKeys(), nepali = readLocale("ne-content.json");
  const missing = [...keys].filter(([key]) => !(key in nepali)), unused = Object.keys(nepali).filter((key) => !keys.has(key));
  for (const [key, files] of missing) console.log(`${[...files][0]}: ${key}`);
  if (unused.length) console.log(`\nNo longer used:\n${unused.join("\n")}`);
  console.log(`\n${keys.size} pieces of text, ${missing.length} without Nepali, ${unused.length} no longer used.`);
  process.exitCode = missing.length ? 1 : 0;
}
