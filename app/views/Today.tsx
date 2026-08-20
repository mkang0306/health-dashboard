"use client";
import { useEffect, useState } from "react";
import RecoveryGauge from "../components/RecoveryGauge";
import MorningCheckIn from "../components/MorningCheckIn";
import ScreenTimeCard from "../components/ScreenTimeCard";
import CorrelationsCard from "../components/CorrelationsCard";

interface TodayData {
  recovery: {
    score: number | null; hrv_ms: number | null; rhr_bpm: number | null;
    spo2_pct: number | null; skin_temp_c: number | null; date: string;
  } | null;
  sleep: {
    total_ms: number | null; rem_ms: number | null; sws_ms: number | null;
    light_ms: number | null; awake_ms: number | null; sleep_efficiency: number | null;
    sleep_debt_ms: number | null; respiratory_rate: number | null; date: string;
    start_time: string | null; end_time: string | null;
  } | null;
  strain: { score: number | null; avg_hr: number | null; max_hr: number | null; kilojoules: number | null; date: string } | null;
  briefing: { date: string; content: string } | null;
  averages: { hrv_7d: number | null; rhr_7d: number | null; spo2_7d: number | null; skin_temp_7d: number | null; resp_rate_7d: number | null };
  screenTime: { total_hours: number | null; mac_hours: number | null; iphone_hours: number | null; date: string } | null;
  screenDays: { date: string; mac: number; iphone: number }[];
}

function recoveryColor(score: number): string {
  if (score >= 67) return "var(--good)";
  if (score >= 34) return "var(--warn)";
  return "var(--bad)";
}

function strainColor(): string {
  return "var(--strain-blue)";
}

function sleepColor(hours: number): string {
  if (hours >= 7) return "var(--good)";
  if (hours >= 5.5) return "var(--warn)";
  return "var(--bad)";
}

function cToF(c: number): number {
  return c * 9 / 5 + 32;
}

/** Format milliseconds: <1h -> "XXm", >=1h -> "h:mm" */
function fmtDuration(ms: number | null): string {
  if (ms == null) return "-";
  const totalMin = Math.round(ms / 60000);
  if (totalMin < 60) return `${totalMin}m`;
  const h = Math.floor(totalMin / 60);
  const m = totalMin % 60;
  return `${h}:${m.toString().padStart(2, "0")}`;
}

/** Format hours (decimal) in same style: <1h -> "XXm", >=1h -> "h:mm" */
function fmtHours(hours: number | null): string {
  if (hours == null) return "-";
  const totalMin = Math.round(hours * 60);
  if (totalMin < 60) return `${totalMin}m`;
  const h = Math.floor(totalMin / 60);
  const m = totalMin % 60;
  return `${h}:${m.toString().padStart(2, "0")}`;
}

/** Convert UTC ISO string to local time string like "11:48 PM" */
function utcToLocalTime(utcStr: string | null): string {
  if (!utcStr) return "-";
  try {
    const d = new Date(utcStr);
    return d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", hour12: true });
  } catch {
    return "-";
  }
}

/** Check if a secondary metric deviates significantly from average */
function isNotable(value: number | null, avg: number | null, thresholdPct: number = 3): boolean {
  if (value == null || avg == null || avg === 0) return false;
  return Math.abs((value - avg) / avg) * 100 > thresholdPct;
}

