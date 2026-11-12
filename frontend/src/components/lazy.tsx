"use client";

// Heavy libraries (Recharts, React Flow) load only on the pages that draw them, which
// keeps the first load and the dev server's memory use small.

import dynamic from "next/dynamic";
import { Loading } from "./ui";

const placeholder = (height: number) =>
  function Placeholder() {
    return (
      <div style={{ height }}>
        <Loading className="h-full py-0" label="" />
      </div>
    );
  };

export const AreaTrend = dynamic(() => import("./charts").then((m) => m.AreaTrend), { ssr: false, loading: placeholder(240) });
export const BarSeries = dynamic(() => import("./charts").then((m) => m.BarSeries), { ssr: false, loading: placeholder(240) });
export const Donut = dynamic(() => import("./charts").then((m) => m.Donut), { ssr: false, loading: placeholder(220) });
export const NetworkGraph = dynamic(() => import("./network-graph").then((m) => m.NetworkGraph), {
  ssr: false,
  loading: () => <Loading label="Loading graph…" />,
});
export const Markdown = dynamic(() => import("./markdown").then((m) => m.Markdown), {
  ssr: false,
  loading: () => <Loading className="py-4" label="" />,
});

export const PALETTE = ["#7c8cff", "#38d6ee", "#34d399", "#fbbf24", "#f472b6", "#fb923c", "#a78bfa", "#60a5fa"];
