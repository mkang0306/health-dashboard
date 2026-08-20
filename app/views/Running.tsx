"use client";
import { useEffect, useState } from "react";

const PERIODS = ["1w", "1m", "3m", "6m", "1y", "all"] as const;

interface RunRow {
  id: number;
  date: string;
  name: string | null;
  type: string;
  distance_mi: number;
  moving_min: number;
  pace_per_mi_s: number | null;
  avg_hr: number | null;
  max_hr: number | null;
  elevation_ft: number;
  cadence: number | null;
}

interface RunningData {
  summary: {
    total_miles: number;
    total_runs: number;
    avg_per_week: number;
    avg_hr: number | null;
    avg_pace_per_mi_s: number | null;
  };
  recentRuns: RunRow[];
  weeklyMileage: { week: string; miles: number; runs: number }[];
  zoneSeconds: number[];
  zoneRunCount: number;
}

function fmtPace(s: number | null): string {
  if (!s) return "-";
  const m = Math.floor(s / 60);
  const sec = Math.round(s % 60);
  return `${m}:${sec.toString().padStart(2, "0")}`;
}

function fmtDate(d: string): string {
  const dt = new Date(d + "T12:00:00");
  return dt.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

const ZONE_LABELS = ["Z1 <120", "Z2 120-140", "Z3 140-160", "Z4 160-175", "Z5 175+"];
const ZONE_COLORS = ["#3b82f6", "#22c55e", "#eab308", "#f97316", "#ef4444"];

export default function Running() {
  const [period, setPeriod] = useState<string>("3m");
  const [data, setData] = useState<RunningData | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    fetch(`/api/running?period=${period}`)
      .then(r => r.json())
      .then(d => { setData(d); setLoading(false); })
      .catch(() => setLoading(false));
  }, [period]);

  const maxWeekMiles = data?.weeklyMileage.length
    ? Math.max(...data.weeklyMileage.map(w => w.miles), 1)
    : 1;
  const totalZoneS = data?.zoneSeconds.reduce((a, b) => a + b, 0) || 0;

  return (
    <div className="space-y-4">
      {/* Period selector */}
      <div className="flex rounded-lg overflow-hidden w-fit" style={{ border: "1px solid var(--border)", background: "var(--bg-elev)" }}>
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

      {loading ? (
        <div className="card p-16 text-center text-sm" style={{ color: "var(--text-faint)" }}>Loading...</div>
      ) : !data || data.summary.total_runs === 0 ? (
        <div className="card p-16 text-center text-sm" style={{ color: "var(--text-faint)" }}>
          No runs in this period.
        </div>
      ) : (
        <>
          {/* Summary stats */}
          <div className="grid grid-cols-4 gap-4">
            <div className="card p-5">
              <div className="text-[11px] font-medium uppercase tracking-widest mb-2" style={{ color: "var(--text-faint)" }}>Total Distance</div>
              <div className="flex items-baseline gap-1">
                <span className="text-3xl font-bold num">{data.summary.total_miles}</span>
                <span className="text-xs" style={{ color: "var(--text-faint)" }}>mi</span>
              </div>
              <div className="text-[11px] mt-1" style={{ color: "var(--text-dim)" }}>{data.summary.total_runs} runs</div>
            </div>
            <div className="card p-5">
              <div className="text-[11px] font-medium uppercase tracking-widest mb-2" style={{ color: "var(--text-faint)" }}>Avg / Week</div>
              <div className="flex items-baseline gap-1">
                <span className="text-3xl font-bold num">{data.summary.avg_per_week}</span>
                <span className="text-xs" style={{ color: "var(--text-faint)" }}>mi</span>
              </div>
            </div>
            <div className="card p-5">
              <div className="text-[11px] font-medium uppercase tracking-widest mb-2" style={{ color: "var(--text-faint)" }}>Avg Pace</div>
              <div className="flex items-baseline gap-1">
                <span className="text-3xl font-bold num">{fmtPace(data.summary.avg_pace_per_mi_s)}</span>
                <span className="text-xs" style={{ color: "var(--text-faint)" }}>/mi</span>
              </div>
            </div>
            <div className="card p-5">
              <div className="text-[11px] font-medium uppercase tracking-widest mb-2" style={{ color: "var(--text-faint)" }}>Avg HR</div>
              <div className="flex items-baseline gap-1">
                <span className="text-3xl font-bold num">{data.summary.avg_hr ?? "-"}</span>
                <span className="text-xs" style={{ color: "var(--text-faint)" }}>bpm</span>
              </div>
            </div>
          </div>

          {/* Weekly mileage chart */}
          <div className="card p-5">
            <div className="text-[11px] font-medium uppercase tracking-widest mb-4" style={{ color: "var(--text-faint)" }}>Weekly Mileage</div>
            <div className="flex items-end gap-1" style={{ height: 140 }}>
              {data.weeklyMileage.map(w => (
                <div key={w.week} className="flex-1 flex flex-col items-center justify-end group relative" style={{ height: "100%" }}>
                  <div
                    className="w-full rounded-t-sm transition-all"
                    style={{
                      height: `${Math.max((w.miles / maxWeekMiles) * 100, 1)}%`,
                      background: "var(--good)",
                      opacity: 0.85,
                    }}
                  />
                  {/* Tooltip */}
                  <div className="absolute bottom-full mb-1 hidden group-hover:block px-2 py-1 rounded text-[10px] whitespace-nowrap z-10"
                    style={{ background: "var(--bg-elev-2)", border: "1px solid var(--border)", color: "var(--text)" }}>
                    {fmtDate(w.week)}: {w.miles}mi ({w.runs})
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* HR Zone distribution */}
          {totalZoneS > 0 && (
            <div className="card p-5">
              <div className="text-[11px] font-medium uppercase tracking-widest mb-1" style={{ color: "var(--text-faint)" }}>
                HR Zone Distribution
              </div>
              <div className="text-[10px] mb-4" style={{ color: "var(--text-faint)" }}>
                Based on {data.zoneRunCount} run{data.zoneRunCount === 1 ? "" : "s"} with HR data (HR was connected recently, so older runs are excluded). By avg HR per run. Whoop max HR likely underestimates yours, so zones read high — use perceived effort as primary.
              </div>
              {/* Stacked bar */}
              <div className="flex w-full h-6 rounded-md overflow-hidden mb-3">
                {data.zoneSeconds.map((s, i) =>
                  s > 0 ? (
                    <div key={i} style={{ width: `${(s / totalZoneS) * 100}%`, background: ZONE_COLORS[i] }} />
                  ) : null
                )}
              </div>
              <div className="flex flex-wrap gap-x-4 gap-y-1.5">
                {data.zoneSeconds.map((s, i) => (
                  <div key={i} className="flex items-center gap-1.5">
                    <div className="w-2.5 h-2.5 rounded-sm" style={{ background: ZONE_COLORS[i] }} />
                    <span className="text-[11px]" style={{ color: "var(--text-dim)" }}>
                      {ZONE_LABELS[i]}: {totalZoneS > 0 ? Math.round((s / totalZoneS) * 100) : 0}%
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Recent runs table */}
          <div className="card p-5">
            <div className="text-[11px] font-medium uppercase tracking-widest mb-4" style={{ color: "var(--text-faint)" }}>Recent Runs</div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-[10px] uppercase tracking-wider" style={{ color: "var(--text-faint)" }}>
                    <th className="text-left font-medium pb-2">Date</th>
                    <th className="text-left font-medium pb-2">Name</th>
                    <th className="text-right font-medium pb-2">Dist</th>
                    <th className="text-right font-medium pb-2">Time</th>
                    <th className="text-right font-medium pb-2">Pace</th>
                    <th className="text-right font-medium pb-2">Avg HR</th>
                    <th className="text-right font-medium pb-2">Elev</th>
                  </tr>
                </thead>
                <tbody>
                  {data.recentRuns.map(r => (
                    <tr key={r.id} style={{ borderTop: "1px solid var(--border)" }}>
                      <td className="py-2 text-xs" style={{ color: "var(--text-dim)" }}>{fmtDate(r.date)}</td>
                      <td className="py-2 text-xs truncate max-w-[160px]">{r.name}</td>
                      <td className="py-2 text-right num">{r.distance_mi}</td>
                      <td className="py-2 text-right num" style={{ color: "var(--text-dim)" }}>{r.moving_min}m</td>
                      <td className="py-2 text-right num">{fmtPace(r.pace_per_mi_s)}</td>
                      <td className="py-2 text-right num" style={{ color: "var(--text-dim)" }}>{r.avg_hr ?? "-"}</td>
                      <td className="py-2 text-right num" style={{ color: "var(--text-dim)" }}>{r.elevation_ft}ft</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
