import { afterEach, describe, expect, it } from "vitest";
import { AR } from "./ar";
import { duration, setFormatLang, timeAgo } from "./format";
import { toArabic } from "./i18n";

describe("toArabic", () => {
  afterEach(() => setFormatLang("en"));

  it("translates exact strings", () => {
    expect(toArabic("Approval Center")).toBe("مركز الموافقات");
    expect(toArabic("Sign in")).toBe("تسجيل الدخول");
  });

  it("fills patterns and translates captured values that have their own entry", () => {
    expect(toArabic("12 total (demo)")).toBe("12 إجمالاً (تجريبي)");
    expect(toArabic("Needs the admin role (you are viewer).")).toBe("يحتاج صلاحية مدير (صلاحيتك مشاهد).");
    expect(toArabic("Requested by the Finance agent")).toBe("طلبها وكيل المالية");
  });

  it("ignores runs of whitespace from JSX formatting", () => {
    expect(toArabic("Describe the task for the CEO agent…  (Ctrl+Enter to send)")).toBe(
      AR["Describe the task for the CEO agent… (Ctrl+Enter to send)"],
    );
    expect(toArabic("Approval\n  Center")).toBe("مركز الموافقات");
  });

  it("falls back to the English text when there is no translation", () => {
    expect(toArabic("ANTHROPIC_API_KEY")).toBe("ANTHROPIC_API_KEY");
    expect(toArabic("Q3 supplier review")).toBe("Q3 supplier review");
  });

  it("has no catch-all pattern that would swallow arbitrary text", () => {
    const catchAll = Object.keys(AR).filter((k) => /^(\s*\{[a-z]\}\s*)+$/.test(k));
    expect(catchAll).toEqual([]);
    expect(Object.values(AR).every((v) => v.trim().length > 0)).toBe(true);
  });

  it("formats relative times in Arabic when Arabic is selected", () => {
    const now = Date.parse("2026-01-01T12:00:00Z");
    setFormatLang("ar");
    expect(timeAgo("2026-01-01T11:55:00Z", now)).toBe("قبل 5 د");
    expect(duration(12_000)).toBe("12 ث");
    expect(duration(125_000)).toBe("2 د 5 ث");
    setFormatLang("en");
    expect(timeAgo("2026-01-01T11:55:00Z", now)).toBe("5m ago");
    expect(duration(12_000)).toBe("12 s");
  });
});
