"use client";

// Arabic / English switch. English source strings are the keys; with Arabic selected each
// string is looked up in AR (exact match first, then patterns such as "{n} tasks").
// Anything without a translation falls back to English, never to a blank.

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { AR } from "./ar";
import { setFormatLang } from "./format";

export type Lang = "ar" | "en";
const STORAGE_KEY = "aihq.lang";

interface Pattern {
  re: RegExp;
  names: string[];
  out: string;
}

let patterns: Pattern[] | null = null;
const cache = new Map<string, string>();

function compilePatterns(): Pattern[] {
  const list: Pattern[] = [];
  for (const [key, out] of Object.entries(AR)) {
    if (!key.includes("{")) continue;
    const names: string[] = [];
    const source = key
      .split(/(\{[a-z0-9_]+\})/i)
      .map((part) => {
        const m = /^\{([a-z0-9_]+)\}$/i.exec(part);
        if (m) {
          names.push(m[1]);
          return "(.*?)";
        }
        return part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      })
      .join("");
    list.push({ re: new RegExp(`^${source}$`, "s"), names, out });
  }
  // Longer (more specific) patterns first.
  return list.sort((a, b) => b.re.source.length - a.re.source.length);
}

/** Translate one English string to Arabic. Exported for tests. */
export function toArabic(raw: string): string {
  const exact = AR[raw];
  if (exact !== undefined) return exact;
  const hit = cache.get(raw);
  if (hit !== undefined) return hit;
  // Source strings sometimes contain runs of spaces or line breaks (JSX formatting); the dictionary
  // keys have single spaces. Leading/trailing single spaces are kept: some keys rely on them.
  const text = raw.replace(/\s{2,}|\n/g, " ");
  if (AR[text] !== undefined) {
    cache.set(raw, AR[text]);
    return AR[text];
  }
  patterns ??= compilePatterns();
  let result = raw;
  for (const p of patterns) {
    const m = p.re.exec(text);
    if (!m) continue;
    result = p.out;
    p.names.forEach((name, i) => {
      const value = m[i + 1];
      result = result.split(`{${name}}`).join(AR[value] ?? value);
    });
    break;
  }
  if (cache.size > 5000) cache.clear();
  cache.set(raw, result);
  return result;
}

interface I18nValue {
  lang: Lang;
  dir: "rtl" | "ltr";
  setLang: (lang: Lang) => void;
  /** Translate a string. Non-strings (numbers, elements, undefined) pass through unchanged. */
  t: <T>(value: T) => T;
}

const I18nContext = createContext<I18nValue>({
  lang: "en",
  dir: "ltr",
  setLang: () => {},
  t: (v) => v,
});

function readSaved(): Lang | null {
  try {
    const v = window.localStorage.getItem(STORAGE_KEY);
    return v === "ar" || v === "en" ? v : null;
  } catch {
    return null;
  }
}

export function I18nProvider({ children }: { children: ReactNode }) {
  // Arabic by default; the saved choice wins once the page is in the browser.
  const [lang, setLangState] = useState<Lang>("ar");

  useEffect(() => {
    const saved = readSaved();
    if (saved) setLangState(saved);
  }, []);

  useEffect(() => {
    const root = document.documentElement;
    root.lang = lang;
    root.dir = lang === "ar" ? "rtl" : "ltr";
  }, [lang]);

  const setLang = useCallback((next: Lang) => {
    setLangState(next);
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      /* private mode: the choice lasts for this tab only */
    }
  }, []);

  setFormatLang(lang); // relative times ("5m ago") follow the chosen language
  const value = useMemo<I18nValue>(
    () => ({
      lang,
      dir: lang === "ar" ? "rtl" : "ltr",
      setLang,
      t: <T,>(v: T): T => (lang === "ar" && typeof v === "string" && v ? (toArabic(v) as T) : v),
    }),
    [lang, setLang],
  );
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useT(): I18nValue {
  return useContext(I18nContext);
}
