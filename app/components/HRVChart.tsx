"use client";
import { useMemo, useState } from "react";
import {
  Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid,
  ComposedChart, ReferenceArea, ReferenceDot, ReferenceLine, Bar, Area,
} from "recharts";

interface DataPoint {
  date: string;
  [key: string]: any;
}

interface HRVChartProps {
  data: DataPoint[];
  metrics: string[];
  showRolling?: boolean;
  showEvents?: boolean;
  showRunning?: boolean;
}

const METRIC_CONFIG: Record<string, { color: string; label: string; yAxisId: string; unit: string }> = {
  hrv: { color: "#58a6ff", label: "HRV", yAxisId: "left", unit: "ms" },
  rhr: { color: "#e5484d", label: "RHR", yAxisId: "left", unit: "bpm" },
  recovery: { color: "#16b364", label: "Recovery", yAxisId: "right", unit: "%" },
  sleep_hours: { color: "#a78bfa", label: "Sleep", yAxisId: "left", unit: "h" },
  strain: { color: "#00b4d8", label: "Strain", yAxisId: "right", unit: "" },
  spo2: { color: "#79c0ff", label: "SpO2", yAxisId: "right", unit: "%" },
  sleep_efficiency: { color: "#7ee787", label: "Sleep Eff", yAxisId: "right", unit: "%" },
  rem_pct: { color: "#a78bfa", label: "REM %", yAxisId: "right", unit: "%" },
  deep_pct: { color: "#16b364", label: "Deep %", yAxisId: "right", unit: "%" },
  respiratory_rate: { color: "#f0883e", label: "Resp Rate", yAxisId: "left", unit: "rpm" },
  skin_temp: { color: "#ff7b72", label: "Skin Temp", yAxisId: "left", unit: "°C" },
  run_miles: { color: "#fbbf24", label: "Run", yAxisId: "right", unit: "mi" },
};

// Rolling average keys
const ROLLING_KEYS: Record<string, string> = {
  hrv: "hrv_7d",
  rhr: "rhr_7d",
  recovery: "recovery_7d",
  sleep_hours: "sleep_hours_7d",
};

const EVENT_ICONS: Record<string, { color: string; label: string }> = {
  travel: { color: "#f97316", label: "Travel" },
  gym: { color: "#8b5cf6", label: "Gym" },
  meditation: { color: "#06b6d4", label: "Meditate" },
};