export default function Today() {
  const [data, setData] = useState<TodayData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const load = (retries = 2) => {
      fetch("/api/today")
        .then(r => {
          if (!r.ok) throw new Error(`API error: ${r.status}`);
          return r.json();
        })
        .then(d => {
          if (d.error) throw new Error(d.error);
          setData(d);
        })
        .catch(e => {
          if (retries > 0) setTimeout(() => load(retries - 1), 500);
          else setError(e.message);
        });
    };
    load();
  }, []);

  if (error) return <div className="p-6 text-sm" style={{ color: "var(--bad)" }}>Error: {error}</div>;
  if (!data) {
    return (
      <div className="flex items-center justify-center py-20">
        <div className="w-5 h-5 border-2 border-[var(--text-faint)] border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  const { recovery, sleep, strain, averages = {} as TodayData["averages"], screenTime } = data;

  const sleepHours = sleep?.total_ms ? ((sleep.total_ms - (sleep.awake_ms || 0)) / 3600000) : null;

  // Notable secondary metrics
  const notableSpo2 = isNotable(recovery?.spo2_pct ?? null, averages?.spo2_7d ?? null, 2);
  const notableSkinTemp = isNotable(recovery?.skin_temp_c ?? null, averages?.skin_temp_7d ?? null, 2);
  const notableRespRate = isNotable(sleep?.respiratory_rate ?? null, averages?.resp_rate_7d ?? null, 5);
  const hasNotableSecondary = notableSpo2 || notableSkinTemp || notableRespRate;

  return (
    <div className="space-y-4">
      {/* === Three large gauges row === */}
      <div className="card p-6">
        <div className="flex items-center justify-between mb-2">
          <span className="text-[11px] font-medium uppercase tracking-widest" style={{ color: "var(--text-faint)" }}>
            {recovery?.date || sleep?.date || new Date().toISOString().slice(0, 10)}
          </span>
        </div>

        <div className="grid grid-cols-3 gap-4">
          {/* Recovery */}
          <div className="flex flex-col items-center">
            <RecoveryGauge score={recovery?.score ?? null} label="Recovery" colorFn={recoveryColor} size={170} />
            <div className="flex gap-6 mt-3">
              <div className="text-center">
                <div className="text-[10px] uppercase tracking-wider" style={{ color: "var(--text-faint)" }}>HRV</div>
                <div className="text-base font-bold num">{recovery?.hrv_ms != null ? Math.round(recovery.hrv_ms) : "-"}
                  <span className="text-[10px] font-normal ml-0.5" style={{ color: "var(--text-faint)" }}>ms</span>
                </div>
              </div>
              <div className="text-center">
                <div className="text-[10px] uppercase tracking-wider" style={{ color: "var(--text-faint)" }}>RHR</div>
                <div className="text-base font-bold num">{recovery?.rhr_bpm != null ? Math.round(recovery.rhr_bpm) : "-"}
                  <span className="text-[10px] font-normal ml-0.5" style={{ color: "var(--text-faint)" }}>bpm</span>
                </div>
              </div>
            </div>
          </div>

          {/* Sleep */}
          <div className="flex flex-col items-center">
              <RecoveryGauge
                score={sleepHours != null ? Math.round(sleepHours * 10) / 10 : null}
                label="Sleep" maxScore={10}
                colorFn={(s) => sleepColor(s)} size={170}
                midText={sleep?.start_time ? `${utcToLocalTime(sleep.start_time)} - ${utcToLocalTime(sleep.end_time ?? null)}` : undefined}
              />
            <div className="flex gap-6 mt-3">
              <div className="text-center">
                <div className="text-[10px] uppercase tracking-wider" style={{ color: "var(--text-faint)" }}>Efficiency</div>
                <div className="text-sm font-bold num">{sleep?.sleep_efficiency != null ? `${sleep.sleep_efficiency.toFixed(0)}%` : "-"}</div>
              </div>
              <div className="text-center">
                <div className="text-[10px] uppercase tracking-wider" style={{ color: "var(--text-faint)" }}>Debt</div>
                <div className="text-sm font-bold num">{fmtDuration(sleep?.sleep_debt_ms ?? null)}</div>
              </div>
            </div>
          </div>

          {/* Strain */}
          <div className="flex flex-col items-center">
            <RecoveryGauge
              score={strain?.score != null ? +strain.score.toFixed(1) : null}
              label="Strain" maxScore={21}
              colorFn={strainColor} size={170}
            />
            <div className="flex gap-6 mt-3">
              <div className="text-center">
                <div className="text-[10px] uppercase tracking-wider" style={{ color: "var(--text-faint)" }}>Calories</div>
                <div className="text-base font-bold num">{strain?.kilojoules != null ? Math.round(strain.kilojoules * 0.239) : "-"}
                  <span className="text-[10px] font-normal ml-0.5" style={{ color: "var(--text-faint)" }}>kcal</span>
                </div>
              </div>
              <div className="text-center">
                <div className="text-[10px] uppercase tracking-wider" style={{ color: "var(--text-faint)" }}>Max HR</div>
                <div className="text-base font-bold num">{strain?.max_hr != null ? Math.round(strain.max_hr) : "-"}
                  <span className="text-[10px] font-normal ml-0.5" style={{ color: "var(--text-faint)" }}>bpm</span>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Notable secondary metrics */}
        {hasNotableSecondary && (
          <div className="mt-5 pt-3 flex gap-6 justify-center" style={{ borderTop: "1px solid var(--border)" }}>
            {notableSpo2 && recovery?.spo2_pct != null && (
              <div className="flex items-center gap-2">
                <span className="text-[10px] uppercase tracking-wider" style={{ color: "var(--warn)" }}>SpO2</span>
                <span className="text-sm font-bold num" style={{ color: "var(--warn)" }}>
                  {recovery.spo2_pct.toFixed(1)}%
                </span>
                <span className="text-[10px]" style={{ color: "var(--text-faint)" }}>
                  (avg {averages.spo2_7d?.toFixed(1)}%)
                </span>
              </div>
            )}
            {notableSkinTemp && recovery?.skin_temp_c != null && (
              <div className="flex items-center gap-2">
                <span className="text-[10px] uppercase tracking-wider" style={{ color: "var(--warn)" }}>Skin Temp</span>
                <span className="text-sm font-bold num" style={{ color: "var(--warn)" }}>
                  {cToF(recovery.skin_temp_c).toFixed(1)}°F
                </span>
                <span className="text-[10px]" style={{ color: "var(--text-faint)" }}>
                  (avg {averages.skin_temp_7d != null ? cToF(averages.skin_temp_7d).toFixed(1) : "-"}°F)
                </span>
              </div>
            )}
            {notableRespRate && sleep?.respiratory_rate != null && (
              <div className="flex items-center gap-2">
                <span className="text-[10px] uppercase tracking-wider" style={{ color: "var(--warn)" }}>Resp Rate</span>
                <span className="text-sm font-bold num" style={{ color: "var(--warn)" }}>
                  {sleep.respiratory_rate.toFixed(1)} rpm
                </span>
                <span className="text-[10px]" style={{ color: "var(--text-faint)" }}>
                  (avg {averages.resp_rate_7d?.toFixed(1)})
                </span>
              </div>
            )}
          </div>
        )}
      </div>

      {/* === Nightly Check-in + Screen Time row === */}
      <div className="grid grid-cols-3 gap-4">
        <div className="col-span-2">
          <MorningCheckIn date={(() => { const d = new Date(); if (d.getHours() < 6) d.setDate(d.getDate() - 1); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; })()} />
        </div>
        <ScreenTimeCard
          days={data?.screenDays ?? []}
          todayTotal={data?.screenTime?.total_hours ?? null}
          todayMac={data?.screenTime?.mac_hours ?? null}
          todayIphone={data?.screenTime?.iphone_hours ?? null}
        />
      </div>

      {/* === Correlations === */}
      <CorrelationsCard />
    </div>
  );
}
