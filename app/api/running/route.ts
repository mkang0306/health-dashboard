import { NextResponse } from "next/server";
import { getStravaActivities } from "@/lib/db";

export const dynamic = "force-dynamic";

const RUN_TYPES = new Set(["Run", "VirtualRun"]);

function periodToDays(period: string): number {
  switch (period) {
    case "1w": return 7;
    case "1m": return 30;
    case "3m": return 90;
    case "6m": return 180;
    case "1y": return 365;
    case "all": return 3650;
    default: return 30;
  }
}

function daysAgo(n: number): string {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return d.toISOString().slice(0, 10);
}

// Group runs into ISO weeks (Mon-Sun) for weekly mileage
function weekKey(dateStr: string): string {
  const d = new Date(dateStr + "T12:00:00");
  const day = (d.getDay() + 6) % 7; // Mon=0
  d.setDate(d.getDate() - day);
  return d.toISOString().slice(0, 10);
}

export async function GET(req: Request) {
  try {
    const { searchParams } = new URL(req.url);
    const period = searchParams.get("period") || "3m";
    const days = periodToDays(period);
    const today = new Date().toISOString().slice(0, 10);

    const all = getStravaActivities(daysAgo(days), today);
    const runs = all.filter(a => RUN_TYPES.has(a.type));

    const M_PER_MILE = 1609.34;

    // Recent runs list (most recent 20)
    const recentRuns = runs.slice(0, 20).map(r => ({
      id: r.id,
      date: r.date,
      name: r.name,
      type: r.type,
      distance_mi: r.distance_m ? +(r.distance_m / M_PER_MILE).toFixed(2) : 0,
      moving_min: r.moving_time_s ? Math.round(r.moving_time_s / 60) : 0,
      pace_per_mi_s: r.avg_pace_per_km_s ? r.avg_pace_per_km_s * 1.60934 : null,
      avg_hr: r.avg_hr ? Math.round(r.avg_hr) : null,
      max_hr: r.max_hr ? Math.round(r.max_hr) : null,
      elevation_ft: r.elevation_gain_m ? Math.round(r.elevation_gain_m * 3.281) : 0,
      cadence: r.avg_cadence ? Math.round(r.avg_cadence) : null,
    }));

    // Weekly mileage buckets
    const weekMap = new Map<string, { miles: number; runs: number }>();
    runs.forEach(r => {
      const k = weekKey(r.date);
      const cur = weekMap.get(k) || { miles: 0, runs: 0 };
      cur.miles += (r.distance_m || 0) / M_PER_MILE;
      cur.runs += 1;
      weekMap.set(k, cur);
    });
    const weeklyMileage = Array.from(weekMap.entries())
      .map(([week, v]) => ({ week, miles: +v.miles.toFixed(1), runs: v.runs }))
      .sort((a, b) => a.week.localeCompare(b.week));

    // Summary stats
    const totalMiles = runs.reduce((s, r) => s + (r.distance_m || 0) / M_PER_MILE, 0);
    const totalRuns = runs.length;
    const hrRuns = runs.filter(r => r.avg_hr);
    const avgHr = hrRuns.length ? hrRuns.reduce((s, r) => s + (r.avg_hr || 0), 0) / hrRuns.length : null;
    const paceRuns = runs.filter(r => r.avg_pace_per_km_s);
    const avgPaceMi = paceRuns.length
      ? (paceRuns.reduce((s, r) => s + (r.avg_pace_per_km_s || 0), 0) / paceRuns.length) * 1.60934
      : null;

    // HR zone distribution (use avg_hr per run as proxy).
    // Only runs with HR data count — HR was only connected recently, so this is sparse.
    // Zone bands tuned for Minho's likely-underestimated Whoop max (~190). Display only.
    const zoneSeconds = [0, 0, 0, 0, 0]; // Z1-Z5
    let zoneRunCount = 0;
    runs.forEach(r => {
      if (!r.avg_hr || !r.moving_time_s) return;
      zoneRunCount += 1;
      const hr = r.avg_hr;
      let z = 0;
      if (hr < 120) z = 0;
      else if (hr < 140) z = 1;
      else if (hr < 160) z = 2;
      else if (hr < 175) z = 3;
      else z = 4;
      zoneSeconds[z] += r.moving_time_s;
    });

    return NextResponse.json({
      summary: {
        total_miles: +totalMiles.toFixed(1),
        total_runs: totalRuns,
        avg_per_week: weeklyMileage.length ? +(totalMiles / weeklyMileage.length).toFixed(1) : 0,
        avg_hr: avgHr ? Math.round(avgHr) : null,
        avg_pace_per_mi_s: avgPaceMi,
      },
      recentRuns,
      weeklyMileage,
      zoneSeconds,
      zoneRunCount,
    });
  } catch (e) {
    const message = e instanceof Error ? e.message : "Unknown error";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
