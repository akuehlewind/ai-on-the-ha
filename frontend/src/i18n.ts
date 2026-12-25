import { deApp } from "./deApp";
import { deSetup } from "./deSetup";
import { deFirmware } from "./deFirmware";
import { deApi } from "./deApi";

const german = new Map(
  Object.entries({ ...deSetup, ...deApi, ...deFirmware, ...deApp }),
);
const key = "meter-language";
function readLanguage() {
  try {
    const saved = localStorage.getItem(key);
    if (saved === "de" || saved === "en") return saved;
  } catch {
    /* Storage may be disabled in an embedded browser. */
  }
  return "auto";
}
export let preference = readLanguage();
function resolveLocale() {
  const language = preference === "auto" ? navigator.language : preference;
  const result = /^de(-|$)/i.test(language) ? "de-DE" : "en-GB";
  document.documentElement.lang = result;
  return result;
}
export let locale = resolveLocale();
export function setLanguage(next: string) {
  if (next !== "en" && next !== "de" && next !== "auto") return;
  preference = next;
  locale = resolveLocale();
  try {
    localStorage.setItem(key, next);
  } catch {
    /* Keep the in-memory preference. */
  }
}
export function t(source: string, params: Record<string, unknown> = {}) {
  const message = locale === "de-DE" ? (german.get(source) ?? source) : source;
  return message.replace(/\{(\w+)\}/g, (match, name) =>
    Object.hasOwn(params, name) ? String(params[name]) : match,
  );
}
// The API sends exact decimal strings. Keep significant trailing zeroes.
export function reading(value: string) {
  return locale === "de-DE" ? value.replace(".", ",") : value;
}
