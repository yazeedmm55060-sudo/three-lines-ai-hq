"use client";

// Recharts wrappers styled for the dark theme. Imported lazily (see lazy.tsx).

import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { compact, fullNumber } from "@/lib/format";
import { useT } from "@/lib/i18n";

export interface Series {
  key: string;
  label: string;
  color: string;
}

const AXIS = { fill: "#7d879e", fontSize: 11 };
const GRID = "rgba(125,135,158,0.12)";

function Tip({ active, payload, label, unit }: { active?: boolean; payload?: any[]; label?: string | number; unit?: string }) {
  const { t } = useT();
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-xl border border-line2 bg-panel px-3 py-2 text-xs shadow-2xl">
      {label !== undefined && <div className="mb-1 font-medium text-fg">{typeof label === "string" ? t(label) : label}</div>}
      {payload.map((p) => (
        <div key={p.dataKey ?? p.name} className="flex items-center gap-2 text-soft">
          <span className="size-2 rounded-full" style={{ background: p.color ?? p.payload?.color }} />
          <span>{t(p.name)}</span>
          <span className="num ms-auto ps-4 font-medium text-fg">
            {fullNumber(Number(p.value))}
            {unit ? ` ${unit}` : ""}
          </span>
        </div>
      ))}
    </div>
  );
}

export function AreaTrend({ data, xKey, series, height = 240, unit }: { data: any[]; xKey: string; series: Series[]; height?: number; unit?: string }) {
  const { t } = useT();
  return (
    <div dir="ltr">
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
        <defs>
          {series.map((s) => (
            <linearGradient key={s.key} id={`g-${s.key}`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={s.color} stopOpacity={0.35} />
              <stop offset="100%" stopColor={s.color} stopOpacity={0} />
            </linearGradient>
          ))}
        </defs>
        <CartesianGrid stroke={GRID} vertical={false} />
        <XAxis dataKey={xKey} tick={AXIS} tickLine={false} axisLine={false} />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} width={44} tickFormatter={(v) => compact(Number(v))} allowDecimals={false} />
        <Tooltip content={<Tip unit={unit} />} cursor={{ stroke: "#2a3557" }} />
        {series.map((s) => (
          <Area key={s.key} type="monotone" dataKey={s.key} name={t(s.label)} stroke={s.color} strokeWidth={2} fill={`url(#g-${s.key})`} isAnimationActive={false} />
        ))}
      </AreaChart>
    </ResponsiveContainer>
    </div>
  );
}

export function BarSeries({
  data,
  xKey,
  series,
  height = 240,
  horizontal,
  unit,
}: {
  data: any[];
  xKey: string;
  series: Series[];
  height?: number;
  horizontal?: boolean;
  unit?: string;
}) {
  const { t } = useT();
  const label = (v: unknown) => t(String(v));
  return (
    <div dir="ltr">
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} layout={horizontal ? "vertical" : "horizontal"} margin={{ top: 8, right: 12, left: 0, bottom: 0 }} barCategoryGap="28%">
        <CartesianGrid stroke={GRID} vertical={Boolean(horizontal)} horizontal={!horizontal} />
        {horizontal ? (
          <>
            <XAxis type="number" tick={AXIS} tickLine={false} axisLine={false} tickFormatter={(v) => compact(Number(v))} allowDecimals={false} />
            <YAxis type="category" dataKey={xKey} tick={AXIS} tickLine={false} axisLine={false} width={120} tickFormatter={label} />
          </>
        ) : (
          <>
            <XAxis dataKey={xKey} tick={AXIS} tickLine={false} axisLine={false} tickFormatter={label} />
            <YAxis tick={AXIS} tickLine={false} axisLine={false} width={44} tickFormatter={(v) => compact(Number(v))} allowDecimals={false} />
          </>
        )}
        <Tooltip content={<Tip unit={unit} />} cursor={{ fill: "rgba(124,140,255,0.06)" }} />
        {series.map((s) => (
          <Bar key={s.key} dataKey={s.key} name={t(s.label)} fill={s.color} radius={horizontal ? [0, 5, 5, 0] : [5, 5, 0, 0]} maxBarSize={34} isAnimationActive={false} />
        ))}
      </BarChart>
    </ResponsiveContainer>
    </div>
  );
}

export function Donut({ data, height = 220, unit }: { data: { name: string; value: number; color: string }[]; height?: number; unit?: string }) {
  return (
    <div dir="ltr">
    <ResponsiveContainer width="100%" height={height}>
      <PieChart>
        <Tooltip content={<Tip unit={unit} />} />
        <Pie data={data} dataKey="value" nameKey="name" innerRadius="58%" outerRadius="86%" paddingAngle={2} stroke="none" isAnimationActive={false}>
          {data.map((d) => (
            <Cell key={d.name} fill={d.color} />
          ))}
        </Pie>
      </PieChart>
    </ResponsiveContainer>
    </div>
  );
}

export const PALETTE = ["#7c8cff", "#38d6ee", "#34d399", "#fbbf24", "#f472b6", "#fb923c", "#a78bfa", "#60a5fa"];
