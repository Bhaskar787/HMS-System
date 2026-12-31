/* Translates the app's own text at build time, so pages are written in plain English.
 *
 * Only text written in the source is touched: JSX text, labels and messages. Data from the server is
 * never translated, except fixed status words and error messages, which go through `__s`.
 * Text that is compared, stored or sent to the server is left in English.
 * The Nepali lives in src/shared/i18n/locales/ne-content.json. `npm run i18n:check` lists what is missing. */
import ts from "typescript";

const LETTERS = /[A-Za-z]{2}/;
const DISPLAY_NAME = /(label|title|placeholder|description|hint|heading|message|text|help|alt|caption|empty|legend|eyebrow|detail|prompt)$/i;
const DISPLAY_ATTRIBUTE = /(label|title|placeholder|description|hint|heading|message|text|help|alt|caption|empty|legend|eyebrow|detail|prompt)$|^(what|action|button|context)$/i;
const VALUE_KEY = /^(value|role|code|key|id|to|icon|tone|status|kind|type|className|method|headers|scope|path|href|locale|timeZone|weekday|month|variant|tag|colour|Accept|Authorization|Content-Type)$/;
const VALUE_CALL = /^(useState|useRef|includes|startsWith|endsWith|indexOf|has|get|getItem|setItem|removeItem|querySelector|addEventListener|removeEventListener|matchMedia|stringify|hasPermission|isModuleEnabled|createElement|import|api|\w*Api|set\w*(Form|Query|Filters?|Draft|Values?))$/;
const VALUE_NEW = /^(Set|Map|RegExp|Headers|URL|URLSearchParams|Event|CustomEvent|Blob|File)$/;
const MESSAGE_CALL = /toast|success|error|info|warning|notice|message|announce|fail|^scales$/i;
const STATUS_NAME = /^(status|severity|urgency|priority|state|\w+_status|\w+_display|\w+_label|status_text)$/;
const ERROR_NAME = /^(error|notice|message|\w+(Error|Notice|Message))$/;
/** Roles, modules and permissions: a fixed list from the server. */
const SYSTEM_NAME = /^(\w+\.)?(role|(mod|module|focusedModule|group|role)\.name)$|^permissionGrantLabel\(/;
const INLINE = new Set(["strong", "em", "b", "i", "small", "code", "kbd", "time", "span", "a", "Link", "abbr", "mark"]);
const EQUALITY = new Set([ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken, ts.SyntaxKind.EqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsToken, ts.SyntaxKind.InKeyword]);

const isText = (node) => ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node);
const CODE = /^\S+@\S+(, |$)|https?:|^\w+(\.\w+)+$|^[a-z]+[A-Z]\w*$/;
const worded = (text) => LETTERS.test(text) && /[a-z]/.test(text) && !CODE.test(text.trim());
const nameOf = (node) => ts.isPropertyAccessExpression(node) ? node.name.text : ts.isIdentifier(node) ? node.text : "";
const unwrap = (node) => { while (ts.isParenthesizedExpression(node) || ts.isAsExpression(node) || ts.isNonNullExpression(node)) node = node.expression; return node; };

