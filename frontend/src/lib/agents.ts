// Presentation metadata for the six agents. Names, roles and tools come from the backend.

export const AGENT_COLORS: Record<string, string> = {
  user: "#94a3b8",
  ceo: "#a78bfa",
  finance: "#34d399",
  hr: "#f472b6",
  legal: "#fbbf24",
  documents: "#60a5fa",
  operations: "#fb923c",
  system: "#94a3b8",
};

export const AGENT_LABELS: Record<string, string> = {
  user: "You",
  ceo: "CEO",
  finance: "Finance",
  hr: "HR",
  legal: "Legal",
  documents: "Documents",
  operations: "Operations",
  system: "System",
};

export function agentColor(key: string | null | undefined): string {
  return AGENT_COLORS[key ?? ""] ?? "#7c8cff";
}

export function agentLabel(key: string | null | undefined): string {
  if (!key) return "–";
  return AGENT_LABELS[key] ?? key;
}

export type Tone = "ok" | "warn" | "bad" | "info" | "muted" | "accent";

export function statusTone(status: string): Tone {
  switch (status) {
    case "completed":
    case "executed":
    case "approved":
    case "ready":
    case "ok":
      return "ok";
    case "running":
    case "processing":
      return "info";
    case "pending":
    case "uploaded":
    case "retrying":
      return "warn";
    case "failed":
    case "error":
    case "timed_out":
    case "rejected":
      return "bad";
    default:
      return "muted";
  }
}
