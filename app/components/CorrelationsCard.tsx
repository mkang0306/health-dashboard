"use client";
import { useEffect, useState } from "react";

interface Correlation {
  factor_a: string;
  factor_b: string;
  pearson_r: number;
  p_value: number;
  n_observations: number;
}

interface CorrelationsData {
  significant: Correlation[];
  notable: Correlation[];
  all: Correlation[];
  underpowered_count: number;
  total_pairs: number;
  coverage: { days: number; earliest: string | null; latest: string | null };
  last_computed: string | null;
}

const FACTOR_LABELS: Record<string, string> = {
  mouth_tape: "Mouth Tape",
  meditation: "Meditation",
  journal: "Journal",
  read: "Reading",
  career_dev: "Career Dev",
  gym_type: "Gym Day",
  hydration: "Hydration",
  stress: "Stress",
  energy: "Energy",
  social: "Social",
  travel: "Travel",
  nap: "Nap",
  day_rating: "Day Rating",
  screen_time_iphone: "Phone Screen",
  screen_time_mac: "Mac Screen",
  spotify_minutes: "Spotify",
};

const METRIC_LABELS: Record<string, string> = {
  next_day_recovery: "Recovery",
  next_day_hrv: "HRV",
  next_day_rhr: "RHR",
  next_day_spo2: "SpO2",
  next_day_sleep_efficiency: "Sleep Eff",
  next_day_respiratory_rate: "Resp Rate",
  same_day_recovery: "Recovery (same)",
  same_day_hrv: "HRV (same)",
};

function label(factor: string): string {
  return FACTOR_LABELS[factor] || factor;
}

function metricLabel(metric: string): string {
  return METRIC_LABELS[metric] || metric;
}

export default function CorrelationsCard() {
  const [data, setData] = useState<CorrelationsData | null>(null);
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    fetch("/api/correlations")
      .then(r => r.json())
      .then(d => setData(d))
      .catch(() => {});
  }, []);

  if (!data) return null;

  const hasSig = data.significant.length > 0;
  const hasNotable = data.notable.length > 0;
  const days = data.coverage.days;
  const allList = data.all || [];

  return (
    <div className="card p-5">
      <div className="flex items-center justify-between mb-3">
        <div className="text-[11px] font-medium uppercase tracking-widest" style={{ color: "var(--text-faint)" }}>
          Personal Correlations
        </div>
        <div className="text-[10px]" style={{ color: "var(--text-faint)" }}>
          {days} days of data
        </div>
      </div>

      {!hasSig && !hasNotable ? (
        <div className="text-sm" style={{ color: "var(--text-dim)" }}>
          <div className="mb-2">Collecting data — need {Math.max(0, 7 - days)} more days of check-ins for initial correlations.</div>
          <div className="w-full rounded-full h-1.5" style={{ background: "var(--bg-elev-2)" }}>
            <div
              className="rounded-full h-1.5 transition-all"
              style={{ width: `${Math.min(100, (days / 7) * 100)}%`, background: "var(--accent)" }}
            />
          </div>
          <div className="text-[10px] mt-1" style={{ color: "var(--text-faint)" }}>
            {data.total_pairs} factor-metric pairs being tracked
          </div>
        </div>
      ) : (
        <div className="space-y-2">
          {(showAll ? allList : data.significant.slice(0, 6)).map((c, i) => {
            const weak = c.p_value >= 0.05; // dim not-yet-significant ones in browse mode
            return (
              <div key={i} className="flex items-center justify-between text-sm" style={showAll && weak ? { opacity: 0.5 } : undefined}>
                <div className="flex items-center gap-1.5">
                  <span style={{ color: c.pearson_r > 0 ? "var(--good)" : "var(--bad)" }}>
                    {c.pearson_r > 0 ? "↑" : "↓"}
                  </span>
                  <span style={{ color: "var(--text-dim)" }}>
                    {label(c.factor_a)} → {metricLabel(c.factor_b)}
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <span className="num font-semibold" style={{ color: c.pearson_r > 0 ? "var(--good)" : "var(--bad)" }}>
                    {c.pearson_r > 0 ? "+" : ""}{(c.pearson_r * 100).toFixed(0)}%
                  </span>
                  <span className="text-[10px]" style={{ color: "var(--text-faint)" }}>
                    n={c.n_observations}
                  </span>
                </div>
              </div>
            );
          })}

          {!showAll && hasNotable && data.significant.length < 3 && (
            <>
              <div className="text-[10px] mt-2" style={{ color: "var(--text-faint)" }}>Emerging (p &lt; 0.10)</div>
              {data.notable.slice(0, 3).map((c, i) => (
                <div key={`n${i}`} className="flex items-center justify-between text-sm" style={{ opacity: 0.7 }}>
                  <span style={{ color: "var(--text-dim)" }}>
                    {c.pearson_r > 0 ? "↑" : "↓"} {label(c.factor_a)} → {metricLabel(c.factor_b)}
                  </span>
                  <span className="num text-xs" style={{ color: "var(--text-faint)" }}>
                    r={c.pearson_r > 0 ? "+" : ""}{c.pearson_r.toFixed(2)}
                  </span>
                </div>
              ))}
            </>
          )}

          {allList.length > 6 && (
            <button
              onClick={() => setShowAll(v => !v)}
              className="text-[11px] mt-1 hover:underline"
              style={{ color: "var(--accent)" }}
            >
              {showAll ? "Show top only" : `Browse all ${allList.length} correlations →`}
            </button>
          )}
          {showAll && (
            <div className="text-[10px] mt-1 leading-relaxed" style={{ color: "var(--text-faint)" }}>
              Dimmed rows aren&apos;t yet statistically significant (p ≥ 0.05). Next-day effects only; rare factors (nap, travel) and reverse-causal same-day pairings excluded.
            </div>
          )}
        </div>
      )}
    </div>
  );
}
