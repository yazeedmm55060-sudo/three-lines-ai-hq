"use client";

// React Flow view of agent communication. Every edge comes from stored tasks or live
// events; with no activity the canvas shows the agents and says so, never invented links.

import { Background, BackgroundVariant, Controls, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { motion } from "framer-motion";
import { useMemo } from "react";
import { agentColor, agentLabel } from "@/lib/agents";
import { AGENT_ORDER, nodePosition, type GraphEdge } from "@/lib/graph";
import { AgentIcon, cx } from "./ui";
import { useT } from "@/lib/i18n";

export interface GraphAgent {
  key: string;
  name: string;
  title: string;
  enabled: boolean;
}

type AgentNodeData = {
  agent: string;
  name: string;
  title: string;
  enabled: boolean;
  active: boolean;
  selected: boolean;
  touched: boolean;
};

const NODE_W = 172;

function AgentNode({ data }: NodeProps<Node<AgentNodeData>>) {
  const { t } = useT();
  const color = agentColor(data.agent);
  return (
    <div className="relative" style={{ width: NODE_W }}>
      {data.active && (
        <motion.span
          className="pointer-events-none absolute -inset-1 rounded-2xl"
          style={{ border: `1px solid ${color}`, boxShadow: `0 0 26px -4px ${color}` }}
          animate={{ opacity: [0.9, 0.25, 0.9] }}
          transition={{ duration: 1.6, repeat: Infinity, ease: "easeInOut" }}
        />
      )}
      <div
        className={cx(
          "rounded-2xl border bg-panel px-3 py-2.5 transition-opacity",
          !data.enabled && "opacity-40",
          !data.touched && data.enabled && "opacity-75",
        )}
        style={{ borderColor: data.selected ? color : data.touched ? `${color}66` : "#1e2742" }}
      >
        <div className="flex items-center gap-2.5">
          <span
            className="flex size-8 shrink-0 items-center justify-center rounded-xl text-sm font-semibold"
            style={{ color, background: `${color}22`, border: `1px solid ${color}55` }}
          >
            <AgentIcon agent={data.agent} size={16} />
          </span>
          <div className="min-w-0 leading-tight">
            <div className="truncate text-[13px] font-semibold text-fg">{t(data.name)}</div>
            <div className="truncate text-[10.5px] text-muted">{t(data.enabled ? (data.active ? "Working now" : data.title) : "Disabled")}</div>
          </div>
        </div>
      </div>
      <Handle id="top" type="target" position={Position.Top} className="!size-1.5 !border-0 !bg-line2" />
      <Handle id="bottom" type="source" position={Position.Bottom} className="!size-1.5 !border-0 !bg-line2" />
      <Handle id="peer-in" type="target" position={Position.Bottom} className="!size-1.5 !border-0 !bg-transparent" style={{ left: "30%" }} />
      <Handle id="peer-out" type="source" position={Position.Bottom} className="!size-1.5 !border-0 !bg-transparent" style={{ left: "70%" }} />
    </div>
  );
}

const nodeTypes = { agent: AgentNode };

export function NetworkGraph({
  edges,
  agents,
  active,
  pulses,
  showUser,
  selected,
  onSelect,
  height = 560,
}: {
  edges: GraphEdge[];
  agents: GraphAgent[];
  /** Agents with a task running right now. */
  active: Set<string>;
  /** Edge ids that just carried a message (highlighted briefly). */
  pulses: Record<string, number>;
  /** Draw the user -> CEO link (true once at least one request exists). */
  showUser: boolean;
  selected?: string | null;
  onSelect?: (agent: string | null) => void;
  height?: number;
}) {
  const { t } = useT();
  const touched = useMemo(() => {
    const s = new Set<string>();
    edges.forEach((e) => {
      s.add(e.source);
      s.add(e.target);
    });
    if (showUser) {
      s.add("user");
      s.add("ceo");
    }
    return s;
  }, [edges, showUser]);

  const nodes = useMemo<Node<AgentNodeData>[]>(() => {
    const byKey = new Map(agents.map((a) => [a.key, a]));
    const keys = ["user", "ceo", ...AGENT_ORDER];
    return keys.map((key) => {
      const a = byKey.get(key);
      const p = nodePosition(key);
      return {
        id: key,
        type: "agent",
        position: { x: p.x - NODE_W / 2, y: p.y },
        draggable: false,
        connectable: false,
        data: {
          agent: key,
          name: t(key === "user" ? "You" : (a?.name ?? agentLabel(key))),
          title: key === "user" ? "Request origin" : (a?.title ?? ""),
          enabled: key === "user" ? true : (a?.enabled ?? true),
          active: active.has(key),
          selected: selected === key,
          touched: touched.has(key),
        },
      };
    });
  }, [agents, active, selected, touched]);

  const flowEdges = useMemo<Edge[]>(() => {
    const out: Edge[] = [];
    if (showUser) {
      out.push({
        id: "user->ceo",
        source: "user",
        target: "ceo",
        sourceHandle: "bottom",
        targetHandle: "top",
        animated: Boolean(pulses["user->ceo"]),
        style: { stroke: "#94a3b8", strokeWidth: 1.5, opacity: 0.7 },
        markerEnd: { type: MarkerType.ArrowClosed, color: "#94a3b8" },
      });
    }
    for (const e of edges) {
      const peer = e.source !== "ceo" && e.source !== "user";
      const hot = Boolean(pulses[e.id]) || e.running > 0;
      const color = e.kind === "assignment" ? "#7c8cff" : "#38d6ee";
      const label = t(`${e.count} ${peer ? (e.count === 1 ? "consult" : "consults") : e.count === 1 ? "task" : "tasks"}${e.failed ? ` · ${e.failed} failed` : ""}`);
      out.push({
        id: e.id,
        source: e.source,
        target: e.target,
        sourceHandle: peer ? "peer-out" : "bottom",
        targetHandle: peer ? "peer-in" : "top",
        animated: hot,
        label,
        labelStyle: { fill: e.failed ? "#f87171" : "#b4bcd0", fontSize: 11, fontWeight: 500 },
        labelBgPadding: [6, 3],
        labelBgBorderRadius: 6,
        labelBgStyle: { fill: "#0c1120", stroke: "#1e2742" },
        style: {
          stroke: color,
          strokeWidth: hot ? 2.6 : Math.min(1.4 + Math.log2(e.count + 1) * 0.5, 3.2),
          opacity: hot ? 1 : 0.75,
          strokeDasharray: peer && !hot ? "6 5" : undefined,
        },
        markerEnd: { type: MarkerType.ArrowClosed, color },
      });
    }
    return out;
  }, [edges, pulses, showUser, t]);

  return (
    <div style={{ height }} className="relative w-full" dir="ltr">
      <ReactFlow
        nodes={nodes}
        edges={flowEdges}
        nodeTypes={nodeTypes}
        colorMode="dark"
        fitView
        fitViewOptions={{ padding: 0.14 }}
        minZoom={0.4}
        maxZoom={1.6}
        nodesDraggable={false}
        nodesConnectable={false}
        zoomOnScroll={false}
        preventScrolling={false}
        onNodeClick={(_, node) => onSelect?.(node.id === selected ? null : node.id)}
        onPaneClick={() => onSelect?.(null)}
      >
        <Background variant={BackgroundVariant.Dots} gap={22} size={1} color="#1e2742" />
        <Controls showInteractive={false} position="bottom-right" />
      </ReactFlow>
      {edges.length === 0 && !showUser && (
        <div className="pointer-events-none absolute inset-x-0 bottom-6 flex justify-center">
          <span className="rounded-full border border-line bg-panel/90 px-4 py-1.5 text-xs text-muted">
            {t("No agent communication recorded yet. Links appear when a request runs.")}
          </span>
        </div>
      )}
    </div>
  );
}
