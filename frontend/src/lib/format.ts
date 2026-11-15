// Pure formatting helpers (unit-tested in format.test.ts).

export function compact(n: number | null | undefined): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "–";
  const abs = Math.abs(n);
  if (abs >= 1_000_000_000) return trim(n / 1_000_000_000) + "B";
  if (abs >= 1_000_000) return trim(n / 1_000_000) + "M";
  if (abs >= 10_000) return trim(n / 1_000) + "k";
  return Math.round(n).toLocaleString("en-US");
}

function trim(v: number): string {
  return v.toFixed(Math.abs(v) >= 100 ? 0 : 1).replace(/\.0$/, "");
}

export function money(n: number | null | undefined, currency = "SAR"): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "–";
  return `${currency} ${compact(n)}`;
}

export function fullNumber(n: number | null | undefined): string {
  if (n === null || n === undefined) return "–";
  return n.toLocaleString("en-US", { maximumFractionDigits: 2 });
}

export function duration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "–";
  const ar = fmtLang === "ar";
  if (ms < 1000) return ar ? `${Math.round(ms)} ملي ث` : `${Math.round(ms)} ms`;
  const s = ms / 1000;
  if (s < 60) return ar ? `${s.toFixed(s < 10 ? 1 : 0)} ث` : `${s.toFixed(s < 10 ? 1 : 0)} s`;
  const m = Math.floor(s / 60);
  return ar ? `${m} د ${Math.round(s - m * 60)} ث` : `${m}m ${Math.round(s - m * 60)}s`;
}

export function elapsed(start: string | null | undefined, end: string | null | undefined, now = Date.now()): number | null {
  if (!start) return null;
  const a = Date.parse(start);
  const b = end ? Date.parse(end) : now;
  if (Number.isNaN(a) || Number.isNaN(b)) return null;
  return Math.max(0, b - a);
}

let fmtLang: "ar" | "en" = "en";
/** Called by the language provider so relative times follow the chosen language. */
export function setFormatLang(lang: "ar" | "en"): void {
  fmtLang = lang;
}

/** The interface language, for code outside React components (error messages). */
export function currentLang(): "ar" | "en" {
  return fmtLang;
}

export function timeAgo(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "–";
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return "–";
  const s = Math.round((now - t) / 1000);
  const ar = fmtLang === "ar";
  if (s < 5) return ar ? "الآن" : "just now";
  if (s < 60) return ar ? `قبل ${s} ث` : `${s}s ago`;
  if (s < 3600) return ar ? `قبل ${Math.floor(s / 60)} د` : `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return ar ? `قبل ${Math.floor(s / 3600)} س` : `${Math.floor(s / 3600)}h ago`;
  return ar ? `قبل ${Math.floor(s / 86400)} يوم` : `${Math.floor(s / 86400)}d ago`;
}

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "–";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "–";
  // Arabic month names with Western digits, like every other number in the interface.
  return d.toLocaleString(fmtLang === "ar" ? "ar-u-nu-latn-ca-gregory" : "en-GB", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function clock(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function bytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export function titleCase(s: string | null | undefined): string {
  if (!s) return "–";
  return s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

export function percent(part: number, whole: number): number {
  if (!whole) return 0;
  return Math.round((part / whole) * 100);
}
