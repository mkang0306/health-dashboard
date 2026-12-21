import { NextRequest, NextResponse } from "next/server";
import { getRecoveryRange, getSleepRange, getStrainRange, getLifestyleRange, getWorkoutsRange, getStravaActivities } from "@/lib/db";

export const dynamic = "force-dynamic";

const PERIOD_DAYS: Record<string, number> = {
  "1w": 7,
  "1m": 30,
  "3m": 90,
  "6m": 180,
  "1y": 365,
};

const M_PER_MILE = 1609.34;
const RUN_TYPES = new Set(["Run", "VirtualRun"]);

function rollingAvg(arr: (number | null)[], window: number): (number | null)[] {
  return arr.map((_, i) => {
    const vals: number[] = [];
    for (let j = Math.max(0, i - window + 1); j <= i; j++) {
      if (arr[j] != null) vals.push(arr[j]!);
    }
    return vals.length >= Math.min(window / 2, 3) ? +(vals.reduce((a, b) => a + b, 0) / vals.length).toFixed(1) : null;
  });
}

export async function GET(req: NextRequest) {
  try {
    const period = req.nextUrl.searchParams.get("period") || "1m";
    const days = PERIOD_DAYS[period] || 30;

    const end = new Date().toISOString().slice(0, 10);
    const start = new Date(Date.now() - days * 86400000).toISOString().slice(0, 10);

    const recovery = getRecoveryRange(start, end);
    const sleep = getSleepRange(start, end);
    const strain = getStrainRange(start, end);
    const lifestyle = getLifestyleRange(start, end);
    const workouts = getWorkoutsRange(start, end);
    const strava = getStravaActivities(start, end); // history only, nothing written since 2026-06-28

    const sleepMap = new Map(sleep.map(s => [s.date, s]));
    const strainMap = new Map(strain.map(s => [s.date, s]));

    // Lifestyle events by date
    const eventMap = new Map<string, string[]>();
    lifestyle.forEach(l => {
      if (!eventMap.has(l.date)) eventMap.set(l.date, []);
      const events = eventMap.get(l.date)!;
      if (l.factor === "travel" && l.value?.toLowerCase() === "yes") events.push("travel");
      if (l.factor === "gym_type" && l.value && !["rest", "none", ""].includes(l.value.toLowerCase())) events.push("gym");
      if (l.factor === "meditation" && l.value?.toLowerCase() === "yes") events.push("meditation");
    });

    // Running mileage by date. Whoop running workouts are the live source (Strava sunset
    // 2026-09-05); the Strava table only fills dates before Whoop GPS distance existed.
    const runMap = new Map<string, number>();
    workouts.filter(w => w.sport_name === "running" && (w.distance_m || 0) > 0).forEach(w => {
      const mi = (w.distance_m || 0) / M_PER_MILE;
      runMap.set(w.date, (runMap.get(w.date) || 0) + mi);
    });
    const stravaMap = new Map<string, number>();
    strava.filter(a => RUN_TYPES.has(a.type)).forEach(a => {
      const mi = (a.distance_m || 0) / M_PER_MILE;
      stravaMap.set(a.date, (stravaMap.get(a.date) || 0) + mi);
    });
    stravaMap.forEach((mi, date) => { if (!runMap.has(date)) runMap.set(date, mi); });

    const series = recovery.map(r => {
      const s = sleepMap.get(r.date);
      const st = strainMap.get(r.date);
      return {
        date: r.date,
        recovery: r.score,
        hrv: r.hrv_ms ? +r.hrv_ms.toFixed(1) : null,
        rhr: r.rhr_bpm ? +r.rhr_bpm.toFixed(1) : null,
        spo2: r.spo2_pct ? +r.spo2_pct.toFixed(1) : null,
        skin_temp: r.skin_temp_c ? +r.skin_temp_c.toFixed(1) : null,
        sleep_hours: s?.total_ms ? +((s.total_ms - (s.awake_ms || 0)) / 3600000).toFixed(1) : null,
        sleep_efficiency: s?.sleep_efficiency ? +s.sleep_efficiency.toFixed(1) : null,
        rem_pct: s?.total_ms && s?.rem_ms ? +((s.rem_ms / s.total_ms) * 100).toFixed(1) : null,
        deep_pct: s?.total_ms && s?.sws_ms ? +((s.sws_ms / s.total_ms) * 100).toFixed(1) : null,
        respiratory_rate: s?.respiratory_rate ? +s.respiratory_rate.toFixed(2) : null,
        strain: st?.score ? +st.score.toFixed(1) : null,
        // Sleep architecture (ms for stacked chart)
        rem_ms: s?.rem_ms ?? null,
        deep_ms: s?.sws_ms ?? null,
        light_ms: s?.light_ms ?? null,
        awake_ms: s?.awake_ms ?? null,
        // Running
        run_miles: runMap.get(r.date) ? +runMap.get(r.date)!.toFixed(1) : null,
        // Events
        events: eventMap.get(r.date) || [],
      };
    });

    // Compute 7-day rolling averages for key metrics
    const hrvArr = series.map(s => s.hrv);
    const rhrArr = series.map(s => s.rhr);
    const recArr = series.map(s => s.recovery);
    const sleepArr = series.map(s => s.sleep_hours);
    const hrvRoll = rollingAvg(hrvArr, 7);
    const rhrRoll = rollingAvg(rhrArr, 7);
    const recRoll = rollingAvg(recArr, 7);
    const sleepRoll = rollingAvg(sleepArr, 7);

    series.forEach((s, i) => {
      (s as any).hrv_7d = hrvRoll[i];
      (s as any).rhr_7d = rhrRoll[i];
      (s as any).recovery_7d = recRoll[i];
      (s as any).sleep_hours_7d = sleepRoll[i];
    });

    return NextResponse.json({ series, period });
  } catch (e) {
    const message = e instanceof Error ? e.message : "Unknown error";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
