"use client";

interface MetricCardProps {
  label: string;
  value: string | number | null;
  unit?: string;
  subtitle?: string;
  trend?: { value: number; label: string };
  color?: "good" | "warn" | "bad" | "accent" | "strain" | "default";
  large?: boolean;
}

const COLOR_MAP: Record<string, string> = {
  good: "var(--good)",
  warn: "var(--warn)",
  bad: "var(--bad)",
  accent: "var(--accent)",
  strain: "var(--strain-blue)",
  default: "var(--text)",
};

export default function MetricCard({ label, value, unit, subtitle, trend, color = "default", large = false }: MetricCardProps) {
  return (
    <div className="card p-5">
      <div className="text-[11px] font-medium uppercase tracking-widest" style={{ color: "var(--text-faint)" }}>
        {label}
      </div>
      <div className={`mt-2 flex items-baseline gap-1.5`}>
        <span
          className={`${large ? "text-4xl" : "text-3xl"} font-bold num`}
          style={{ color: COLOR_MAP[color] }}
        >
          {value ?? "—"}
        </span>
        {unit && (
          <span className="text-sm font-medium" style={{ color: "var(--text-faint)" }}>
            {unit}
          </span>
        )}
      </div>
      {(subtitle || trend) && (
        <div className="mt-2 flex items-center gap-2 text-xs" style={{ color: "var(--text-dim)" }}>
          {trend && (
            <span className="flex items-center gap-0.5" style={{ color: trend.value >= 0 ? "var(--good)" : "var(--bad)" }}>
              <span className="text-[10px]">{trend.value >= 0 ? "▲" : "▼"}</span>
              {Math.abs(trend.value).toFixed(1)} {trend.label}
            </span>
          )}
          {subtitle && <span>{subtitle}</span>}
        </div>
      )}
    </div>
  );
}