/** JSX text as React shows it: line breaks and indentation collapse. */
function cook(raw) {
  const lines = raw.split(/\r?\n/);
  if (lines.length === 1) return decode(raw);
  return decode(lines.map((line, i) => { let out = line.replace(/\t/g, " "); if (i) out = out.replace(/^ +/, ""); if (i < lines.length - 1) out = out.replace(/ +$/, ""); return out; }).filter(Boolean).join(" "));
}
const ENTITIES = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: "\u00a0", middot: "·", mdash: "—", ndash: "–", hellip: "…", rarr: "→", larr: "←", times: "×", rsquo: "’", lsquo: "‘", ldquo: "“", rdquo: "”", bull: "•", deg: "°", ge: "≥", le: "≤" };
const decode = (text) => text.replace(/&(#\d+|[a-z]+);/g, (all, name) => name[0] === "#" ? String.fromCodePoint(+name.slice(1)) : ENTITIES[name] ?? all);

export function translateSource(code, file, onKey = () => {}) {
  const tsx = file.endsWith("x");
  const sf = ts.createSourceFile(file, code, ts.ScriptTarget.Latest, true, tsx ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const compared = new Set(), titles = new Set(), apiNames = new Set(), constants = new Set();
  let used = false;
  const scan = (node) => {
    if (ts.isBinaryExpression(node) && EQUALITY.has(node.operatorToken.kind)) for (const [side, other] of [[node.left, node.right], [node.right, node.left]]) if (isText(unwrap(side))) (/^(title|label)$/.test(nameOf(unwrap(other))) ? titles : compared).add(unwrap(side).text);
    if (ts.isCaseClause(node) && isText(node.expression)) compared.add(node.expression.text);
    if (ts.isImportDeclaration(node) && /(^|\/)(api|accessApi|client|session|hrApi)(\.ts)?$|Api$/.test(node.moduleSpecifier.text)) {
      const bound = node.importClause?.namedBindings;
      if (bound && ts.isNamedImports(bound)) bound.elements.forEach((e) => apiNames.add(e.name.text));
      if (bound && ts.isNamespaceImport(bound)) apiNames.add(bound.name.text);
    }
    ts.forEachChild(node, scan);
  };
  scan(sf);
  for (const statement of sf.statements) if (ts.isVariableStatement(statement) && !statement.modifiers?.some((m) => m.kind === ts.SyntaxKind.ExportKeyword))
    for (const d of statement.declarationList.declarations) if (d.initializer && isText(d.initializer) && ts.isIdentifier(d.name) && worded(d.initializer.text) && /^[A-Z].* /.test(d.initializer.text)) { constants.add(d.name.text); onKey(d.initializer.text, file); }

  const inFunction = (node) => { for (let p = node.parent; p; p = p.parent) if (ts.isFunctionLike(p)) return true; return false; };
  const callName = (call) => nameOf(call.expression);
  const callRoot = (node) => { while (ts.isPropertyAccessExpression(node)) node = node.expression; return ts.isIdentifier(node) ? node.text : ""; };

  /** "yes" to translate, "error" to collect only (it is translated where it is shown), "" to leave alone. */
  function verdict(node, sample) {
    if (!worded(sample) || compared.has(sample) || sample === "English") return ""; // a language is named in itself
    let child = node, rendered = false, single = !/\s/.test(sample.trim()), direct = true, allowSingle = false;
    for (let p = node.parent; p; child = p, p = p.parent) {
      if (ts.isTypeNode(p) || ts.isImportDeclaration(p) || ts.isExportDeclaration(p) || ts.isEnumMember(p) || ts.isTaggedTemplateExpression(p)) return "";
      if (ts.isFunctionLike(p) && p !== node.parent && p.body === child && !ts.isArrowFunction(p)) break;
      if (ts.isStatement(p) && !ts.isReturnStatement(p) && !ts.isVariableStatement(p) && !ts.isExpressionStatement(p)) break;
      if (direct) {
        if (ts.isParenthesizedExpression(p) || ts.isAsExpression(p) || ts.isSatisfiesExpression(p) || ts.isTemplateExpression(p)) continue;
        if (ts.isConditionalExpression(p)) { if (p.condition === child) return ""; allowSingle = true; continue; }
        if (ts.isBinaryExpression(p)) {
          const op = p.operatorToken.kind;
          if (op === ts.SyntaxKind.BarBarToken || op === ts.SyntaxKind.QuestionQuestionToken || op === ts.SyntaxKind.AmpersandAmpersandToken) { allowSingle = true; continue; }
          if (op === ts.SyntaxKind.PlusToken) { continue; }
          if (EQUALITY.has(op) && titles.has(sample) && /^(title|label)$/.test(nameOf(unwrap(p.left === child ? p.right : p.left)))) return "yes";
          if (op !== ts.SyntaxKind.EqualsToken) return "";
          return nameOf(p.left).match(DISPLAY_NAME) ? "yes" : "";
        }
        if (ts.isJsxExpression(p)) {
          if (ts.isJsxAttribute(p.parent)) return DISPLAY_ATTRIBUTE.test(p.parent.name.getText()) ? "yes" : "";
          rendered = true; return "yes";
        }
        if (ts.isPropertyAssignment(p)) {
          if (p.name === child) return "";
          const key = ts.isComputedPropertyName(p.name) ? "" : p.name.text ?? p.name.getText();
          if (VALUE_KEY.test(key)) return "";
          allowSingle = true; direct = false; if (!/^[A-Z]/.test(sample)) { if (!DISPLAY_NAME.test(key)) return ""; } continue;
        }
        if (ts.isArrayLiteralExpression(p)) {
          const index = p.elements.indexOf(child), first = p.elements[0] && unwrap(p.elements[0]);
          const all = p.elements.every((e) => isText(e)), pair = isText(first) && /^([a-z0-9_]+|[A-Z0-9_]+)$/.test(first.text);
          if (pair ? index < 1 : all ? p.elements.length < 2 && !/ /.test(sample) || p.elements.some((e) => /[a-z][A-Z]/.test(e.text)) : index > 0 && !/ /.test(sample)) return "";
          allowSingle = true; direct = false; continue;
        }
        if (ts.isElementAccessExpression(p) || ts.isPropertyAccessExpression(p)) return "";
        if (ts.isReturnStatement(p) || ts.isArrowFunction(p) || ts.isBindingElement(p) || ts.isParameter(p) || ts.isVariableDeclaration(p)) allowSingle = true;
        if (ts.isTemplateSpan(p)) { allowSingle = true; continue; }
      }
      if (ts.isCallExpression(p)) {
        const name = callName(p), args = p.arguments.includes(child);
        if (args && name !== "errorText") {
          if (VALUE_CALL.test(name) || apiNames.has(name) || apiNames.has(callRoot(p.expression))) return "";
          if (direct && (MESSAGE_CALL.test(p.expression.getText()) || /\.$/.test(sample))) allowSingle = true;
        }
      }
      if (ts.isNewExpression(p) && p.arguments?.includes(child)) {
        if (/Error$/.test(nameOf(p.expression))) return /^[A-Z]/.test(sample) ? "error" : "";
        if (VALUE_NEW.test(nameOf(p.expression)) || /Format$/.test(nameOf(p.expression))) return "";
      }
      if (ts.isJsxAttribute(p)) { if (/^(style|className|key|value|defaultValue)$/.test(p.name.getText())) return ""; break; }
      if (ts.isArrowFunction(p) && p.body === child && ts.isBlock(child)) break;
      direct = false;
    }
    if (!/^[A-Z]/.test(sample.replace(/^[“"‘]/, "")) && !(allowSingle && / /.test(sample.trim()) && /^[ a-z{,]/.test(sample))) return "";
    return single && !allowSingle && !rendered ? "" : "yes";
  }

  const slot = (names, wanted) => { let name = (wanted || "value").replace(/\W/g, "") || "value"; for (let i = 2; names.includes(name); i++) name = name.replace(/\d*$/, "") + i; names.push(name); return name; };
  const wantedName = (expr) => { let e = unwrap(expr); if (ts.isCallExpression(e)) { const arg = e.arguments[0] && nameOf(unwrap(e.arguments[0])); return arg || nameOf(e.expression); } return nameOf(e); };

  /** English endings such as item{n === 1 ? "" : "s"} disappear in Nepali. */
  const ENDING = /^\s?(|s|es|y|ies|is|are|has|have|s is|s are|s have|was|were|s were)$/;
  const isEnding = (expr) => { const e = unwrap(expr); return ts.isConditionalExpression(e) && [e.whenTrue, e.whenFalse].every((b) => isText(unwrap(b)) && ENDING.test(unwrap(b).text)); };
  const plain = (expr) => code.slice(expr.getStart(), expr.end);

  function template(node) {
    const names = [], values = []; let key = node.head.text;
    for (const span of node.templateSpans) { const name = slot(names, wantedName(span.expression)); values.push(isEnding(span.expression) ? (used = true, `__p(${plain(span.expression)})`) : emit(span.expression)); key += `{${name}}${span.literal.text}`; }
    return { key, values };
  }
  const T = (key, values) => { used = true; onKey(key, file); return values?.length ? `__t(${JSON.stringify(key)}, [${values.join(", ")}])` : `__t(${JSON.stringify(key)})`; };
  /** In a badge "Open" is a state, not a button. */
  const inBadge = (node) => { for (let p = node.parent; p && !ts.isFunctionLike(p); p = p.parent) if (ts.isJsxElement(p)) return p.openingElement.tagName.getText() === "Badge"; return false; };
  /** Spaces round the text are kept outside the key. */
  const spaced = (text, values, node) => {
    const key = text.trim(), lead = text.slice(0, text.indexOf(key)), tail = text.slice(lead.length + key.length), call = T(key, values).replace(/^__t/, node && inBadge(node) ? "__b" : "__t");
    return lead || tail ? `(${lead ? `${JSON.stringify(lead)} + ` : ""}${call}${tail ? ` + ${JSON.stringify(tail)}` : ""})` : call;
  };
  const hasJsx = (node) => { let found = false; const walk = (n) => { if (ts.isJsxElement(n) || ts.isJsxSelfClosingElement(n) || ts.isJsxFragment(n)) found = true; else if (!found) ts.forEachChild(n, walk); }; walk(node); return found; };

  function emitJsxChildren(parent) {
    const lazy = !inFunction(parent);
    const parts = parent.children.map((child) => {
      if (ts.isJsxText(child)) return { child, text: cook(child.text) };
      if (ts.isJsxExpression(child)) {
        if (!child.expression) return { child, stop: true };
        if (isText(child.expression)) return { child, text: child.expression.text };
        return hasJsx(child.expression) || child.dotDotDotToken ? { child, stop: true } : { child, expr: child.expression };
      }
      if (ts.isJsxElement(child) && INLINE.has(child.openingElement.tagName.getText())) return { child, element: true };
      return { child, stop: true };
    });
    let out = "";
    for (let i = 0; i < parts.length;) {
      let end = i; while (end < parts.length && !parts[end].stop) end++;
      const run = parts.slice(i, end), said = (p) => p.text !== undefined && worded(p.text);
      if (run.some(said)) {
        let from = 0, to = run.length;
        while (!said(run[from]) && !run[from].expr && !(run[from].element && run[from + 1]?.text?.trim())) from++;
        while (!said(run[to - 1]) && !run[to - 1].expr && !(run[to - 1].element && run[to - 2]?.text?.trim())) to--;
        // A closing bracket or full stop belongs to the sentence before it.
        while (run[to]?.text !== undefined && /^[).%:,]/.test(run[to].text) && run[to - 1].text === undefined) to++;
        run.slice(0, from).forEach((p) => { out += emit(p.child); });
        const names = [], values = []; let key = "", lines = 0;
        for (const p of run.slice(from, to)) {
          lines += code.slice(p.child.pos, p.child.end).split("\n").length - 1;
          if (p.text !== undefined) key += p.text;
          else if (p.expr) { key += `{${slot(names, wantedName(p.expr))}}`; values.push(shown(p.expr)); }
          else { key += `{${slot(names, p.child.openingElement.tagName.getText())}}`; values.push(emit(p.child)); }
        }
        const clean = key.trim(), lead = key.slice(0, key.indexOf(clean)), tail = key.slice(lead.length + clean.length);
        used = true; onKey(clean, file);
        const args = values.length ? `, [${values.join(", ")}]` : "";
        const body = lazy ? `<__T k={${JSON.stringify(clean)}}${values.length ? ` v={[${values.join(", ")}]}` : ""} />`
          : `{${values.length ? "__n" : ts.isJsxElement(parent) && parent.openingElement.tagName.getText() === "Badge" ? "__b" : "__t"}(${JSON.stringify(clean)}${args}${"\n".repeat(Math.max(0, lines - (args.split("\n").length - 1)))})}`;
        out += (lead ? '{" "}' : "") + body + (tail ? '{" "}' : "");
        run.slice(to).forEach((p) => { out += emit(p.child); });
      } else run.forEach((p) => { out += p.expr ? `{${shown(p.expr)}}` : emit(p.child); });
      if (end < parts.length) out += emit(parts[end].child);
      i = end + 1;
    }
    return out;
  }

  /** An expression shown on the page: fixed status words and error messages are looked up. */
  function shown(expr) {
    if (isEnding(expr)) { used = true; return `__p(${plain(expr)})`; }
    const inner = unwrap(expr);
    const call = ts.isCallExpression(inner) && callName(inner);
    const subject = call === "replaceAll" || call === "replace" ? inner.expression.expression : inner;
    const status = (call === "replaceAll" || call === "replace") && inner.arguments[0]?.getText().includes("_") || STATUS_NAME.test(nameOf(subject));
    if (status || SYSTEM_NAME.test(inner.getText()) || ERROR_NAME.test(nameOf(inner))) { used = true; return `__s(${emit(expr)})`; }
    return emit(expr);
  }

  const isComponent = (node) => {
    if (!tsx || !node.body || !(ts.isFunctionDeclaration(node) || ts.isArrowFunction(node) || ts.isFunctionExpression(node))) return false;
    const name = node.name?.text ?? (ts.isVariableDeclaration(node.parent) && ts.isIdentifier(node.parent.name) ? node.parent.name.text : "");
    return /^[A-Z]/.test(name) && hasJsx(node.body);
  };

  /** Dates that show a month or weekday name follow the chosen language. ISO dates (en-CA) and clock times do not. */
  const namedDate = (node) => ts.isNewExpression(node) && node.expression.getText() === "Intl.DateTimeFormat" && node.arguments?.length === 2
    && !/en-CA/.test(node.arguments[0].getText()) && !/formatToParts/.test(node.parent.getText())
    && (/dateStyle|weekday|month: "(short|long)"|options/.test(node.arguments[1].getText()));

  function emit(node) {
    const start = node.getFullStart(), lead = code.slice(start, node.getStart(sf, false));
    if (ts.isJsxElement(node) || ts.isJsxFragment(node)) {
      const opening = ts.isJsxElement(node) ? node.openingElement : node.openingFragment, closing = ts.isJsxElement(node) ? node.closingElement : node.closingFragment;
      let open = emit(opening);
      // <option>Text</option> submits its text, so pin the English value before translating.
      if (ts.isJsxElement(node) && opening.tagName.getText() === "option" && !opening.attributes.properties.some((a) => a.name?.getText() === "value")) {
        const only = node.children.length === 1 && node.children[0];
        if (only && ts.isJsxText(only) && worded(only.text)) open = open.replace(/>$/, ` value={${JSON.stringify(cook(only.text).trim())}}>`);
      }
      return open + emitJsxChildren(node) + emit(closing);
    }
    if (ts.isJsxAttribute(node) && node.initializer && ts.isStringLiteral(node.initializer) && DISPLAY_ATTRIBUTE.test(node.name.getText()) && worded(node.initializer.text) && inFunction(node))
      return `${lead}${node.name.getText()}={${T(decode(node.initializer.text))}}`;
    if (ts.isJsxAttribute(node) || ts.isJsxText(node)) return walkChildren(node);
    if (ts.isJsxExpression(node) && node.expression && !ts.isJsxAttribute(node.parent)) return `${lead}{${node.dotDotDotToken ? "..." : ""}${shown(node.expression)}}`;
    if (isText(node)) {
      const say = verdict(node, node.text);
      if (say === "error") { onKey(node.text.trim(), file); return walkChildren(node); }
      if (say && inFunction(node)) return lead + spaced(node.text, undefined, node);
      return walkChildren(node);
    }
    if (ts.isTemplateExpression(node)) {
      const text = node.head.text + node.templateSpans.map((s) => s.literal.text).join(" ");
      const say = worded(text) && /\s[A-Za-z(]|[A-Za-z.,:)]\s/.test(` ${node.head.text}`.slice(1) + node.templateSpans.map((s) => s.literal.text).join("")) && !/[/=#]/.test(text.replace(/ \/ /g, " ")) ? verdict(node, node.head.text.trim() ? node.head.text : `{x} ${text.trim()}`) : "";
      const { key, values } = template(node);
      if (say === "error") { onKey(key.trim(), file); return walkChildren(node); }
      if (say && inFunction(node)) return lead + spaced(key, values);
      return walkChildren(node);
    }
    // Module-level tables are built once, so their text is looked up each time it is read.
    if (ts.isPropertyAssignment(node) && isText(node.initializer) && !inFunction(node) && verdict(node.initializer, node.initializer.text) === "yes")
      return `${lead}get ${node.name.getText()}() { return ${spaced(node.initializer.text)}; }`;
    if (ts.isArrayLiteralExpression(node) && !inFunction(node)) {
      const lazy = node.elements.flatMap((e, i) => isText(e) && verdict(e, e.text) === "yes" ? [i] : []);
      if (lazy.length) { used = true; lazy.forEach((i) => onKey(node.elements[i].text, file)); return `${lead}__l(${walkChildren(node).slice(lead.length)}, [${lazy}])`; }
    }
    if (namedDate(node)) { used = true; return `${lead}__d(${node.arguments.map((a) => emit(a).trim()).join(", ")})`; }
    if (ts.isIdentifier(node) && constants.has(node.text) && inFunction(node) && !ts.isPropertyAccessExpression(node.parent) && !ts.isPropertyAssignment(node.parent) && !ts.isShorthandPropertyAssignment(node.parent)
      && !(ts.isBinaryExpression(node.parent) && EQUALITY.has(node.parent.operatorToken.kind))) { used = true; return `${lead}__t(${node.text})`; }
    if (ts.isFunctionLike(node) && isComponent(node)) {
      used = true;
      const body = emit(node.body), whole = walkChildren(node, node.body);
      const at = body.search(/\S/);
      return whole + (ts.isBlock(node.body) ? `${body.slice(0, at)}{ __u();${body.slice(at + 1)}` : `${body.slice(0, at)}(__u(), ${body.slice(at)})`);
    }
    return walkChildren(node);
  }

  function walkChildren(node, until) {
    let out = "", pos = node.getFullStart();
    const kids = []; ts.forEachChild(node, (child) => { kids.push(child); }, (list) => { list.forEach((child) => { kids.push(child); }); });
    for (const kid of kids.sort((a, b) => a.pos - b.pos)) {
      if (kid.end === kid.pos && !code.slice(kid.pos, kid.end)) continue;
      out += code.slice(pos, kid.getFullStart());
      if (kid === until) return out;
      out += emit(kid); pos = kid.end;
    }
    return out + code.slice(pos, node.end);
  }

  const out = emit(sf);
  if (!used) return null;
  // One line, first, so line numbers in stack traces still match the source.
  return `import { tr as __t, trNodes as __n, trStatus as __s, trLazy as __l, dateFormat as __d, trEnding as __p, trState as __b, useContentLanguage as __u, Tr as __T } from "/src/shared/i18n/content.tsx";${out}`;
}

export const translatable = (id) => /\/src\/.*\.tsx?$/.test(id) && !/\/src\/(shared\/(i18n|nepali)|main\.tsx)|\.d\.ts$/.test(id);

export default function translatePages() {
  return {
    name: "hms-translate-pages",
    enforce: "pre",
    transform(code, id) {
      const file = id.split("?")[0];
      if (!translatable(file)) return null;
      const out = translateSource(code, file);
      return out && { code: out, map: null };
    },
  };
}
