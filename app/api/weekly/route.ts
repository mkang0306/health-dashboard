import { NextResponse } from "next/server";
import { getWeeklyReviews } from "@/lib/db";

export const dynamic = "force-dynamic";

export async function GET() {
  try {
    const rows = getWeeklyReviews(12);
    const reviews = rows.map(r => ({
      week_start: r.week_start,
      week_end: r.week_end,
      content: r.content,
      next_week_focus: r.next_week_focus,
      metrics: r.metrics_json ? JSON.parse(r.metrics_json) : null,
    }));
    return NextResponse.json({ reviews });
  } catch (e) {
    const message = e instanceof Error ? e.message : "Unknown error";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
