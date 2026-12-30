import { deApp } from "./deApp";
import { deSetup } from "./deSetup";
import { deFirmware } from "./deFirmware";
import { deApi } from "./deApi";
import { formatLiters, formatReading } from "./localizedNumbers";

type Catalog = Record<string, string>;
const german: Catalog = { ...deSetup, ...deApi, ...deFirmware, ...deApp };
const files = import.meta.glob<Catalog>("./locales/*.json", {
  import: "default",
});
const catalogs = new Map(
  Object.entries(files).map(([path, load]) => [
    path.slice("./locales/".length, -".json".length),
    load,
  ]),
);
export const languages = ["en", "de", ...catalogs.keys()]
  .map((code) => {
    const name =
      new Intl.DisplayNames([code], { type: "language" }).of(code) ?? code;
    const label = name.replace(/^./u, (initial) =>
      initial.toLocaleUpperCase(code),
    );
    return { code, label };
  })
  .sort((a, b) => a.label.localeCompare(b.label, "en"));

const codes = new Set(languages.map(({ code }) => code));
const key = "meter-language";

function readLanguage() {
  try {
    const saved = localStorage.getItem(key);
    if (saved && codes.has(saved)) return saved;
  } catch {
    /* Storage may be disabled in an embedded browser. */
  }
  return "auto";
}

function browserLanguage() {
  for (const tag of navigator.languages?.length
    ? navigator.languages
    : [navigator.language]) {
    try {
      const requested = new Intl.Locale(tag);
      const full = requested.maximize();
      if (codes.has(requested.baseName)) return requested.baseName;
      // Some browsers report the Norwegian macrolanguage for Bokmål.
      if (requested.language === "no" && !codes.has("no") && codes.has("nb"))
        return "nb";
      // Prefer the generic catalog over a different regional variant.
      if (
        codes.has(requested.language) &&
        new Intl.Locale(requested.language).maximize().script === full.script
      )
        return requested.language;
      // Preserve script when a browser supplies a region (e.g. zh-TW).
      const sameScript = languages.find(({ code }) => {
        const candidate = new Intl.Locale(code);
        return (
          candidate.language === full.language &&
          candidate.maximize().script === full.script
        );
      });
      if (sameScript) return sameScript.code;
      if (codes.has(requested.language)) return requested.language;
    } catch {
      /* Ignore malformed browser language tags. */
    }
  }
  return "en";
}

export let preference = "auto";
export function initializeLanguage() {
  return activateLanguage(readLanguage());
}
export let locale = "en-GB";
let messages: Catalog = {};
let latestRequest = 0;

// Language files are local build assets. Load only the language in use.
export async function activateLanguage(next: string) {
  if (next !== "auto" && !codes.has(next)) return;
  const request = ++latestRequest;
  const code = next === "auto" ? browserLanguage() : next;
  let catalog: Catalog = code === "de" ? german : {};
  const load = catalogs.get(code);
  if (load) {
    try {
      catalog = await load();
    } catch {
      // Retain the active language if a local bundle could not be loaded.
      return;
    }
  }
  if (latestRequest !== request) return;
  messages = catalog;
  preference = next;
  locale = code === "en" ? "en-GB" : code === "de" ? "de-DE" : code;
  document.documentElement.lang = locale;
  const script = new Intl.Locale(code).maximize().script ?? "";
  document.documentElement.dir = /^(Arab|Hebr|Thaa|Nkoo|Adlm|Rohg|Syrc)$/.test(
    script,
  )
    ? "rtl"
    : "ltr";
}

export async function setLanguage(next: string) {
  await activateLanguage(next);
  if (preference !== next) return;
  try {
    localStorage.setItem(key, next);
  } catch {
    /* Keep the in-memory preference. */
  }
}

export function t(source: string, params: Record<string, unknown> = {}) {
  const message = Object.hasOwn(messages, source) ? messages[source] : source;
  return message.replace(/\{(\w+)\}/g, (match, name) =>
    Object.hasOwn(params, name) ? String(params[name]) : match,
  );
}

export function reading(value: string) {
  return formatReading(value, locale);
}

export function liters(cubicMeters: string) {
  return formatLiters(cubicMeters, locale);
}
