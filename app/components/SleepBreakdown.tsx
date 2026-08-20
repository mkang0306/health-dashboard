"use client";

interface SleepBreakdownProps {
  total_ms: number | null;
  rem_ms: number | null;
  sws_ms: number | null;
  light_ms: number | null;
  awake_ms: number | null;
  efficiency: number | null;
  respiratory_rate?: number | null;
  sleep_debt_ms?: number | null;
}

function msToH(ms: number | null): string {
  if (ms == null) return "—";
  const totalMin = Math.round(ms / 60000);
  if (totalMin < 60) return `${totalMin}m`;
  const h = Math.floor(totalMin / 60);
  const m = totalMin % 60;
  return `${h}:${m.toString().padStart(2, "0")}`;
}

function msToHoursNum(ms: number | null): string {
  if (ms == null) return "—";
  return (ms / 3600000).toFixed(1);
}

function pct(part: number | null, total: number | null): number {
  if (!part || !total || total === 0) return 0;
  return (part / total) * 100;
}

const STAGES = [
  { key: "awake_ms" as const, label: "Awake", color: "var(--sleep-awake)" },
  { key: "light_ms" as const, label: "Light", color: "var(--sleep-light)" },
  { key: "rem_ms" as const, label: "REM", color: "var(--sleep-rem)" },
  { key: "sws_ms" as const, label: "Deep", color: "var(--sleep-deep)" },
];

export default function SleepBreakdown({
  total_ms, rem_ms, sws_ms, light_ms, awake_ms, efficiency, respiratory_rate, sleep_debt_ms,
}: SleepBreakdownProps) {
  const data = { awake_ms, light_ms, rem_ms, sws_ms };
  const sleepTime = (total_ms ?? 0) - (awake_ms ?? 0);

  return (
    <div className="card p-5">
      <div className="flex items-center justify-between mb-4">
        <span className="text-[11px] font-medium uppercase tracking-widest" style={{ color: "var(--text-faint)" }}>
          Sleep Stages
        </span>
        <span className="text-lg font-bold num" style={{ color: "var(--text)" }}>
          {msToH(sleepTime > 0 ? sleepTime : total_ms)}
        </span>
      </div>

      {/* Stacked bar */}
      <div className="flex h-8 rounded-lg overflow-hidden mb-4 gap-0.5">
        {STAGES.map(({ key, color }) => {
          const w = pct(data[key], total_ms);
          return w > 0 ? (
            <div
              key={key}
              style={{
                width: `${w}%`,
                backgroundColor: color,
                minWidth: "3px",
                borderRadius: "4px",
              }}
            />
          ) : null;
        })}
      </div>

      {/* Stage details */}
      <div className="space-y-2.5">
        {STAGES.map(({ key, label, color }) => {
          const p = pct(data[key], total_ms);
          return (
            <div key={key} className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <div className="w-2.5 h-2.5 rounded-sm" style={{ backgroundColor: color }} />
                <span className="text-xs" style={{ color: "var(--text-dim)" }}>{label}</span>
              </div>
              <div className="flex items-center gap-3">
                <span className="text-xs num font-mono" style={{ color: "var(--text-dim)" }}>
                  {p > 0 ? `${p.toFixed(0)}%` : "—"}
                </span>
                <span className="text-xs num font-mono font-medium w-14 text-right">
                  {msToHoursNum(data[key])}h
                </span>
              </div>
            </div>
          );
        })}
      </div>

      {/* Bottom stats */}
      <div className="mt-4 pt-3 space-y-2" style={{ borderTop: "1px solid var(--border)" }}>
        {efficiency != null && (
          <div className="flex items-center justify-between text-xs">
            <span style={{ color: "var(--text-faint)" }}>Efficiency</span>
            <span
              className="num font-mono font-medium"
              style={{ color: efficiency >= 85 ? "var(--good)" : efficiency >= 70 ? "var(--warn)" : "var(--bad)" }}
            >
              {efficiency.toFixed(0)}%
            </span>
          </div>
        )}
        {respiratory_rate != null && (
          <div className="flex items-center justify-between text-xs">
            <span style={{ color: "var(--text-faint)" }}>Respiratory Rate</span>
            <span className="num font-mono font-medium">
              {respiratory_rate.toFixed(1)} <span style={{ color: "var(--text-faint)" }}>rpm</span>
            </span>
          </div>
        )}
        {sleep_debt_ms != null && sleep_debt_ms > 0 && (
          <div className="flex items-center justify-between text-xs">
            <span style={{ color: "var(--text-faint)" }}>Sleep Debt</span>
            <span className="num font-mono font-medium" style={{ color: "var(--warn)" }}>
              {(sleep_debt_ms / 3600000).toFixed(1)}h
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
