import { readFile } from "node:fs/promises";
import ts from "typescript";

let instance = 0;
/** Compile the production TypeScript modules for the existing Node test runner. */
export async function loadTs(path, cache = new Map()) {
  const url = path instanceof URL ? path : new URL(path, import.meta.url);
  if (cache.has(url.href)) return cache.get(url.href);
  let source = await readFile(url, "utf8");
  source = source.replaceAll('import.meta.env.VITE_API_URL', '"http://hms.test"');
  const imports = [...source.matchAll(/(?:from\s+|import\s*)["'](\.[^"']+)["']/g)];
  for (const match of imports) {
    const spec = match[1];
    const dependency = new URL(spec.endsWith(".ts") ? spec : spec + ".ts", url);
    const compiled = await compileUrl(dependency, cache);
    source = source.replaceAll(`"${spec}"`, JSON.stringify(compiled)).replaceAll(`'${spec}'`, JSON.stringify(compiled));
  }
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  const data = `data:text/javascript;base64,${Buffer.from(js + "\n// instance " + ++instance).toString("base64")}`;
  cache.set(url.href, data);
  return data;
}
async function compileUrl(url, cache) { return loadTs(url, cache); }
export async function importTs(path) { return import(await loadTs(path)); }
