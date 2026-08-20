"use client";
import { useEffect, useState } from "react";
import HRVChart from "../components/HRVChart";
import {
  AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid,
} from "recharts";

const PERIODS = ["1w", "1m", "3m", "6m", "1y"] as const;
const METRICS = [
  { key: "hrv", label: "HRV" },
  { key: "rhr", label: "RHR" },
  { key: "recovery", label: "Recovery" },
  { key: "sleep_hours", label: "Sleep" },
  { key: "strain", label: "Strain" },
  { key: "spo2", label: "SpO2" },
  { key: "sleep_efficiency", label: "Sleep Eff" },
  { key: "rem_pct", label: "REM %" },
  { key: "deep_pct", label: "Deep %" },
  { key: "respiratory_rate", label: "Resp Rate" },
  { key: "skin_temp", label: "Skin Temp" },
];

function fmtDate(d: string) {
  const [, m, day] = d.split("-");
  return `${parseInt(m)}/${parseInt(day)}`;
}

function msToHours(ms: number | null): number {
  return ms ? +(ms / 3600000).toFixed(1) : 0;
}

export default function Trends() {
  const [period, setPeriod] = useState<string>("1m");
  const [activeMetrics, setActiveMetrics] = useState<string[]>(["hrv", "recovery"]);
  const [data, setData] = useState<any[]>([]);
  const [showRolling, setShowRolling] = useState(true);
  const [showEvents, setShowEvents] = useState(true);
  const [showRunning, setShowRunning] = useState(false);
  const [showSleepArch, setShowSleepArch] = useState(false);

  useEffect(() => {
    fetch(`/api/trends?period=${period}`)
      .then(r => r.json())
      .then(d => setData(d.series || []))
      .catch(() => {});
  }, [period]);

  const toggleMetric = (m: string) => {
    setActiveMetrics(prev =>
      prev.includes(m) ? prev.filter(x => x !== m) : [...prev, m]
    );
  };

  // Sleep architecture data
  const sleepArchData = showSleepArch ? data.map(d => ({
    date: d.date,
    deep: msToHours(d.deep_ms),
    light: msToHours(d.light_ms),
    rem: msToHours(d.rem_ms),
    awake: msToHours(d.awake_ms),
  })).filter(d => d.deep + d.light + d.rem + d.awake > 0) : [];

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-3">
        {/* Period selector */}
        <div className="flex rounded-lg overflow-hidden" style={{ border: "1px solid var(--border)", background: "var(--bg-elev)" }}>
          {PERIODS.map(p => (
            <button
              key={p}
              onClick={() => setPeriod(p)}
              className="px-3.5 py-1.5 text-[11px] font-medium transition-colors"
              style={{
                color: period === p ? "var(--text)" : "var(--text-faint)",
                background: period === p ? "var(--bg-hover)" : "transparent",
              }}
            >
              {p.toUpperCase()}
            </button>
          ))}
        </div>

        {/* Metric toggles */}
        <div className="flex gap-1.5 flex-wrap">
          {METRICS.map(m => {
            const active = activeMetrics.includes(m.key);
            return (
              <button
                key={m.key}
                onClick={() => toggleMetric(m.key)}
                className="px-2.5 py-1 text-[11px] font-medium rounded-md transition-all"
                style={{
                  color: active ? "var(--text)" : "var(--text-faint)",
                  background: active ? "var(--bg-hover)" : "transparent",
                  border: `1px solid ${active ? "var(--border-strong)" : "var(--border)"}`,
                }}
              >
                {m.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Overlay toggles */}
      <div className="flex gap-2 flex-wrap">
        {[
          { key: "rolling", label: "7-Day Avg", state: showRolling, set: setShowRolling },
          { key: "events", label: "Events", state: showEvents, set: setShowEvents },
          { key: "running", label: "Running", state: showRunning, set: setShowRunning },
          { key: "sleep", label: "Sleep Architecture", state: showSleepArch, set: setShowSleepArch },
        ].map(t => (
          <button
            key={t.key}
            onClick={() => t.set(!t.state)}
            className="px-2.5 py-1 text-[10px] font-medium rounded-md transition-all"
            style={{
              color: t.state ? "var(--text)" : "var(--text-faint)",
              background: t.state ? "var(--accent-soft, rgba(88,166,255,0.1))" : "transparent",
              border: `1px solid ${t.state ? "var(--accent, #58a6ff)" : "var(--border)"}`,
            }}
          >
            {t.label}
          </button>
        ))}
      </div>

      {data.length > 0 ? (
        <>
          <HRVChart
            data={data}
            metrics={activeMetrics}
            showRolling={showRolling}
            showEvents={showEvents}
            showRunning={showRunning}
          />

          {/* Sleep Architecture stacked area */}
          {showSleepArch && sleepArchData.length > 0 && (
            <div className="card-flush">
              <div className="px-5 py-3" style={{ borderBottom: "1px solid var(--border)" }}>
                <span className="text-xs font-medium" style={{ color: "var(--text-dim)" }}>Sleep Architecture</span>
              </div>
              <div className="p-4" style={{ height: 220 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={sleepArchData} margin={{ top: 8, right: 8, bottom: 0, left: -16 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border-muted)" />
                    <XAxis
                      dataKey="date" tickFormatter={fmtDate}
                      tick={{ fill: "var(--text-faint)", fontSize: 11 }}
                      axisLine={false} tickLine={false} minTickGap={40}
                    />
                    <YAxis
                      tick={{ fill: "var(--text-faint)", fontSize: 11 }}
                      axisLine={false} tickLine={false}
                      label={{ value: "hours", angle: -90, position: "insideLeft", style: { fill: "var(--text-faint)", fontSize: 10 } }}
                    />
                    <Tooltip
                      contentStyle={{
                        background: "var(--bg-elev)", border: "1px solid var(--border)",
                        borderRadius: 10, fontSize: 12, padding: "8px 12px",
                      }}
                      labelFormatter={fmtDate}
                      formatter={(value: any, name: string) => [`${value}h`, name.charAt(0).toUpperCase() + name.slice(1)]}
                    />
                    <Area type="monotone" dataKey="deep" stackId="1" stroke="#16b364" fill="#16b364" fillOpacity={0.6} name="Deep" isAnimationActive={false} />
                    <Area type="monotone" dataKey="rem" stackId="1" stroke="#a78bfa" fill="#a78bfa" fillOpacity={0.6} name="REM" isAnimationActive={false} />
                    <Area type="monotone" dataKey="light" stackId="1" stroke="#58a6ff" fill="#58a6ff" fillOpacity={0.3} name="Light" isAnimationActive={false} />
                    <Area type="monotone" dataKey="awake" stackId="1" stroke="#e5484d" fill="#e5484d" fillOpacity={0.3} name="Awake" isAnimationActive={false} />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
              {/* Legend */}
              <div className="px-5 pb-3 flex gap-4">
                {[
                  { label: "Deep", color: "#16b364" },
                  { label: "REM", color: "#a78bfa" },
                  { label: "Light", color: "#58a6ff" },
                  { label: "Awake", color: "#e5484d" },
                ].map(l => (
                  <div key={l.label} className="flex items-center gap-1.5">
                    <div className="w-2.5 h-2.5 rounded-sm" style={{ background: l.color, opacity: 0.6 }} />
                    <span className="text-[10px]" style={{ color: "var(--text-faint)" }}>{l.label}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      ) : (
        <div className="card p-16 text-center">
          <div className="text-sm" style={{ color: "var(--text-faint)" }}>
            No data yet. Sync your Whoop data to see trends.
          </div>
        </div>
      )}
    </div>
  );
}