export default function HRVChart({ data, metrics, showRolling = true, showEvents = true, showRunning = false }: HRVChartProps) {
  const [dragStart, setDragStart] = useState<string | null>(null);
  const [dragEnd, setDragEnd] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState(false);

  const formatDate = (d: string) => {
    const [, m, day] = d.split("-");
    return `${parseInt(m)}/${parseInt(day)}`;
  };

  // Compute selection stats
  const selection = useMemo(() => {
    if (!dragStart || !dragEnd || dragStart === dragEnd) return null;
    const idxA = data.findIndex((d) => d.date === dragStart);
    const idxB = data.findIndex((d) => d.date === dragEnd);
    if (idxA < 0 || idxB < 0) return null;
    const [lo, hi] = idxA <= idxB ? [idxA, idxB] : [idxB, idxA];
    const days = hi - lo;

    const metricStats: Array<{
      key: string; label: string; color: string; unit: string;
      startVal: number; endVal: number; avg: number; min: number; max: number;
      delta: number; deltaPct: number;
    }> = [];

    for (const m of metrics) {
      const cfg = METRIC_CONFIG[m];
      if (!cfg) continue;
      const values: number[] = [];
      let startVal: number | null = null;
      let endVal: number | null = null;
      for (let i = lo; i <= hi; i++) {
        const v = data[i][m] as number | null;
        if (v != null) {
          values.push(v);
          if (startVal == null) startVal = v;
          endVal = v;
        }
      }
      if (values.length > 0 && startVal != null && endVal != null) {
        const avg = values.reduce((a, b) => a + b, 0) / values.length;
        const delta = endVal - startVal;
        const deltaPct = startVal ? (delta / startVal) * 100 : 0;
        metricStats.push({
          key: m, label: cfg.label, color: cfg.color, unit: cfg.unit,
          startVal, endVal, avg,
          min: Math.min(...values), max: Math.max(...values),
          delta, deltaPct,
        });
      }
    }

    return { startDate: data[lo].date, endDate: data[hi].date, days, metrics: metricStats };
  }, [dragStart, dragEnd, data, metrics]);

  const handleMouseDown = (e: { activeLabel?: string } | null) => {
    if (!e?.activeLabel) return;
    setDragStart(e.activeLabel);
    setDragEnd(e.activeLabel);
    setIsDragging(true);
  };
  const handleMouseMove = (e: { activeLabel?: string } | null) => {
    if (!isDragging || !e?.activeLabel) return;
    setDragEnd(e.activeLabel);
  };
  const handleMouseUp = () => setIsDragging(false);
  const clearSelection = () => { setDragStart(null); setDragEnd(null); };

  // Collect event dates for markers
  const eventDates = useMemo(() => {
    if (!showEvents) return [];
    return data
      .filter(d => d.events && d.events.length > 0)
      .map(d => ({ date: d.date, events: d.events as string[] }));
  }, [data, showEvents]);

  // Check if running data exists
  const hasRunData = showRunning && data.some(d => d.run_miles != null && d.run_miles > 0);
  const allMetrics = hasRunData ? [...metrics, "run_miles"] : metrics;

  return (
    <div className="card-flush">
      <div className="px-5 py-3 flex items-center justify-between" style={{ borderBottom: "1px solid var(--border)" }}>
        <div className="flex items-center gap-3">
          <span className="text-xs font-medium" style={{ color: "var(--text-dim)" }}>
            Drag to compare any range
          </span>
          {selection && (
            <button onClick={clearSelection} className="text-[10px] uppercase tracking-wider px-2 py-0.5 rounded"
              style={{ color: "var(--accent)", background: "var(--accent-soft)" }}>
              Clear
            </button>
          )}
        </div>
        <div className="flex items-center gap-3">
          {showRolling && (
            <span className="text-[10px]" style={{ color: "var(--text-faint)" }}>
              Dashed = 7-day avg
            </span>
          )}
          {selection && (
            <span className="text-[11px]" style={{ color: "var(--text-faint)" }}>
              {formatDate(selection.startDate)} → {formatDate(selection.endDate)} · {selection.days}d
            </span>
          )}
        </div>
      </div>

      <div className="p-4 select-none" style={{ height: 360 }}>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart
            data={data}
            margin={{ top: 8, right: 8, bottom: 0, left: -16 }}
            onMouseDown={handleMouseDown}
            onMouseMove={handleMouseMove}
            onMouseUp={handleMouseUp}
            onMouseLeave={handleMouseUp}
          >
            <CartesianGrid strokeDasharray="3 3" stroke="var(--border-muted)" />
            <XAxis
              dataKey="date" tickFormatter={formatDate}
              tick={{ fill: "var(--text-faint)", fontSize: 11 }}
              axisLine={false} tickLine={false} minTickGap={40}
            />
            <YAxis yAxisId="left" tick={{ fill: "var(--text-faint)", fontSize: 11 }} axisLine={false} tickLine={false} />
            <YAxis yAxisId="right" orientation="right" tick={{ fill: "var(--text-faint)", fontSize: 11 }} axisLine={false} tickLine={false} />

            {!selection && (
              <Tooltip
                contentStyle={{
                  background: "var(--bg-elev)", border: "1px solid var(--border)",
                  borderRadius: 10, fontSize: 12, padding: "8px 12px",
                }}
                labelStyle={{ color: "var(--text-dim)", marginBottom: 4 }}
                labelFormatter={(d) => {
                  const [y, m, day] = (d as string).split("-");
                  return `${parseInt(m)}/${parseInt(day)}/${y}`;
                }}
                formatter={(value: any, name: string) => {
                  // Hide rolling average lines from tooltip
                  if (name.endsWith(" (7d)")) return [null, null];
                  return [value, name];
                }}
              />
            )}

            {/* Selection highlight */}
            {dragStart && dragEnd && dragStart !== dragEnd && (
              <ReferenceArea x1={dragStart} x2={dragEnd} strokeOpacity={0} fill="#58a6ff" fillOpacity={0.08} />
            )}

            {/* Event markers — vertical lines */}
            {showEvents && eventDates.map(({ date, events }) => (
              <ReferenceLine
                key={`evt-${date}`}
                x={date}
                yAxisId="left"
                stroke={EVENT_ICONS[events[0]]?.color || "#888"}
                strokeDasharray="2 4"
                strokeOpacity={0.5}
              />
            ))}

            {/* Running bars (if enabled) */}
            {hasRunData && (
              <Bar
                dataKey="run_miles"
                yAxisId="right"
                fill="#fbbf24"
                fillOpacity={0.3}
                stroke="#fbbf24"
                strokeWidth={0}
                barSize={6}
                name="Run (mi)"
                isAnimationActive={false}
              />
            )}

            {/* Data lines */}
            {metrics.map(m => {
              const cfg = METRIC_CONFIG[m];
              if (!cfg) return null;
              return (
                <Line
                  key={m} type="monotone" dataKey={m} stroke={cfg.color}
                  strokeWidth={2} dot={false} yAxisId={cfg.yAxisId}
                  name={cfg.label} connectNulls isAnimationActive={false}
                  activeDot={!selection ? { r: 3, fill: cfg.color, stroke: "var(--bg)", strokeWidth: 2 } : false}
                />
              );
            })}

            {/* Rolling averages (dashed lines) */}
            {showRolling && metrics.map(m => {
              const rollKey = ROLLING_KEYS[m];
              if (!rollKey) return null;
              const cfg = METRIC_CONFIG[m];
              return (
                <Line
                  key={`roll-${m}`} type="monotone" dataKey={rollKey}
                  stroke={cfg.color} strokeWidth={1.5} strokeDasharray="4 3"
                  strokeOpacity={0.5}
                  dot={false} yAxisId={cfg.yAxisId}
                  name={`${cfg.label} (7d)`} connectNulls isAnimationActive={false}
                  activeDot={false}
                />
              );
            })}

            {/* Selection endpoint dots */}
            {selection && selection.metrics.map(ms => {
              const cfg = METRIC_CONFIG[ms.key];
              return [
                <ReferenceDot key={`s-${ms.key}`} x={selection.startDate} y={ms.startVal}
                  yAxisId={cfg.yAxisId} r={4} fill={ms.color} stroke="var(--bg)" strokeWidth={2} />,
                <ReferenceDot key={`e-${ms.key}`} x={selection.endDate} y={ms.endVal}
                  yAxisId={cfg.yAxisId} r={4} fill={ms.color} stroke="var(--bg)" strokeWidth={2} />,
              ];
            })}
          </ComposedChart>
        </ResponsiveContainer>
      </div>

      {/* Event legend */}
      {showEvents && eventDates.length > 0 && (
        <div className="px-5 pb-2 flex items-center gap-3">
          {Object.entries(EVENT_ICONS).map(([key, { color, label }]) => {
            if (!eventDates.some(e => e.events.includes(key))) return null;
            return (
              <div key={key} className="flex items-center gap-1">
                <div className="w-3 h-px" style={{ background: color, opacity: 0.6 }} />
                <span className="text-[10px]" style={{ color: "var(--text-faint)" }}>{label}</span>
              </div>
            );
          })}
        </div>
      )}

      {/* Selection stats panel */}
      {selection && selection.metrics.length > 0 && (
        <div className="selection-stats px-5 pb-4">
          <div className="rounded-lg p-3" style={{ background: "var(--bg-elev-2)", border: "1px solid var(--border)" }}>
            <div className="grid gap-2" style={{ gridTemplateColumns: `repeat(${Math.min(selection.metrics.length, 4)}, 1fr)` }}>
              {selection.metrics.map(ms => (
                <div key={ms.key} className="space-y-1">
                  <div className="flex items-center gap-1.5">
                    <div className="w-2 h-2 rounded-full" style={{ background: ms.color }} />
                    <span className="text-[11px] font-medium" style={{ color: ms.color }}>{ms.label}</span>
                  </div>
                  <div className="flex items-baseline gap-1">
                    <span className="text-sm font-bold num">{ms.avg.toFixed(1)}</span>
                    <span className="text-[10px]" style={{ color: "var(--text-faint)" }}>avg {ms.unit}</span>
                  </div>
                  <div className="text-[11px] num" style={{ color: ms.delta >= 0 ? "var(--good)" : "var(--bad)" }}>
                    {ms.delta >= 0 ? "+" : ""}{ms.delta.toFixed(1)} ({ms.deltaPct >= 0 ? "+" : ""}{ms.deltaPct.toFixed(1)}%)
                  </div>
                  <div className="text-[10px] num" style={{ color: "var(--text-faint)" }}>
                    {ms.min.toFixed(1)} – {ms.max.toFixed(1)} range
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
