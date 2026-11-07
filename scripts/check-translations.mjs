#!/usr/bin/env node
// Translation guard for src/lib/translations.ts. Run with `npm run check:i18n`.
//
// Fails (exit code 1) when:
//   - a t("key") used under src/ is missing from the en or the ar dictionary,
//   - a dynamic t(`prefix.${...}`) prefix matches no key in en or ar,
//   - the en and ar key sets differ (plural forms such as "key.one" or
//     "key.few" are compared by their base key, because Arabic needs more
//     plural categories than English),
//   - any value contains "??", a lone " ? " where a glyph was lost,
//     U+FFFD, or UTF-8 mojibake (Arabic read as Latin-1),
//   - a dictionary has a duplicate key or an entry the parser cannot read.

import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, extname, join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SRC_DIR = join(ROOT, "src");
const TRANSLATIONS_FILE = join(SRC_DIR, "lib", "translations.ts");
const LANGUAGES = ["en", "ar"];
const SOURCE_EXTENSIONS = new Set([".ts", ".tsx", ".js", ".jsx", ".mjs"]);
const PLURAL_CATEGORIES = new Set(["zero", "one", "two", "few", "many", "other"]);

const CORRUPTION_CHECKS = [
  { pattern: /\?{2,}/, reason: 'contains "??" (characters lost in a non-UTF-8 save)' },
  { pattern: /\s\?\s/, reason: 'contains a lone " ? " (a glyph such as "·" or "—" was lost)' },
  { pattern: /�/, reason: "contains U+FFFD (replacement character)" },
  { pattern: /[ÃØÙ][\u0080-¿]/, reason: "looks like UTF-8 mojibake (Arabic decoded as Latin-1)" },
];

const problems = [];

function report(file, line, message) {
  problems.push(`${relative(ROOT, file).split(sep).join("/")}:${line}: ${message}`);
}

function lineAt(text, index) {
  let line = 1;
  for (let i = 0; i < index; i += 1) {
    if (text.charCodeAt(i) === 10) line += 1;
  }
  return line;
}

// Reads one quoted string literal starting at `start` (the opening quote).
// Returns { value, end } with `end` just past the closing quote, or null.
function readStringLiteral(text, start) {
  const quote = text[start];
  if (quote !== '"' && quote !== "'" && quote !== "`") return null;

  let value = "";
  let i = start + 1;

  while (i < text.length) {
    const ch = text[i];

    if (ch === quote) return { value, end: i + 1 };
    if (quote !== "`" && (ch === "\n" || ch === "\r")) return null;
    if (quote === "`" && ch === "$" && text[i + 1] === "{") return null;

    if (ch !== "\\") {
      value += ch;
      i += 1;
      continue;
    }

    const next = text[i + 1];
    const simple = { n: "\n", r: "\r", t: "\t", b: "\b", f: "\f", v: "\v", 0: "\0" };

    if (next in simple) {
      value += simple[next];
      i += 2;
    } else if (next === "u" && text[i + 2] === "{") {
      const close = text.indexOf("}", i + 3);
      if (close === -1) return null;
      value += String.fromCodePoint(parseInt(text.slice(i + 3, close), 16));
      i = close + 1;
    } else if (next === "u") {
      const hex = text.slice(i + 2, i + 6);
      if (!/^[0-9a-fA-F]{4}$/.test(hex)) return null;
      value += String.fromCharCode(parseInt(hex, 16));
      i += 6;
    } else if (next === "x") {
      const hex = text.slice(i + 2, i + 4);
      if (!/^[0-9a-fA-F]{2}$/.test(hex)) return null;
      value += String.fromCharCode(parseInt(hex, 16));
      i += 4;
    } else if (next === "\r" || next === "\n") {
      // Line continuation.
      i += next === "\r" && text[i + 2] === "\n" ? 3 : 2;
    } else {
      value += next;
      i += 2;
    }
  }

  return null;
}

// Advances past whitespace and // or /* */ comments.
function skipTrivia(text, index) {
  let i = index;

  for (;;) {
    while (i < text.length && /\s/.test(text[i])) i += 1;

    if (text.startsWith("//", i)) {
      const newline = text.indexOf("\n", i);
      i = newline === -1 ? text.length : newline + 1;
    } else if (text.startsWith("/*", i)) {
      const close = text.indexOf("*/", i + 2);
      i = close === -1 ? text.length : close + 2;
    } else {
      return i;
    }
  }
}

function parseDictionary(source, name) {
  const header = new RegExp(`const\\s+${name}\\s*:\\s*TranslationDictionary\\s*=\\s*\\{`);
  const match = header.exec(source);

  if (!match) {
    report(TRANSLATIONS_FILE, 1, `could not find "const ${name}: TranslationDictionary = {"`);
    return new Map();
  }

  const entries = new Map();
  let i = match.index + match[0].length;

  for (;;) {
    i = skipTrivia(source, i);

    if (i >= source.length) {
      report(TRANSLATIONS_FILE, lineAt(source, i), `${name}: dictionary is not closed`);
      return entries;
    }

    if (source[i] === "}") return entries;

    const entryLine = lineAt(source, i);
    let key;

    if (source[i] === '"' || source[i] === "'") {
      const literal = readStringLiteral(source, i);
      if (!literal) {
        report(TRANSLATIONS_FILE, entryLine, `${name}: unreadable key`);
        return entries;
      }
      key = literal.value;
      i = literal.end;
    } else {
      const identifier = /^[A-Za-z_$][\w$]*/.exec(source.slice(i));
      if (!identifier) {
        report(TRANSLATIONS_FILE, entryLine, `${name}: expected a "key": "value" entry`);
        return entries;
      }
      key = identifier[0];
      i += key.length;
    }

    i = skipTrivia(source, i);
    if (source[i] !== ":") {
      report(TRANSLATIONS_FILE, entryLine, `${name}: expected ":" after "${key}"`);
      return entries;
    }

    i = skipTrivia(source, i + 1);
    const literal = readStringLiteral(source, i);
    if (!literal) {
      report(TRANSLATIONS_FILE, entryLine, `${name}: "${key}" must be a plain string literal`);
      return entries;
    }
    i = literal.end;

    if (entries.has(key)) {
      report(
        TRANSLATIONS_FILE,
        entryLine,
        `${name}: duplicate key "${key}" (first defined on line ${entries.get(key).line})`
      );
    }
    entries.set(key, { value: literal.value, line: entryLine });

    i = skipTrivia(source, i);
    if (source[i] === ",") i += 1;
  }
}

