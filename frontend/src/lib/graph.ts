// Builds the agent communication graph from real backend data (unit-tested in graph.test.ts).
// Nothing here invents activity: with no tasks there are no edges.

import type { NetworkEdge, Task } from "./types";

export const AGENT_ORDER = ["finance", "hr", "legal", "documents", "operations"] as const;

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  count: number;
  kind: "assignment" | "consultation" | "request";
  failed: number;
  running: number;
}

/** Edges for one workflow, from its stored tasks. */
export function edgesFromTasks(tasks: Pick<Task, "requested_by" | "agent_key" | "origin" | "status">[]): GraphEdge[] {
  const map = new Map<string, GraphEdge>();
  for (const t of tasks) {
    const id = `${t.requested_by}->${t.agent_key}`;
    let e = map.get(id);
    if (!e) {
      e = {
        id,
        source: t.requested_by,
        target: t.agent_key,
        count: 0,
        kind: t.origin === "plan" ? "assignment" : "consultation",
        failed: 0,
        running: 0,
      };
      map.set(id, e);
    }
    e.count += 1;
    if (t.status === "failed") e.failed += 1;
    if (t.status === "running") e.running += 1;
  }
  return [...map.values()];
}

/** Edges for all stored activity, from GET /api/network. */
export function edgesFromNetwork(edges: NetworkEdge[]): GraphEdge[] {
  return edges.map((e) => ({
    id: `${e.source}->${e.target}`,
    source: e.source,
    target: e.target,
    count: e.count,
    kind: e.consultations > e.assignments ? "consultation" : "assignment",
    failed: e.failed,
    running: 0,
  }));
}

/** Fixed layout: user on top, CEO below, specialists on an arc underneath. */
export function nodePosition(key: string, width = 880): { x: number; y: number } {
  const cx = width / 2;
  if (key === "user") return { x: cx, y: 0 };
  if (key === "ceo") return { x: cx, y: 150 };
  const i = AGENT_ORDER.indexOf(key as (typeof AGENT_ORDER)[number]);
  const n = AGENT_ORDER.length;
  const idx = i === -1 ? n : i;
  const spread = width - 150;
  const x = cx - spread / 2 + (spread * idx) / (n - 1);
  const arc = Math.abs(idx - (n - 1) / 2) / ((n - 1) / 2); // 0 in the middle, 1 at the ends
  return { x, y: 400 - arc * 70 };
}

export function activeAgents(tasks: Pick<Task, "agent_key" | "status">[]): Set<string> {
  return new Set(tasks.filter((t) => t.status === "running").map((t) => t.agent_key));
}
