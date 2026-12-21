import { NextRequest, NextResponse } from "next/server";
import { getBriefing, getLatestBriefing } from "@/lib/db";

export const dynamic = "force-dynamic";

// Read-only archive endpoint. The POST generation handler was removed when daily
// briefs were retired (2026-08-06, weekly-only cadence). One-off briefs are run
// manually: scripts/daily_briefing.py && scripts/send_email.py --force

export async function GET(req: NextRequest) {
  try {
    const date = req.nextUrl.searchParams.get("date");
    const briefing = date ? getBriefing(date) : getLatestBriefing();

    if (!briefing) {
      return NextResponse.json({ content: null, date: null });
    }

    return NextResponse.json(briefing);
  } catch (e) {
    const message = e instanceof Error ? e.message : "Unknown error";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