// "analytics.completedTrades.few" -> "analytics.completedTrades.{plural}"
function parityKey(key) {
  const dot = key.lastIndexOf(".");
  if (dot === -1) return key;
  return PLURAL_CATEGORIES.has(key.slice(dot + 1)) ? `${key.slice(0, dot)}.{plural}` : key;
}

function listSourceFiles(dir) {
  const files = [];

  for (const name of readdirSync(dir)) {
    const path = join(dir, name);

    if (statSync(path).isDirectory()) {
      if (name !== "node_modules" && !name.startsWith(".")) files.push(...listSourceFiles(path));
    } else if (SOURCE_EXTENSIONS.has(extname(name)) && path !== TRANSLATIONS_FILE) {
      files.push(path);
    }
  }

  return files;
}

const source = readFileSync(TRANSLATIONS_FILE, "utf8");
const dictionaries = Object.fromEntries(
  LANGUAGES.map((language) => [language, parseDictionary(source, language)])
);

// 1. Corrupted values.
for (const language of LANGUAGES) {
  for (const [key, { value, line }] of dictionaries[language]) {
    for (const { pattern, reason } of CORRUPTION_CHECKS) {
      if (pattern.test(value)) report(TRANSLATIONS_FILE, line, `${language} "${key}" ${reason}`);
    }
    if (value.trim() === "") report(TRANSLATIONS_FILE, line, `${language} "${key}" is empty`);
  }
}

// 2. en/ar key parity.
const parityKeys = Object.fromEntries(
  LANGUAGES.map((language) => [language, new Set([...dictionaries[language].keys()].map(parityKey))])
);

for (const language of LANGUAGES) {
  for (const other of LANGUAGES) {
    if (other === language) continue;

    for (const [key, { line }] of dictionaries[language]) {
      if (!parityKeys[other].has(parityKey(key))) {
        report(TRANSLATIONS_FILE, line, `"${key}" exists in ${language} but not in ${other}`);
      }
    }
  }

  // Every plural group needs an "other" form to fall back on.
  for (const key of parityKeys[language]) {
    if (key.endsWith(".{plural}")) {
      const otherKey = key.replace(/\{plural\}$/, "other");
      if (!dictionaries[language].has(otherKey)) {
        report(TRANSLATIONS_FILE, 1, `${language} has plural forms of "${key.slice(0, -9)}" but no "${otherKey}"`);
      }
    }
  }
}

// 3. Keys used in src/.
const STATIC_CALL = /\b(?:t|tPlural)\(\s*(["'])((?:(?!\1)[^\\\r\n]|\\.)+)\1\s*[,)]/g;
const STATIC_LOCALE_CALL = /\b(?:translate|tPlural)\(\s*[^,()]+,\s*(["'])((?:(?!\1)[^\\\r\n]|\\.)+)\1\s*[,)]/g;
const TEMPLATE_CALL = /\bt\(\s*`([^`$]*)(\$\{)?/g;

let callsChecked = 0;

function hasKey(language, key) {
  const dictionary = dictionaries[language];
  return dictionary.has(key) || dictionary.has(`${key}.other`);
}

for (const file of listSourceFiles(SRC_DIR)) {
  const text = readFileSync(file, "utf8");

  for (const regex of [STATIC_CALL, STATIC_LOCALE_CALL]) {
    for (const match of text.matchAll(regex)) {
      const key = match[2];
      callsChecked += 1;

      for (const language of LANGUAGES) {
        if (!hasKey(language, key)) {
          report(file, lineAt(text, match.index), `t("${key}") is missing from ${language}`);
        }
      }
    }
  }

  for (const match of text.matchAll(TEMPLATE_CALL)) {
    const prefix = match[1];
    const isDynamic = Boolean(match[2]);
    callsChecked += 1;

    for (const language of LANGUAGES) {
      const found = isDynamic
        ? [...dictionaries[language].keys()].some((key) => key.startsWith(prefix))
        : hasKey(language, prefix);

      if (!found) {
        const label = isDynamic ? `t(\`${prefix}\${...}\`) matches no key` : `t(\`${prefix}\`) is missing`;
        report(file, lineAt(text, match.index), `${label} in ${language}`);
      }
    }
  }
}

if (problems.length > 0) {
  console.error(`check:i18n found ${problems.length} problem(s):`);
  for (const problem of problems) console.error(`  ${problem}`);
  process.exit(1);
}

console.log(
  `check:i18n OK: ${dictionaries.en.size} en keys, ${dictionaries.ar.size} ar keys, ` +
    `${callsChecked} t() calls checked.`
);
