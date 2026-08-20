import { NextResponse } from "next/server";
import Database from "better-sqlite3";
import path from "node:path";

export const dynamic = "force-dynamic";

const DB_PATH = path.join(process.cwd(), "data", "health.db");

interface CorrelationRow {
  factor_a: string;
  factor_b: string;
  pearson_r: number;
  p_value: number;
  n_observations: number;
  computed_at: string;
}

// Rare / low-signal factors excluded from the correlations view — they happen too
// infrequently to be reliable or actionable (napping and travel are both rare for Minho).
const EXCLUDED_FACTORS = new Set(["nap", "travel"]);

export async function GET() {
  try {
    const conn = new Database(DB_PATH, { readonly: true, fileMustExist: true });

    const rowsRaw = conn.prepare(
      `SELECT factor_a, factor_b, pearson_r, p_value, n_observations, computed_at
       FROM correlations
       WHERE pearson_r IS NOT NULL
       ORDER BY ABS(pearson_r) DESC`
    ).all() as CorrelationRow[];

    // Filter out (a) rare factors and (b) SAME-DAY correlations. Same-day pairs a
    // morning-measured metric (recovery/HRV/RHR) with a behavior that happens LATER
    // that day, so they are reverse-causal (e.g. "gym on days you already woke recovered")
    // rather than a real effect. Only next-day correlations are causally meaningful.
    const rows = rowsRaw.filter(
      r => !EXCLUDED_FACTORS.has(r.factor_a) && !r.factor_b.startsWith("same_day_")
    );

    const significant = rows.filter(r => r.p_value < 0.05 && r.n_observations >= 7);
    const notable = rows.filter(r => r.p_value >= 0.05 && r.p_value < 0.10 && r.n_observations >= 7);
    // Full browsable list (any strength, but adequately powered) sorted by |r|.
    const all = rows.filter(r => r.n_observations >= 7);
    const underpowered = rows.filter(r => r.n_observations < 7);

    const coverage = conn.prepare(
      `SELECT COUNT(DISTINCT date) as days, MIN(date) as earliest, MAX(date) as latest
       FROM lifestyle_log WHERE date >= '2026-05-25'`
    ).get() as { days: number; earliest: string; latest: string } | undefined;

    conn.close();

    return NextResponse.json({
      significant,
      notable,
      all,
      underpowered_count: underpowered.length,
      total_pairs: rows.length,
      coverage: coverage || { days: 0, earliest: null, latest: null },
      last_computed: rows[0]?.computed_at || null,
    });
  } catch (e) {
    const message = e instanceof Error ? e.message : "Unknown error";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
