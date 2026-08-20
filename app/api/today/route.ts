import { NextResponse } from "next/server";
import {
  getLatestRecovery,
  getLatestSleep,
  getLatestStrain,
  getRecoveryRange,
  getSleepRange,
  getWorkoutsRange,
  getLatestBriefing,
  getLifestyleRange,
} from "@/lib/db";

export const dynamic = "force-dynamic";

function daysAgo(n: number): string {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return d.toISOString().slice(0, 10);
}

function avg(vals: (number | null | undefined)[]): number | null {
  const clean = vals.filter((v): v is number => v != null);
  return clean.length ? clean.reduce((a, b) => a + b, 0) / clean.length : null;
}

export async function GET() {
  try {
    const recovery = getLatestRecovery();
    const sleep = getLatestSleep();
    const strain = getLatestStrain();
    const briefing = getLatestBriefing();

    const weekStart = daysAgo(7);
    const today = new Date().toISOString().slice(0, 10);
    const recentRecovery = getRecoveryRange(weekStart, today);
    const recentSleep = getSleepRange(weekStart, today);
    // Screen time: latest + 7-day history
    const recentLifestyle = getLifestyleRange(daysAgo(3), today);
    const findLatest = (factor: string) =>
      recentLifestyle.filter(l => l.factor === factor).sort((a, b) => b.date.localeCompare(a.date))[0];

    const screenTimeMac = findLatest("screen_time_mac");
    // Prefer manual check-in value (non-zero) over auto-pull for iPhone
    const iphoneEntries = recentLifestyle.filter(l => l.factor === "screen_time_iphone").sort((a, b) => b.date.localeCompare(a.date));
    const screenTimeIphone = iphoneEntries.find(e => e.numeric_value && e.numeric_value > 0) || iphoneEntries[0];

    // Weekly screen time for bar chart
    const weekLifestyle = getLifestyleRange(daysAgo(7), today);
    // Helper: find best value for a factor on a date (prefer non-zero when duplicates exist)
    const bestVal = (date: string, factor: string): number => {
      const matches = weekLifestyle.filter(l => l.date === date && l.factor === factor);
      if (!matches.length) return 0;
      const nonZero = matches.find(m => m.numeric_value && m.numeric_value > 0);
      return nonZero?.numeric_value ?? matches[0]?.numeric_value ?? 0;
    };
    const screenDays: { date: string; mac: number; iphone: number }[] = [];
    for (let i = 6; i >= 0; i--) {
      const d = daysAgo(i);
      screenDays.push({
        date: d,
        mac: bestVal(d, "screen_time_mac"),
        iphone: bestVal(d, "screen_time_iphone"),
      });
    }

    return NextResponse.json({
      recovery,
      sleep,
      strain,
      briefing,
      averages: {
        hrv_7d: avg(recentRecovery.map(r => r.hrv_ms)),
        rhr_7d: avg(recentRecovery.map(r => r.rhr_bpm)),
        spo2_7d: avg(recentRecovery.map(r => r.spo2_pct)),
        skin_temp_7d: avg(recentRecovery.map(r => r.skin_temp_c)),
        resp_rate_7d: avg(recentSleep.map(s => s.respiratory_rate)),
      },
      screenTime: (() => {
        const macH = screenTimeMac?.numeric_value ?? null;
        const iphoneH = screenTimeIphone?.numeric_value ?? null;
        const hasBreakdown = macH != null || iphoneH != null;
        if (hasBreakdown) {
          return {
            total_hours: (macH ?? 0) + (iphoneH ?? 0),
            mac_hours: macH,
            iphone_hours: iphoneH,
            date: screenTimeMac?.date ?? screenTimeIphone?.date ?? today,
          };
        }
        return null;
      })(),
      screenDays,
    });
  } catch (e) {
    const message = e instanceof Error ? e.message : "Unknown error";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
