import { describe, expect, it } from "vitest";
import { statusTone } from "./agents";
import { bytes, compact, duration, elapsed, money, percent, timeAgo, titleCase } from "./format";
import { activeAgents, AGENT_ORDER, edgesFromNetwork, edgesFromTasks, nodePosition } from "./graph";
import { missedSince } from "./live";

describe("format", () => {
  it("compacts numbers without inventing precision", () => {
    expect(compact(0)).toBe("0");
    expect(compact(999)).toBe("999");
    expect(compact(9_999)).toBe("9,999");
    expect(compact(12_300)).toBe("12.3k");
    expect(compact(1_250_000)).toBe("1.3M");
    expect(compact(250_000_000)).toBe("250M");
    expect(compact(null)).toBe("–");
    expect(compact(Number.NaN)).toBe("–");
  });
  it("formats money, bytes and percentages", () => {
    expect(money(1_100_000, "SAR")).toBe("SAR 1.1M");
    expect(money(undefined)).toBe("–");
    expect(bytes(512)).toBe("512 B");
    expect(bytes(2048)).toBe("2 KB");
    expect(bytes(5 * 1024 * 1024)).toBe("5.0 MB");
    expect(percent(1, 4)).toBe(25);
    expect(percent(3, 0)).toBe(0);
  });
  it("formats durations", () => {
    expect(duration(null)).toBe("–");
    expect(duration(420)).toBe("420 ms");
    expect(duration(3_300)).toBe("3.3 s");
    expect(duration(42_000)).toBe("42 s");
    expect(duration(125_000)).toBe("2m 5s");
  });
  it("computes elapsed time, never negative", () => {
    expect(elapsed(null, null)).toBeNull();
    expect(elapsed("2026-11-12T10:00:00Z", "2026-11-12T10:00:05Z")).toBe(5000);
    expect(elapsed("2026-11-12T10:00:05Z", "2026-11-12T10:00:00Z")).toBe(0);
    expect(elapsed("2026-11-12T10:00:00Z", null, Date.parse("2026-11-12T10:01:00Z"))).toBe(60_000);
    expect(elapsed("not a date", null)).toBeNull();
  });
  it("describes relative time", () => {
    const now = Date.parse("2026-11-12T12:00:00Z");
    expect(timeAgo("2026-11-12T11:59:58Z", now)).toBe("just now");
    expect(timeAgo("2026-11-12T11:59:20Z", now)).toBe("40s ago");
    expect(timeAgo("2026-11-12T11:30:00Z", now)).toBe("30m ago");
    expect(timeAgo("2026-11-12T09:00:00Z", now)).toBe("3h ago");
    expect(timeAgo("2026-11-10T12:00:00Z", now)).toBe("2d ago");
    expect(timeAgo(null, now)).toBe("–");
  });
  it("title-cases identifiers", () => {
    expect(titleCase("timed_out")).toBe("Timed out");
    expect(titleCase("hr_policy")).toBe("Hr policy");
    expect(titleCase(null)).toBe("–");
  });
});

describe("status tones", () => {
  it("maps every backend status to a tone", () => {
    expect(statusTone("completed")).toBe("ok");
    expect(statusTone("running")).toBe("info");
    expect(statusTone("pending")).toBe("warn");
    for (const s of ["failed", "timed_out", "rejected", "error"]) expect(statusTone(s)).toBe("bad");
    for (const s of ["cancelled", "skipped", "something_new"]) expect(statusTone(s)).toBe("muted");
  });
});

describe("communication graph", () => {
  const tasks = [
    { requested_by: "ceo", agent_key: "finance", origin: "plan" as const, status: "completed" },
    { requested_by: "ceo", agent_key: "finance", origin: "plan" as const, status: "failed" },
    { requested_by: "ceo", agent_key: "hr", origin: "plan" as const, status: "running" },
    { requested_by: "finance", agent_key: "documents", origin: "agent_request" as const, status: "running" },
  ];

  it("has no edges when nothing happened", () => {
    expect(edgesFromTasks([])).toEqual([]);
    expect(edgesFromNetwork([])).toEqual([]);
  });
  it("aggregates one workflow's tasks into edges", () => {
    const edges = edgesFromTasks(tasks);
    expect(edges.map((e) => e.id).sort()).toEqual(["ceo->finance", "ceo->hr", "finance->documents"]);
    const fin = edges.find((e) => e.id === "ceo->finance")!;
    expect(fin).toMatchObject({ count: 2, failed: 1, running: 0, kind: "assignment" });
    expect(edges.find((e) => e.id === "finance->documents")).toMatchObject({ count: 1, kind: "consultation", running: 1 });
  });
  it("maps the stored network", () => {
    const [e] = edgesFromNetwork([{ source: "finance", target: "hr", count: 3, assignments: 0, consultations: 3, failed: 1 }]);
    expect(e).toMatchObject({ id: "finance->hr", kind: "consultation", count: 3, failed: 1 });
  });
  it("finds the agents working now", () => {
    expect([...activeAgents(tasks)].sort()).toEqual(["documents", "hr"]);
  });
  it("lays nodes out without overlap", () => {
    const user = nodePosition("user");
    const ceo = nodePosition("ceo");
    expect(ceo.y).toBeGreaterThan(user.y);
    const xs = AGENT_ORDER.map((k) => nodePosition(k).x);
    for (let i = 1; i < xs.length; i++) expect(xs[i] - xs[i - 1]).toBeGreaterThan(172); // wider than a node
    for (const k of AGENT_ORDER) expect(nodePosition(k).y).toBeGreaterThan(ceo.y + 100);
    expect(nodePosition(AGENT_ORDER[2]).x).toBe(ceo.x); // the middle agent sits under the CEO
  });
});

describe("refresh on reconnect", () => {
  const t = (s: number) => new Date(Date.parse("2026-11-12T12:00:00Z") + s * 1000).toISOString();
  const since = Date.parse("2026-11-12T12:00:00Z");
  it("skips the refetch when nothing relevant happened since the last load", () => {
    expect(missedSince([], "task.updated", since)).toBe(false);
    expect(missedSince([{ type: "task.updated", ts: t(-60) }], "task.updated", since)).toBe(false);
    expect(missedSince([{ type: "audit", ts: t(5) }], "task.updated", since)).toBe(false);
  });
  it("refetches when a matching event arrived after the load", () => {
    expect(missedSince([{ type: "task.updated", ts: t(5) }], "task.updated|workflow.finished", since)).toBe(true);
    expect(missedSince([{ type: "task.updated", ts: t(-1) }], "task.updated", since)).toBe(true); // within skew margin
    expect(missedSince([{ type: "audit", ts: t(5) }], "", since)).toBe(true); // empty = any event
  });
  it("refetches when the history may have overflowed during a disconnect", () => {
    const flood = Array.from({ length: 150 }, (_, i) => ({ type: "audit", ts: t(10 + i) }));
    expect(missedSince(flood, "task.updated", since)).toBe(true);
  });
});
