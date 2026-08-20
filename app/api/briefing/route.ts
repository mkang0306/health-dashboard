import { NextRequest, NextResponse } from "next/server";
import { getBriefing, getLatestBriefing } from "@/lib/db";
import { spawn } from "node:child_process";
import path from "node:path";

export const dynamic = "force-dynamic";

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

export async function POST(req: NextRequest) {
  try {
    const body = await req.json().catch(() => ({}));
    // briefingDate = the morning you read it (today). Script analyzes the day before.
    const briefingDate = body.briefingDate;
    if (!briefingDate) {
      return NextResponse.json({ error: "briefingDate is required" }, { status: 400 });
    }

    const rootDir = process.cwd();
    const venvPython = path.join(rootDir, ".venv", "bin", "python");

    const runScript = (args: string[]) =>
      new Promise<{ stdout: string; stderr: string; code: number }>((resolve) => {
        const proc = spawn(venvPython, args, { cwd: rootDir, env: { ...process.env } });
        let stdout = "";
        let stderr = "";
        proc.stdout.on("data", (d) => (stdout += d.toString()));
        proc.stderr.on("data", (d) => (stderr += d.toString()));
        proc.on("close", (code) => resolve({ stdout, stderr, code: code ?? 1 }));
      });

    // Re-sync Whoop FIRST so a manually regenerated brief always reflects the latest
    // sleep/recovery. The morning auto-run can fire before a final wake (Minho wakes,
    // then sleeps more); regenerating from the dashboard must pick up that extra sleep.
    // Non-blocking: if the sync fails, still generate from whatever data exists.
    await runScript([path.join(rootDir, "scripts", "whoop_sync.py"), "--days", "2"]).catch(() => null);

    // --date = briefing date (the morning), script derives analysis date internally
    const result = await runScript([path.join(rootDir, "scripts", "daily_briefing.py"), "--date", briefingDate, "--force"]);

    if (result.code !== 0) {
      return NextResponse.json({ error: result.stderr || "Briefing generation failed" }, { status: 500 });
    }

    // Fetch the generated briefing — stored under briefingDate
    const briefing = getBriefing(briefingDate);
    return NextResponse.json({ success: true, briefing });
  } catch (e) {
    const message = e instanceof Error ? e.message : "Unknown error";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
