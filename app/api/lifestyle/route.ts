import { NextRequest, NextResponse } from "next/server";
import Database from "better-sqlite3";
import path from "node:path";
import { getLifestyleRange } from "@/lib/db";

export const dynamic = "force-dynamic";

const DB_PATH = path.join(process.cwd(), "data", "health.db");

export async function GET(req: NextRequest) {
  try {
    const days = parseInt(req.nextUrl.searchParams.get("days") || "7");
    const end = new Date().toISOString().slice(0, 10);
    const start = new Date(Date.now() - days * 86400000).toISOString().slice(0, 10);
    const entries = getLifestyleRange(start, end);
    return NextResponse.json({ entries });
  } catch (e) {
    const message = e instanceof Error ? e.message : "Unknown error";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}

export async function POST(req: NextRequest) {
  try {
    const body = await req.json();
    const { date, factor, value, numeric_value, notes } = body;

    if (!date || !factor || value === undefined) {
      return NextResponse.json({ error: "date, factor, and value are required" }, { status: 400 });
    }

    const writeDb = new Database(DB_PATH);
    writeDb.prepare("DELETE FROM lifestyle_log WHERE date = ? AND factor = ?").run(date, factor);
    writeDb.prepare(`
      INSERT INTO lifestyle_log (date, factor, value, numeric_value, notes, logged_at)
      VALUES (?, ?, ?, ?, ?, ?)
    `).run(date, factor, String(value), numeric_value ?? null, notes ?? null, new Date().toISOString());
    writeDb.close();

    return NextResponse.json({ ok: true });
  } catch (e) {
    const message = e instanceof Error ? e.message : "Unknown error";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
