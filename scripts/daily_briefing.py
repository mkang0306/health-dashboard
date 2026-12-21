#!/usr/bin/env python3
"""Generate AI-powered daily health briefing.

The briefing date = the MORNING you read it (today), not the day analyzed.
Analyzes yesterday's recovery, strain, workouts, lifestyle check-in,
plus the sleep from yesterday night into this morning.

Example: The 5/26 briefing (generated 7 AM on 5/26) analyzes 5/25's data
+ overnight sleep from 5/25 night into 5/26 morning, and gives
recommendations for 5/26.

Usage:
  python scripts/daily_briefing.py                    # briefing for today, analyzing yesterday
  python scripts/daily_briefing.py --date 2026-05-26  # briefing for 5/26, analyzing 5/25
"""
from __future__ import annotations
import argparse
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from anthropic import Anthropic

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hr_zones

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "health.db"
BRIEFINGS_DIR = ROOT / "briefings"
STANDING_QUESTIONS = Path(__file__).resolve().parent / "standing_questions.json"
HEALTH_PROTOCOL = Path.home() / "Documents" / "SecondBrain" / "wiki" / "self" / "health.md"
RUNNING_PROTOCOL = Path.home() / "Documents" / "SecondBrain" / "wiki" / "projects" / "running.md"
SECOND_BRAIN_HEALTH = HEALTH_PROTOCOL
SECOND_BRAIN_MEDITATION = Path.home() / "Documents" / "SecondBrain" / "wiki" / "projects" / "meditation.md"
MODEL = "claude-opus-5"

# Marathon block anchors (~December 2026 race; 16-week block from late August).
# Adjust MARATHON_BLOCK_START once the race date is locked in.
MARATHON_RACE = "December 2026"
MARATHON_BLOCK_START = "2026-08-24"  # Monday, late August
MARATHON_BLOCK_WEEKS = 16


def _fmt_pace(pace_per_km_s: float | None) -> str:
    """Convert seconds-per-km to min/mile pace string (e.g. '9:42/mi')."""
    if not pace_per_km_s:
        return "N/A"
    pace_per_mile_s = pace_per_km_s * 1.60934
    m = int(pace_per_mile_s // 60)
    s = int(pace_per_mile_s % 60)
    return f"{m}:{s:02d}/mi"


def _miles_from_run_details(text: str | None) -> float | None:
    """Extract run distance in miles from a pasted Run Details string (ignores pace)."""
    if not text:
        return None
    cleaned = re.sub(r"\d+:\d+\s*/?\s*mi\w*", "", text, flags=re.IGNORECASE)  # drop pace (…/mi)
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:mi|mile)s?\b", cleaned, re.IGNORECASE)
    return round(float(m.group(1)), 1) if m else None


def _run_days(conn: sqlite3.Connection, start: str, end: str) -> dict[str, float | None]:
    """Distinct calendar dates with a run in [start, end], DEDUPED across all sources.

    A run counts if it appears in ANY of: Whoop workouts (sport_name 'running'),
    the pasted Run Details factor, or Strava. Multiple sources on the same day = ONE
    run (a Strava run and its Whoop twin are the same run). Value = miles if known.
    """
    days: dict[str, float | None] = {}
    for (dt,) in conn.execute(
        "SELECT DISTINCT date FROM workouts WHERE sport_name='running' AND date>=? AND date<=?",
        (start, end),
    ):
        days.setdefault(dt, None)
    for dt, val in conn.execute(
        "SELECT date, value FROM lifestyle_log WHERE factor='run_details' AND COALESCE(value,'')!='' AND date>=? AND date<=?",
        (start, end),
    ):
        mi = _miles_from_run_details(val)
        days[dt] = mi if mi is not None else days.get(dt)
    for dt, dm in conn.execute(
        "SELECT date, SUM(distance_m) FROM strava_activities WHERE type IN ('Run','VirtualRun') AND date>=? AND date<=? GROUP BY date",
        (start, end),
    ):
        if days.get(dt) is None and dm:
            days[dt] = round(dm / 1609.34, 1)
        else:
            days.setdefault(dt, None)
    return days


def format_80_20_scorecard(conn: sqlite3.Connection, briefing_date: str, weeks: int = 4) -> str:
    """Rolling 80/20 polarization scorecard for RUNNING, by time-in-zone.

    Sums Whoop's minute-in-zone data across runs in the trailing window and buckets it
    green (easy, Zone 0-2) / shallow gray (Zone 3 at 149-154, near-Zone-2, half credit) /
    deep gray (Zone 3 at 155-163, the real drift zone) / red (hard, Zone 4-5). Time-based,
    so an interval session counts its easy warmup/recovery/cooldown as green and only the
    hard reps as red. The shallow/deep split is estimated per run from max HR (see
    hr_zones.bucket_minutes). Only counts runs that already have data (a run Minho hasn't
    logged/synced yet is simply absent until it lands).
    """
    start = (datetime.strptime(briefing_date, "%Y-%m-%d") - timedelta(days=weeks * 7)).strftime("%Y-%m-%d")
    runs = conn.execute(
        "SELECT date, max_hr, zone_0_ms, zone_1_ms, zone_2_ms, zone_3_ms, zone_4_ms, zone_5_ms "
        "FROM workouts WHERE sport_name='running' AND date>=? AND date<=? ORDER BY date",
        (start, briefing_date),
    ).fetchall()
    tot = {"green": 0.0, "shallow": 0.0, "deep": 0.0, "red": 0.0, "weighted_green": 0.0}
    n = 0
    for r in runs:
        z = [(r[f"zone_{i}_ms"] or 0) / 60000 for i in range(6)]
        if sum(z) <= 0:
            continue
        b = hr_zones.bucket_minutes(z, r["max_hr"])
        for k in tot:
            tot[k] += b[k]
        n += 1
    total = tot["green"] + tot["shallow"] + tot["deep"] + tot["red"]
    if total <= 0:
        return ""
    gp, sp, dp, rp, wg = (hr_zones.pct(tot[k], total) for k in ("green", "shallow", "deep", "red", "weighted_green"))
    lines = [f"=== 80/20 SCORECARD (running, last {weeks} weeks, time-in-zone via Whoop) ==="]
    lines.append(
        f"  Green (easy, Zone 0-2): {gp}%  |  Shallow gray (Z3 at 149-154, near-Zone-2): {sp}%  |  "
        f"Deep gray (Z3 at 155-163, real drift): {dp}%  |  Red (hard, Zone 4-5): {rp}%"
        f"   [{n} runs, {round(total)} run-min]"
    )
    lines.append(
        f"  WEIGHTED GREEN (green + half of shallow gray): {wg}%   |   Old-style gray total (Z3): {sp + dp}%"
    )
    lines.append(
        f"  Target: ~80% WEIGHTED green, DEEP gray <= {hr_zones.DEEP_GRAY_TARGET_PCT}%, ~10-20% red. USE these "
        "numbers directly. Judge drift by DEEP gray, not the Z3 total: shallow gray is minutes just over the "
        "Karvonen line and is near-Zone-2 physiologically (Minho's call, 9/7/26). Flag if weighted green < ~75% "
        "or deep gray > 15% (easy runs drifting hot), or if red is ~0 over multiple weeks (no real hard work)."
    )
    return "\n".join(lines)


def format_running_data(conn: sqlite3.Connection, analysis_date: str, briefing_date: str) -> str:
    """Weekly/28-day run COUNT, counted correctly: calendar week (Mon-Sun), all sources.

    The old counter used a rolling 7-day window off dead Strava data — it double-counted
    across week boundaries and missed runs entirely. This counts distinct run-DAYS in the
    current Monday-Sunday week (matching how Minho thinks about "this week").
    """
    bd = datetime.strptime(briefing_date, "%Y-%m-%d")
    monday = (bd - timedelta(days=bd.weekday())).strftime("%Y-%m-%d")   # Monday of this week
    month_start = (bd - timedelta(days=27)).strftime("%Y-%m-%d")

    week_days = _run_days(conn, monday, briefing_date)
    month_days = _run_days(conn, month_start, briefing_date)
    if not week_days and not month_days:
        return ""  # no running at all, skip

    def total_mi(days: dict) -> float:
        return round(sum(m for m in days.values() if m), 1)

    week_list = ", ".join(
        f"{d}{f' ({week_days[d]}mi)' if week_days[d] else ''}" for d in sorted(week_days)
    ) or "none yet"
    lines = ["\n=== RUNNING (run COUNT deduped across Whoop runs + pasted Run Details + Strava) ==="]
    lines.append(
        f"THIS WEEK so far (calendar week Mon {monday} through today): {len(week_days)} run(s) — {week_list}. "
        f"USE THIS NUMBER for the weekly count. The week is Monday-Sunday; do NOT use a rolling 7-day window and "
        f"do NOT recount from prose. Cadence target is 3 runs/week."
    )
    lines.append(f"Last 28 days: {len(month_days)} run(s), ~{total_mi(month_days)} mi where distance is known.")
    return "\n".join(lines)


def format_neck_data(conn: sqlite3.Connection, analysis_date: str) -> str:
    """Precomputed neck-experiment block (knowing-doing-gap prospective test, started 2026-07-06).

    Everything the brief needs is computed HERE so the model never counts days or
    correlates anything itself: streak, 7d/30d adherence vs the 5/7 target, 7d/30d
    waking-stiffness averages, and (once >=21 paired days exist) the routine-on-day-X
    vs stiffness-on-morning-X+1 Pearson r. Stiffness logged on day X's check-in refers
    to the morning of X, so the next-morning pair for routine(X) is stiffness(X+1).
    """
    rows = conn.execute(
        "SELECT date, factor, numeric_value FROM lifestyle_log "
        "WHERE factor IN ('neck_routine', 'neck_stiffness') AND date <= ? "
        "AND numeric_value IS NOT NULL ORDER BY date",
        (analysis_date,),
    ).fetchall()
    routine = {r["date"]: int(r["numeric_value"]) for r in rows if r["factor"] == "neck_routine"}
    # SQLite stores numeric_value as REAL; 0-10 scores read back as int so "6" never prints "6.0"
    stiff = {r["date"]: int(r["numeric_value"]) for r in rows if r["factor"] == "neck_stiffness"}
    if not routine and not stiff:
        return ""

    end = datetime.strptime(analysis_date, "%Y-%m-%d")
    first_logged = min(list(routine) + list(stiff))
    days_in = (end - datetime.strptime(first_logged, "%Y-%m-%d")).days + 1

    def day(offset: int) -> str:
        return (end - timedelta(days=offset)).strftime("%Y-%m-%d")

    # Current streak: consecutive days done, counting back from the analysis day.
    # An unlogged day breaks it (unlogged = not done; the check-in is the record).
    streak = 0
    while routine.get(day(streak)) == 1:
        streak += 1

    def adherence(window: int) -> tuple[int, int]:
        span = min(window, days_in)
        done = sum(1 for i in range(span) if routine.get(day(i)) == 1)
        return done, span

    done7, span7 = adherence(7)
    done30, span30 = adherence(30)

    def stiff_avg(start_off: int, end_off: int) -> float | None:
        vals = [stiff[day(i)] for i in range(start_off, end_off) if day(i) in stiff]
        return round(sum(vals) / len(vals), 1) if vals else None

    avg7, prev7, avg30 = stiff_avg(0, 7), stiff_avg(7, 14), stiff_avg(0, 30)

    lines = ["=== NECK EXPERIMENT (precomputed — use these numbers verbatim, do NOT recount or recompute) ==="]
    lines.append(
        f"  Day {days_in} of the experiment (started {first_logged}). Target: routine done 5 of 7 days/week; cue = post-shower."
    )
    yn = {1: "yes", 0: "no"}.get(routine.get(analysis_date), "not logged")
    lines.append(f"  Yesterday ({analysis_date}): routine done = {yn}; waking stiffness = {stiff.get(analysis_date, 'not logged')}/10.")
    lines.append(
        f"  Current streak: {streak} consecutive day(s). Adherence: {done7}/{span7} last 7 days, "
        f"{done30}/{span30} last 30 days (target pace = 5/7). Adherence vs 5/7 is the real target; "
        f"up to 2 rest days/week are inside the protocol, so a broken raw streak with on-target adherence is NOT a lapse."
    )
    stiff_bits = [f"7-day avg {avg7 if avg7 is not None else 'N/A'}/10"]
    if prev7 is not None:
        stiff_bits.append(f"prior-7-day avg {prev7}/10")
    stiff_bits.append(f"30-day avg {avg30 if avg30 is not None else 'N/A'}/10")
    lines.append(f"  Waking stiffness: {', '.join(stiff_bits)}.")

    # Lagged correlation: routine(X) vs stiffness(X+1). Withheld until ~3 weeks of pairs.
    pairs = [
        (float(routine[d]), float(stiff[nd]))
        for d in routine
        if (nd := (datetime.strptime(d, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")) in stiff
    ]
    n = len(pairs)
    r_val = None
    if n >= 21:
        xs, ys = [p[0] for p in pairs], [p[1] for p in pairs]
        mx, my = sum(xs) / n, sum(ys) / n
        cov = sum((x - mx) * (y - my) for x, y in pairs)
        vx = sum((x - mx) ** 2 for x in xs) ** 0.5
        vy = sum((y - my) ** 2 for y in ys) ** 0.5
        if vx > 0 and vy > 0:
            r_val = round(cov / (vx * vy), 3)
    if r_val is not None:
        lines.append(
            f"  Routine-vs-next-morning-stiffness correlation: r={r_val:+.3f} (n={n} paired days). "
            f"Negative r = routine days precede less-stiff mornings. Report it with the n; do not oversell a weak r."
        )
    # No r yet: say nothing about it. The brief must never discuss data sufficiency;
    # the guardrail is simply that an absent r cannot be reported.
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# STANDING QUESTIONS REGISTRY (open N=1 experiments, checked against new data
# each run). All evidence is PRECOMPUTED here — the model narrates only.
# ---------------------------------------------------------------------------

def _run_day_zone_stats(conn: sqlite3.Connection, since: str, until: str) -> list[dict]:
    """Per-run-day zone splits from Whoop time-in-zone (deduped by date).

    Multiple running workouts on the same day are summed (zone time adds); avg HR
    is a plain average across them (almost always a single run per day).
    """
    rows = conn.execute(
        "SELECT date, "
        " SUM(COALESCE(zone_0_ms,0)+COALESCE(zone_1_ms,0)+COALESCE(zone_2_ms,0))/60000.0 AS green_min, "
        " SUM(COALESCE(zone_3_ms,0))/60000.0 AS gray_min, "
        " SUM(COALESCE(zone_4_ms,0)+COALESCE(zone_5_ms,0))/60000.0 AS red_min, "
        " AVG(avg_hr) AS avg_hr, MAX(max_hr) AS max_hr "
        "FROM workouts WHERE sport_name='running' AND date>=? AND date<=? "
        "GROUP BY date HAVING green_min+gray_min+red_min > 0 ORDER BY date",
        (since, until),
    ).fetchall()
    out = []
    for r in rows:
        total = r["green_min"] + r["gray_min"] + r["red_min"]
        share = hr_zones.shallow_share(r["max_hr"]) if r["gray_min"] > 0 else 0.0
        shallow = r["gray_min"] * share
        out.append({
            "date": r["date"], "total_min": round(total),
            "gp": round(r["green_min"] / total * 100),
            "yp": round(r["gray_min"] / total * 100),            # total Z3 (shallow + deep)
            "sp": round(shallow / total * 100),                   # shallow gray 149-154
            "dp": round((r["gray_min"] - shallow) / total * 100), # deep gray 155-163
            "wg": round((r["green_min"] + hr_zones.SHALLOW_CREDIT * shallow) / total * 100),
            "rp": round(r["red_min"] / total * 100),
            "avg_hr": round(r["avg_hr"]) if r["avg_hr"] else None,
        })
    return out


def _pace_for_date(conn: sqlite3.Connection, date: str) -> str | None:
    """Best-effort pace for a run day: pasted Run Details first (authoritative
    since Strava went subscriber-only), then Strava as a legacy fallback."""
    row = conn.execute(
        "SELECT value FROM lifestyle_log WHERE factor='run_details' AND date=? AND COALESCE(value,'')!='' LIMIT 1",
        (date,),
    ).fetchone()
    if row:
        m = re.search(r"(\d+):(\d{2})\s*/\s*mi", row["value"])
        if m:
            return f"{m.group(1)}:{m.group(2)}/mi"
    row = conn.execute(
        "SELECT avg_pace_per_km_s FROM strava_activities WHERE date=? AND type IN ('Run','VirtualRun') "
        "ORDER BY distance_m DESC LIMIT 1",
        (date,),
    ).fetchone()
    if row and row["avg_pace_per_km_s"]:
        return _fmt_pace(row["avg_pace_per_km_s"])
    return None


def _run_notes_snippet(conn: sqlite3.Connection, date: str, max_len: int = 160) -> str | None:
    row = conn.execute(
        "SELECT value FROM lifestyle_log WHERE factor='run_details' AND date=? AND COALESCE(value,'')!='' LIMIT 1",
        (date,),
    ).fetchone()
    if not row:
        return None
    text = " ".join(row["value"].split())
    return text[:max_len] + ("…" if len(text) > max_len else "")


def _run_spacing_evidence(conn: sqlite3.Connection, analysis_date: str, q: dict) -> str | None:
    """Precomputed evidence for the run-spacing question: runs after 1-2 day gaps
    vs 4+ day gaps, compared on time-in-zone and HR. Interval sessions (>=25% red
    by Whoop time-in-zone) are excluded from the comparison groups — they are
    designed-hard and would pollute an easy-run HR comparison. The gap itself is
    computed against the previous run of ANY kind (spacing = days since last run)."""
    since = q.get("since", "2026-06-01")
    days = _run_day_zone_stats(conn, since, analysis_date)
    if len(days) < 3:
        return None
    min_n = int(q.get("min_n_per_group", 4))
    short_g: list[dict] = []
    long_g: list[dict] = []
    for prev, cur in zip(days, days[1:]):
        gap = (datetime.strptime(cur["date"], "%Y-%m-%d") - datetime.strptime(prev["date"], "%Y-%m-%d")).days
        if cur["rp"] >= 25:
            continue  # designed hard session (e.g. Norwegian 4x4) — excluded from groups
        entry = dict(cur, gap=gap)
        if 1 <= gap <= 2:
            short_g.append(entry)
        elif gap >= 4:
            long_g.append(entry)
    yesterday = next((d for g in (short_g, long_g) for d in g if d["date"] == analysis_date), None)
    reachable = len(short_g) >= min_n and len(long_g) >= min_n
    if not yesterday and not reachable:
        return None  # nothing new and no answer reachable — stay silent this run

    def agg(group: list[dict], key: str):
        vals = [d[key] for d in group if d.get(key) is not None]
        return round(sum(vals) / len(vals), 1) if vals else None

    lines = [f"  QUESTION [{q['id']}]: {q['question']}"]
    if q.get("context"):
        lines.append(f"  Context: {q['context']}")
    lines.append(
        f"  Evidence (runs since {since}, from Whoop time-in-zone; interval sessions with >=25% red excluded "
        f"from groups; gap = days since previous run of any kind):"
    )
    for label, group in (("After 1-2 day gap", short_g), ("After 4+ day gap", long_g)):
        if group:
            lines.append(
                f"    {label}: n={len(group)} | avg split GREEN {agg(group, 'gp')}% / shallow gray {agg(group, 'sp')}% / "
                f"DEEP gray {agg(group, 'dp')}% / RED {agg(group, 'rp')}% | avg HR {agg(group, 'avg_hr')}"
            )
        else:
            lines.append(f"    {label}: n=0")
    for d in long_g[-4:]:
        pace = _pace_for_date(conn, d["date"])
        note = _run_notes_snippet(conn, d["date"])
        lines.append(
            f"      long-gap run {d['date']} (gap {d['gap']}d): GREEN {d['gp']}%/shallow {d['sp']}%/DEEP {d['dp']}%/RED {d['rp']}%, "
            f"avg HR {d['avg_hr']}{f', pace {pace}' if pace else ''}{f' — notes: \"{note}\"' if note else ''}"
        )
    if yesterday:
        grp = "1-2 day gap" if yesterday in short_g else "4+ day gap"
        pace = _pace_for_date(conn, analysis_date)
        lines.append(
            f"  NEW EVIDENCE: yesterday's run ({analysis_date}, gap {yesterday['gap']}d) joins the {grp} group: "
            f"GREEN {yesterday['gp']}%/shallow {yesterday['sp']}%/DEEP {yesterday['dp']}%/RED {yesterday['rp']}%, avg HR {yesterday['avg_hr']}"
            f"{f', pace {pace}' if pace else ''}."
        )
    if reachable:
        lines.append(
            f"  Reporting rule: ANSWER REACHABLE (both groups at n>={min_n}). State the comparison plainly with "
            f"the n's; N=1 evidence, so frame as his pattern, not physiology law."
        )
    else:
        lines.append(
            "  Reporting rule: evidence still accumulating — one or two sentences at most (the new data point + "
            "running tally); do NOT conclude yet."
        )
    return "\n".join(lines)


def format_standing_questions(conn: sqlite3.Connection, analysis_date: str) -> str:
    """Check every open registry question against the data. Empty string when no
    question has anything to report (the common case) or the registry is absent."""
    if not STANDING_QUESTIONS.exists():
        return ""
    try:
        registry = json.loads(STANDING_QUESTIONS.read_text())
    except Exception as e:
        print(f"standing_questions.json unreadable ({e}) — skipping", file=sys.stderr)
        return ""
    blocks = []
    for q in registry.get("questions", []):
        if q.get("status") != "open":
            continue
        try:
            if q.get("analysis") == "run_spacing":
                block = _run_spacing_evidence(conn, analysis_date, q)
                if block:
                    blocks.append(block)
            # New analysis types get implemented here; unknown types are skipped.
        except Exception as e:
            print(f"standing question {q.get('id')} failed ({e}) — skipping", file=sys.stderr)
    if not blocks:
        return ""
    return (
        "=== STANDING QUESTIONS (open N=1 experiments; evidence PRECOMPUTED in code — narrate and interpret "
        "only, never recompute groups, gaps, or percentages) ===\n" + "\n".join(blocks)
    )


# ---------------------------------------------------------------------------
# MARATHON BLOCK INSTRUMENTATION (~Dec 2026 race, 16-week block from late Aug).
# Fully activates when weekly mileage progression begins; degrades gracefully
# now (missing distances are labeled, load flag stays inactive until data supports it).
# ---------------------------------------------------------------------------

def _week_zone_split(conn: sqlite3.Connection, start: str, end: str) -> tuple[int, int, int, int] | None:
    """(green%, shallow-gray%, deep-gray%, red%) for a week's runs; per-run shallow/deep split."""
    rows = conn.execute(
        "SELECT max_hr, zone_0_ms, zone_1_ms, zone_2_ms, zone_3_ms, zone_4_ms, zone_5_ms "
        "FROM workouts WHERE sport_name='running' AND date>=? AND date<=?",
        (start, end),
    ).fetchall()
    tot = {"green": 0.0, "shallow": 0.0, "deep": 0.0, "red": 0.0}
    for r in rows:
        b = hr_zones.bucket_minutes([(r[f"zone_{i}_ms"] or 0) / 60000 for i in range(6)], r["max_hr"])
        for k in tot:
            tot[k] += b[k]
    total = sum(tot.values())
    if total <= 0:
        return None
    return tuple(hr_zones.pct(tot[k], total) for k in ("green", "shallow", "deep", "red"))


def format_marathon_block(conn: sqlite3.Connection, briefing_date: str) -> str:
    bd = datetime.strptime(briefing_date, "%Y-%m-%d")
    this_monday = bd - timedelta(days=bd.weekday())
    weeks = []
    for i in range(7, -1, -1):
        ws = this_monday - timedelta(days=7 * i)
        we = min(ws + timedelta(days=6), bd)
        days = _run_days(conn, ws.strftime("%Y-%m-%d"), we.strftime("%Y-%m-%d"))
        known = [m for m in days.values() if m]
        weeks.append({
            "ws": ws, "we": we, "runs": len(days),
            "miles": round(sum(known), 1), "missing": len(days) - len(known),
            "current": i == 0,
        })
    if not any(w["runs"] for w in weeks):
        return ""  # no running data at all — skip the whole section

    block_start = datetime.strptime(MARATHON_BLOCK_START, "%Y-%m-%d")
    if bd < block_start:
        phase = (
            f"PRE-BLOCK: {(block_start - bd).days} days until the {MARATHON_BLOCK_WEEKS}-week block starts "
            f"(~{MARATHON_BLOCK_START}); race ~{MARATHON_RACE}. Current focus = aerobic base + gray-zone reduction."
        )
    else:
        wk = min((bd - block_start).days // 7 + 1, MARATHON_BLOCK_WEEKS)
        phase = f"Week {wk} of {MARATHON_BLOCK_WEEKS} in the marathon block (race ~{MARATHON_RACE})."

    lines = ["=== MARATHON BLOCK INSTRUMENTATION (precomputed — use these numbers verbatim) ==="]
    lines.append(f"  {phase}")
    lines.append("  Weekly running volume (calendar weeks Mon-Sun, miles where distance is known):")
    for w in weeks:
        tag = " <- current week (partial)" if w["current"] else ""
        miss = f" (+{w['missing']} run(s) missing distance)" if w["missing"] else ""
        lines.append(f"    wk of {w['ws'].strftime('%m/%d')}: {w['runs']} run(s), {w['miles']} mi{miss}{tag}")

    # Week-over-week load flag: only between the two most recent COMPLETED weeks,
    # and only when both have complete distance data and meaningful volume.
    completed = [w for w in weeks if not w["current"]]
    flag_done = False
    if len(completed) >= 2:
        prev_wk, last_wk = completed[-2], completed[-1]
        if (prev_wk["miles"] >= 3 and last_wk["runs"] > 0
                and prev_wk["missing"] == 0 and last_wk["missing"] == 0):
            ratio = round(last_wk["miles"] / prev_wk["miles"], 2) if prev_wk["miles"] else None
            if ratio is not None:
                if ratio > 1.3:
                    verdict = "CAUTION — load jump above the 1.3x ramp guideline; flag it and recommend consolidation"
                else:
                    verdict = "within the <=1.3x safe ramp"
                lines.append(
                    f"  Week-over-week load: {prev_wk['miles']} mi -> {last_wk['miles']} mi = {ratio}x ({verdict})."
                )
                flag_done = True
    if not flag_done:
        lines.append(
            "  Week-over-week load flag: INACTIVE (volume too low or distances missing) — it activates once "
            "weekly mileage progression begins. Do not invent a load verdict."
        )

    # Gray-zone trend, the named problem. Since 9/7/26 judged on DEEP gray (Z3 at 155+);
    # shallow gray (149-154) is reported alongside but is near-Zone-2, not the problem.
    trend = []
    for w in weeks[-4:]:
        split = _week_zone_split(conn, w["ws"].strftime("%Y-%m-%d"), w["we"].strftime("%Y-%m-%d"))
        if split:
            trend.append(f"wk {w['ws'].strftime('%m/%d')}: {split[2]}% deep gray (+{split[1]}% shallow)")
    if trend:
        lines.append(f"  DEEP gray (Z3 at 155+) share by week — the NAMED PROBLEM (target <=15%): {'; '.join(trend)}.")
        lines.append(
            "  Judge the drift trend against the 15% DEEP-gray target and the rolling 80/20 scorecard; shallow gray "
            "is minutes just over the Karvonen line and does not count as drift. Gray-zone reduction "
            "matters more than raw mileage until the block starts."
        )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# SELF-GRADING: log each day's main recommendation, grade adherence + outcome
# in code once the data lands, and surface a monthly calibration summary.
# ---------------------------------------------------------------------------

def _ensure_reco_table(conn: sqlite3.Connection):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS brief_recommendations (
            date TEXT PRIMARY KEY,
            strain_target_low REAL,
            strain_target_high REAL,
            recommendation TEXT,
            logged_at TEXT NOT NULL,
            graded_at TEXT,
            actual_strain REAL,
            next_day_recovery REAL,
            adherence TEXT
        )"""
    )
    conn.commit()


def _parse_recommendation(briefing_text: str) -> tuple[float | None, float | None, str] | None:
    """Extract the Today's Recommendations section and its strain target.
    Returns (low, high, section_text) or None when the section is absent."""
    m = re.search(r"##\s*Today'?s Recommendations\s*(.*?)(?=\n##|\Z)", briefing_text, re.S)
    if not m:
        return None
    body = m.group(1).strip()
    lo = hi = None
    rng = re.search(r"[Ss]train[^\n\d]*?(\d+(?:\.\d+)?)\s*(?:-|to)\s*(\d+(?:\.\d+)?)", body)
    if rng:
        lo, hi = float(rng.group(1)), float(rng.group(2))
    else:
        single = re.search(r"[Ss]train[^\n\d]*?(\d+(?:\.\d+)?)", body)
        if single:
            lo = hi = float(single.group(1))
    return lo, hi, body[:2000]


def _log_recommendation(conn: sqlite3.Connection, briefing_date: str, briefing_text: str):
    _ensure_reco_table(conn)
    parsed = _parse_recommendation(briefing_text)
    if not parsed:
        return
    lo, hi, body = parsed
    conn.execute(
        "INSERT OR REPLACE INTO brief_recommendations (date, strain_target_low, strain_target_high, "
        "recommendation, logged_at) VALUES (?, ?, ?, ?, ?)",
        (briefing_date, lo, hi, body, datetime.now().isoformat()),
    )
    conn.commit()


def _backfill_recommendations(conn: sqlite3.Connection):
    """One-time: seed the table from historical briefs already stored in the
    briefings table, so calibration has data from day one. Idempotent (INSERT OR IGNORE)."""
    rows = conn.execute("SELECT date, content FROM briefings ORDER BY date").fetchall()
    n = 0
    for r in rows:
        parsed = _parse_recommendation(r["content"] or "")
        if not parsed:
            continue
        lo, hi, body = parsed
        cur = conn.execute(
            "INSERT OR IGNORE INTO brief_recommendations (date, strain_target_low, strain_target_high, "
            "recommendation, logged_at) VALUES (?, ?, ?, ?, ?)",
            (r["date"], lo, hi, body, datetime.now().isoformat()),
        )
        n += cur.rowcount
    conn.commit()
    if n:
        print(f"Backfilled {n} historical recommendations into brief_recommendations.", file=sys.stderr)


def _grade_recommendations(conn: sqlite3.Connection, briefing_date: str):
    """Grade every ungraded past recommendation IN CODE: did the recommended
    strain band happen (adherence), and what did next-day recovery do (outcome).
    A +/-1.0 tolerance keeps 'strain 10-12, landed 12.4' from reading as a violation."""
    _ensure_reco_table(conn)
    if conn.execute("SELECT COUNT(*) FROM brief_recommendations").fetchone()[0] == 0:
        _backfill_recommendations(conn)
    rows = conn.execute(
        "SELECT date, strain_target_low, strain_target_high FROM brief_recommendations "
        "WHERE graded_at IS NULL AND date < ?",
        (briefing_date,),
    ).fetchall()
    now = datetime.now().isoformat()
    for r in rows:
        d = r["date"]
        strain_row = conn.execute("SELECT score FROM strain WHERE date=?", (d,)).fetchone()
        next_day = (datetime.strptime(d, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
        rec_row = conn.execute("SELECT score FROM recovery WHERE date=?", (next_day,)).fetchone()
        actual = strain_row["score"] if strain_row else None
        next_rec = rec_row["score"] if rec_row else None
        days_old = (datetime.strptime(briefing_date, "%Y-%m-%d") - datetime.strptime(d, "%Y-%m-%d")).days
        if actual is None and days_old < 3:
            continue  # strain may still sync — wait before writing no_data
        if r["strain_target_low"] is None:
            adherence = "unparsed"
        elif actual is None:
            adherence = "no_data"
        elif actual > r["strain_target_high"] + 1.0:
            adherence = "over"
        elif actual < r["strain_target_low"] - 1.0:
            adherence = "under"
        else:
            adherence = "followed"
        conn.execute(
            "UPDATE brief_recommendations SET graded_at=?, actual_strain=?, next_day_recovery=?, adherence=? "
            "WHERE date=?",
            (now, actual, next_rec, adherence, d),
        )
    conn.commit()


def format_calibration_block(conn: sqlite3.Connection, briefing_date: str, force: bool = False) -> str:
    """Monthly calibration summary (1st of the month, or forced via --calibrate).
    Everything here is computed in code; the model reports and interprets only."""
    bd = datetime.strptime(briefing_date, "%Y-%m-%d")
    if not force and bd.day != 1:
        return ""
    _ensure_reco_table(conn)
    since = (bd - timedelta(days=35)).strftime("%Y-%m-%d")
    rows = conn.execute(
        "SELECT date, strain_target_low, strain_target_high, actual_strain, next_day_recovery, adherence "
        "FROM brief_recommendations WHERE graded_at IS NOT NULL AND date >= ? AND date < ? ORDER BY date",
        (since, briefing_date),
    ).fetchall()
    lines = ["=== SELF-GRADING / CALIBRATION (last ~35 days, computed in code — report, don't recompute) ==="]
    if not rows:
        lines.append("  No graded recommendations yet (recommendation logging started 8/5/26). Say one sentence: "
                      "the brief now grades its own advice and the first calibration report will land next month.")
        return "\n".join(lines)
    graded = [r for r in rows if r["adherence"] in ("followed", "over", "under")]
    followed = [r for r in graded if r["adherence"] == "followed"]
    over = [r for r in graded if r["adherence"] == "over"]
    under = [r for r in graded if r["adherence"] == "under"]
    lines.append(
        f"  {len(rows)} recommendations logged; {len(graded)} gradeable against a strain target. "
        f"Adherence: {len(followed)} followed, {len(over)} over target, {len(under)} under target."
    )

    def avg_rec(group):
        vals = [r["next_day_recovery"] for r in group if r["next_day_recovery"] is not None]
        return round(sum(vals) / len(vals), 1) if vals else None

    fr, orr = avg_rec(followed), avg_rec(over)
    if fr is not None and orr is not None and len(followed) >= 3 and len(over) >= 3:
        lines.append(
            f"  Outcome: avg next-day recovery {fr} on followed days vs {orr} on over-target days "
            f"(n={len(followed)}/{len(over)})."
        )
    elif fr is not None:
        lines.append(f"  Outcome: avg next-day recovery {fr} on followed days (comparison group still too small).")
    worst = [r for r in over if r["actual_strain"] is not None and r["strain_target_high"] is not None]
    worst.sort(key=lambda r: r["actual_strain"] - r["strain_target_high"], reverse=True)
    for r in worst[:3]:
        lines.append(
            f"    biggest miss {r['date']}: recommended <= {r['strain_target_high']:g}, actual strain "
            f"{r['actual_strain']:g}, next-day recovery {r['next_day_recovery'] if r['next_day_recovery'] is not None else 'N/A'}."
        )
    lines.append(
        "  Write 2-4 sentences: adherence rate, whether following the advice actually paid off in the data, and "
        "ONE concrete adjustment to how recommendations should be given. No moralizing about individual days."
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# AGENTIC ANALYSIS: read-only SQLite tool + tool-use loop. The model can pull
# extra context before writing, but every classification stays precomputed in
# the data blocks above (the 8/02 'bullshit' incident rule).
# ---------------------------------------------------------------------------

DB_SCHEMA_SUMMARY = (
    "SQLite tables (dates are TEXT 'YYYY-MM-DD'): "
    "recovery(date UNIQUE, score, hrv_ms, rhr_bpm, spo2_pct, skin_temp_c); "
    "sleep(date, start_time, end_time, total_ms, rem_ms, sws_ms, light_ms, awake_ms, disturbances, "
    "sleep_efficiency, sleep_need_ms, sleep_debt_ms, respiratory_rate, is_nap, sleep_consistency_pct, "
    "sleep_performance_pct, timezone_offset, sleep_cycle_count) — filter is_nap=0 for main sleep; "
    "strain(date UNIQUE, score, avg_hr, max_hr, kilojoules); "
    "workouts(date, sport_name, start_time, end_time, strain, avg_hr, max_hr, kilojoules, distance_m, "
    "zone_0_ms..zone_5_ms) — zone_*_ms is Whoop time-in-zone, the ONLY valid basis for intensity; "
    "lifestyle_log(date, factor, value, numeric_value) — factors include stress, mouth_tape, caffeine_cutoff, "
    "last_meal, screen_cutoff, journal_takeaways, run_details, neck_routine, neck_stiffness, screen_time_iphone; "
    "strava_activities(date, type, distance_m, moving_time_s, elevation_gain_m, avg_hr, avg_pace_per_km_s) — "
    "stale after 2026-06-28 (API went subscriber-only); "
    "briefings(date, content) — past briefs; correlations(factor_a, factor_b, pearson_r, p_value, n_observations); "
    "weekly_reviews(week_start, week_end, content, metrics_json); "
    "brief_recommendations(date, strain_target_low, strain_target_high, actual_strain, next_day_recovery, adherence)."
)

DB_TOOL = {
    "name": "query_health_db",
    "description": (
        "Run a single read-only SQL SELECT against Minho's health database to pull additional history or "
        "context before writing the brief (e.g. how many times has RHR been this low, what happened the last "
        "3 times recovery dropped below 40, sleep consistency over 30 days, what did the brief say last time "
        "a similar pattern appeared). " + DB_SCHEMA_SUMMARY + " "
        "Rules: SELECT/WITH only; results capped at 200 rows; long text cells truncated. Do NOT use this tool "
        "to re-derive classifications the prompt already precomputes (zone splits, run verdicts, weekly mileage, "
        "gaps, adherence, calibration) — those precomputed blocks are authoritative and final."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "sql": {"type": "string", "description": "A single SQL SELECT (or WITH...SELECT) statement."}
        },
        "required": ["sql"],
    },
}

MAX_TOOL_TURNS = 8


def _execute_db_tool(sql: str) -> tuple[str, bool]:
    """Execute a model-supplied query read-only. Returns (result_json, is_error)."""
    stmt = (sql or "").strip().rstrip(";").strip()
    if not re.match(r"(?is)^(select|with)\b", stmt) or ";" in stmt:
        return ("Error: only a single read-only SELECT (or WITH...SELECT) statement is allowed.", True)
    try:
        ro = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5)
        ro.row_factory = sqlite3.Row
        try:
            rows = ro.execute(stmt).fetchmany(201)
        finally:
            ro.close()
    except sqlite3.Error as e:
        return (f"SQL error: {e}", True)
    truncated = len(rows) > 200
    out = [dict(r) for r in rows[:200]]
    for r in out:
        for k, v in r.items():
            if isinstance(v, str) and len(v) > 400:
                r[k] = v[:400] + "…[truncated]"
    payload = json.dumps(out, default=str)
    if truncated:
        payload += "\n[Result truncated at 200 rows]"
    return (payload, False)


def _call_api_with_retry(client: Anthropic, **kwargs):
    """3-attempt backoff around a Messages call — a transient blip must not skip
    the day's brief (the 7/8 failure)."""
    for attempt in range(3):
        try:
            return client.messages.create(**kwargs)
        except Exception as e:
            if attempt == 2:
                print(f"Briefing API failed after 3 attempts: {e}", file=sys.stderr)
                raise
            wait = 8 * (attempt + 1)
            print(f"Briefing API error (attempt {attempt + 1}/3): {e}. Retrying in {wait}s...", file=sys.stderr)
            time.sleep(wait)


def _agentic_generate(client: Anthropic, system_prompt: str, user_prompt: str) -> tuple[str, int, int]:
    """Tool-use loop: the model may query health.db (read-only) before writing.
    Returns (briefing_text, total_input_tokens, total_output_tokens)."""
    messages: list[dict] = [{"role": "user", "content": user_prompt}]
    total_in = total_out = 0
    response = None
    for turn in range(MAX_TOOL_TURNS):
        kwargs = dict(
            model=MODEL,
            max_tokens=16000,  # thinking is on by default on this model and counts against max_tokens
            system=[{"type": "text", "text": system_prompt, "cache_control": {"type": "ephemeral"}}],
            tools=[DB_TOOL],
            messages=messages,
        )
        if turn == MAX_TOOL_TURNS - 1:
            kwargs["tool_choice"] = {"type": "none"}  # force the final write
        response = _call_api_with_retry(client, **kwargs)
        total_in += response.usage.input_tokens
        total_out += response.usage.output_tokens
        if response.stop_reason != "tool_use":
            break
        messages.append({"role": "assistant", "content": response.content})
        results = []
        for block in response.content:
            if block.type == "tool_use":
                sql = (block.input or {}).get("sql", "")
                print(f"  db query: {' '.join(str(sql).split())[:140]}", file=sys.stderr)
                out, is_err = _execute_db_tool(sql)
                results.append({
                    "type": "tool_result", "tool_use_id": block.id,
                    "content": out, "is_error": is_err,
                })
        messages.append({"role": "user", "content": results})
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    if not text:
        raise RuntimeError(f"Briefing model returned no text (stop_reason={response.stop_reason}).")
    return text, total_in, total_out


def _load_env():
    env_file = ROOT / ".env.local"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def query_day(conn: sqlite3.Connection, date: str) -> dict:
    """Get all health data for a specific date."""
    recovery = conn.execute("SELECT * FROM recovery WHERE date = ?", (date,)).fetchone()
    sleep = conn.execute(
        "SELECT * FROM sleep WHERE is_nap = 0 AND date = ?", (date,)
    ).fetchone()
    strain = conn.execute("SELECT * FROM strain WHERE date = ?", (date,)).fetchone()
    workouts = conn.execute("SELECT * FROM workouts WHERE date = ?", (date,)).fetchall()
    lifestyle = conn.execute(
        "SELECT factor, value, numeric_value FROM lifestyle_log WHERE date = ?", (date,)
    ).fetchall()

    return {
        "recovery": dict(recovery) if recovery else None,
        "sleep": dict(sleep) if sleep else None,
        "strain": dict(strain) if strain else None,
        "workouts": [dict(w) for w in workouts],
        "lifestyle": [{"factor": f, "value": v, "numeric": n} for f, v, n in lifestyle],
    }


def query_trends(conn: sqlite3.Connection, end_date: str, days: int = 14) -> list[dict]:
    """Get recent trend data."""
    start = (datetime.strptime(end_date, "%Y-%m-%d") - timedelta(days=days)).strftime("%Y-%m-%d")
    rows = conn.execute("""
        SELECT r.date, r.score as recovery, r.hrv_ms, r.rhr_bpm, r.spo2_pct, r.skin_temp_c,
               s.total_ms as sleep_ms, s.rem_ms, s.sws_ms, s.sleep_efficiency,
               s.respiratory_rate, s.disturbances, s.sleep_debt_ms,
               st.score as strain
        FROM recovery r
        LEFT JOIN sleep s ON r.date = s.date AND s.is_nap = 0
        LEFT JOIN strain st ON r.date = st.date
        WHERE r.date >= ? AND r.date <= ?
        ORDER BY r.date
    """, (start, end_date)).fetchall()
    return [dict(r) for r in rows]


def detect_deviations(lifestyle: list[dict], protocol_text: str) -> list[str]:
    """Detect protocol deviations from lifestyle log entries."""
    deviations = []
    factors = {e["factor"]: e for e in lifestyle}

    # No structured alcohol field exists by design — Minho records alcohol in his
    # free-text notes. Do not anchor to a structured 'alcohol' factor here; the
    # briefing reads alcohol straight from the notes, which are the source of truth.

    if "caffeine_cutoff" in factors:
        v = factors["caffeine_cutoff"]["value"]
        deviations.append(f"Caffeine cutoff: {v}")

    if "last_meal" in factors:
        v = factors["last_meal"]["value"]
        deviations.append(f"Last meal: {v} (protocol: 2-3h before bed)")

    if "mouth_tape" in factors:
        v = factors["mouth_tape"]["value"]
        if v.lower() in ("no", "false", "0"):
            deviations.append("No mouth tape (protocol: use mouth tape + nasal spray)")

    if "gym_end_time" in factors:
        v = factors["gym_end_time"]["value"]
        deviations.append(f"Gym ended at {v} (protocol: 3-4h before bed minimum)")

    if "screen_cutoff" in factors:
        v = factors["screen_cutoff"]["value"]
        deviations.append(f"Screen cutoff: {v} (protocol: no phone 1-2h before bed)")

    return deviations


def compute_baselines(trends: list[dict]) -> dict:
    """Compute personal baselines from recent data."""
    def avg(vals):
        clean = [v for v in vals if v is not None]
        return round(sum(clean) / len(clean), 1) if clean else None

    return {
        "hrv_14d": avg([t["hrv_ms"] for t in trends]),
        "rhr_14d": avg([t["rhr_bpm"] for t in trends]),
        "recovery_14d": avg([t["recovery"] for t in trends]),
        "sleep_hours_14d": avg([t["sleep_ms"] / 3600000 if t.get("sleep_ms") else None for t in trends]),
        "spo2_14d": avg([t["spo2_pct"] for t in trends]),
        "strain_14d": avg([t["strain"] for t in trends]),
        "respiratory_rate_14d": avg([t["respiratory_rate"] for t in trends]),
        "skin_temp_14d": avg([t["skin_temp_c"] for t in trends]),
    }


def _utc_to_local_str(iso: str | None, offset: str | None = None) -> str | None:
    """Convert a Whoop UTC ISO timestamp to a local time string like '1:42 AM'.

    Uses the record's own timezone offset when provided (correct during travel);
    otherwise falls back to the machine's local time.
    """
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        tz = _parse_offset(offset)
        return dt.astimezone(tz).strftime("%-I:%M %p") if tz else dt.astimezone().strftime("%-I:%M %p")
    except Exception:
        return None


def _parse_offset(offset_str: str | None):
    """Parse a Whoop timezone_offset like '-04:00' into a fixed-offset tzinfo."""
    if not offset_str or len(offset_str) < 6:
        return None
    try:
        sign = 1 if offset_str[0] == "+" else -1
        hh, mm = offset_str[1:].split(":")
        return timezone(sign * timedelta(hours=int(hh), minutes=int(mm)))
    except (ValueError, TypeError):
        return None


def _parse_utc(iso: str | None) -> datetime | None:
    """Parse a Whoop UTC ISO timestamp into an aware datetime."""
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


# Whoop auto-detects low-strain "activity"/"walking" blips (ambient movement, a
# short walk, chores) that are NOT training sessions. The late-exercise rule is
# about INTENSE exercise that elevates cortisol/sympathetic tone, so only count
# workouts above this strain as "real exercise" for the bed-gap rule. A strain-4
# blip at 9:43 PM is not a workout and must never produce a "violation".
REAL_EXERCISE_STRAIN = 8.0


def _exercise_to_bed_line(workouts: list[dict], sleep_onset_iso: str | None) -> str | None:
    """Precompute the exercise-to-bed gap so the model never does clock math itself.

    LLMs reliably botch durations across the midnight boundary (a 10 PM workout to
    a 2:30 AM onset got read as ~1.5h and flagged a false 'violation'). Compute the
    real gap from the LAST *genuine* workout's end to sleep onset and state the verdict.
    Low-strain Whoop auto-detections are excluded so they can't fake a violation.
    """
    onset = _parse_utc(sleep_onset_iso)
    if not onset or not workouts:
        return None
    # Only genuine training sessions count — filter out low-strain auto-detections.
    real = [w for w in workouts if (w.get("strain") or 0) >= REAL_EXERCISE_STRAIN]
    if not real:
        return None  # nothing intense enough to trigger the late-exercise rule
    ends = [e for e in (_parse_utc(w.get("end_time")) for w in real) if e]
    if not ends:
        return None
    last_end = max(ends)
    gap_h = (onset - last_end).total_seconds() / 3600
    if gap_h < 0:
        return None  # onset before last workout end — data oddity, skip rather than mislead
    if gap_h >= 4:
        verdict = "COMPLIANT (>=4h clears the 3-4h rule — NOT a violation)"
    elif gap_h >= 3:
        verdict = "BORDERLINE (inside the 3-4h cushion, not a clear violation)"
    else:
        verdict = "VIOLATION (under 3h before sleep onset)"
    end_local = last_end.astimezone().strftime("%-I:%M %p")
    onset_local = onset.astimezone().strftime("%-I:%M %p")
    return (
        f"  Exercise-to-bed gap (PRECOMPUTED — use this, do NOT recompute clock math): "
        f"last workout ended {end_local}, sleep onset {onset_local}, gap = {gap_h:.1f}h. "
        f"Rule = avoid intense exercise within 3-4h of sleep. Verdict: {verdict}."
    )


def format_briefing_data(
    today_recovery: dict | None,
    today_sleep: dict | None,
    yesterday_strain: dict | None,
    yesterday_workouts: list[dict],
    yesterday_lifestyle: list[dict],
    baselines: dict,
    display_briefing: str,
    display_analysis: str,
) -> str:
    """Format all data for the prompt.

    Today (briefing_date): recovery + sleep (measured upon waking)
    Yesterday (analysis_date): strain, workouts, lifestyle check-in
    """
    lines = []

    # --- Today's recovery (measured this morning) ---
    lines.append(f"=== THIS MORNING ({display_briefing}) - Recovery & Sleep ===")
    r = today_recovery or {}
    lines.append(f"Recovery: {r.get('score', 'N/A')} (14d avg: {baselines.get('recovery_14d', 'N/A')})")
    lines.append(f"HRV: {r.get('hrv_ms', 'N/A')}ms (14d avg: {baselines.get('hrv_14d', 'N/A')}ms)")
    lines.append(f"RHR: {r.get('rhr_bpm', 'N/A')}bpm (14d avg: {baselines.get('rhr_14d', 'N/A')}bpm)")
    lines.append(f"SpO2: {r.get('spo2_pct', 'N/A')}% (14d avg: {baselines.get('spo2_14d', 'N/A')}%)")
    skin_c = r.get('skin_temp_c')
    skin_f = round(skin_c * 9/5 + 32, 1) if skin_c else 'N/A'
    baseline_skin_f = round(baselines.get('skin_temp_14d', 0) * 9/5 + 32, 1) if baselines.get('skin_temp_14d') else 'N/A'
    lines.append(f"Skin Temp: {skin_f}°F (14d avg: {baseline_skin_f}°F)")

    # --- Last night's sleep (analysis night → briefing morning) ---
    if today_sleep:
        s = today_sleep
        total_h = round(s.get("total_ms", 0) / 3600000, 1) if s.get("total_ms") else "N/A"
        awake_h = round(s.get("awake_ms", 0) / 3600000, 1) if s.get("awake_ms") else 0
        sleep_h = round(total_h - awake_h, 1) if isinstance(total_h, float) else "N/A"
        def _stage_h(key: str) -> str:
            ms = s.get(key)
            return f"{round(ms / 3600000, 1)}h" if ms else "N/A"
        tz = s.get("timezone_offset")
        lines.append(f"\nSleep (last night, {display_analysis} night into {display_briefing} morning):")
        onset = _utc_to_local_str(s.get("start_time"), tz)
        wake = _utc_to_local_str(s.get("end_time"), tz)
        if onset or wake:
            tznote = f" [tz {tz}]" if tz and tz != "-04:00" else ""
            lines.append(f"  Sleep onset: {onset or 'N/A'} | Wake: {wake or 'N/A'} (local time{tznote})")
        lines.append(f"  Total: {sleep_h}h asleep ({total_h}h in bed)")
        lines.append(
            f"  Stages (ACTUAL HOURS — report stages in hours, NEVER as percentages; percentages "
            f"mislead when total sleep varies): REM {_stage_h('rem_ms')} | Deep {_stage_h('sws_ms')} | "
            f"Light {_stage_h('light_ms')} | Awake {_stage_h('awake_ms')}"
        )
        if s.get("sleep_cycle_count") is not None:
            lines.append(f"  Sleep cycles completed: {s.get('sleep_cycle_count')} (more complete cycles = better continuity)")
        lines.append(f"  Efficiency: {s.get('sleep_efficiency', 'N/A')}% | Consistency: {round(s['sleep_consistency_pct']) if s.get('sleep_consistency_pct') is not None else 'N/A'}% | Performance: {round(s['sleep_performance_pct']) if s.get('sleep_performance_pct') is not None else 'N/A'}%")
        lines.append(f"  Disturbances: {s.get('disturbances', 'N/A')}")
        lines.append(f"  Respiratory Rate: {s.get('respiratory_rate', 'N/A')} (14d avg: {baselines.get('respiratory_rate_14d', 'N/A')})")
        # Sleep-need breakdown: shows WHY he needs the sleep he needs (debt + training load)
        debt_h = round(s.get("sleep_debt_ms", 0) / 3600000, 1) if s.get("sleep_debt_ms") else 0
        strain_need_h = round(s.get("need_from_strain_ms", 0) / 3600000, 1) if s.get("need_from_strain_ms") else 0
        base_h = round(s.get("sleep_need_ms", 0) / 3600000, 1) if s.get("sleep_need_ms") else 0
        lines.append(f"  Sleep need breakdown: {base_h}h baseline + {debt_h}h from sleep debt + {strain_need_h}h from recent training strain")
    else:
        lines.append(f"\nSleep: Not yet synced for last night.")

    # --- Yesterday's activity ---
    lines.append(f"\n=== YESTERDAY ({display_analysis}) - Activity & Check-in ===")
    st = yesterday_strain or {}
    lines.append(f"Strain: {st.get('score', 'N/A')}/21 (14d avg: {baselines.get('strain_14d', 'N/A')})")
    # Energy expenditure (kJ -> kcal). Whoop reports kilojoules on the daily cycle.
    kj = st.get("kilojoules")
    if kj:
        lines.append(f"Energy expenditure: {round(kj)} kJ (~{round(kj / 4.184)} kcal burned)")

    if yesterday_workouts:
        lines.append(f"\nWorkouts:  ({hr_zones.table_str()})")
        for w in yesterday_workouts:
            tz = w.get("timezone_offset")
            # Show actual local start-end clock times so the model never invents them.
            w_start = _utc_to_local_str(w.get("start_time"), tz)
            w_end = _utc_to_local_str(w.get("end_time"), tz)
            timing = f" [{w_start}-{w_end} local]" if (w_start and w_end) else ""
            duration = ""
            if w.get("start_time") and w.get("end_time"):
                try:
                    s = datetime.fromisoformat(w["start_time"])
                    e = datetime.fromisoformat(w["end_time"])
                    duration = f" ({int((e - s).total_seconds() / 60)}min)"
                except Exception:
                    pass
            # Flag low-strain entries as Whoop auto-detections, not real training.
            if (w.get("strain") or 0) < REAL_EXERCISE_STRAIN:
                noise = " [LOW STRAIN — likely a Whoop auto-detection (ambient movement/short walk), NOT a real training session; do not call it a workout and never flag it as exercise-too-close-to-bed]"
                lines.append(f"  - {w.get('sport_name', 'Unknown')}{timing}{duration}: strain {w.get('strain', 'N/A')}, avg HR {w.get('avg_hr', 'N/A')}, max HR {w.get('max_hr', 'N/A')}{noise}")
                continue
            lines.append(f"  - {w.get('sport_name', 'Unknown')}{timing}{duration}: strain {w.get('strain', 'N/A')}, avg HR {w.get('avg_hr', 'N/A')}, max HR {w.get('max_hr', 'N/A')}")
            # Time-in-zone from Whoop (minutes per zone) — the AUTHORITATIVE view of how the
            # session was actually spent. Average HR is a single number that hides the split
            # (a run averaging 138 can be a third Zone 3), so for runs we lead with the real
            # distribution + a precomputed green/gray/red verdict and demote avg HR to context.
            zmins_raw = [(w.get(f"zone_{i}_ms") or 0) / 60000 for i in range(6)]
            z_total = sum(zmins_raw)
            is_run = (w.get("sport_name") or "").lower() == "running"

            if is_run and z_total > 0:
                b = hr_zones.bucket_minutes(zmins_raw, w.get("max_hr"))
                gp, sp, dp, rp, wg = (hr_zones.pct(b[k], z_total)
                                      for k in ("green", "shallow", "deep", "red", "weighted_green"))
                per = ", ".join(f"Z{i} {round(m)}min" for i, m in enumerate(zmins_raw) if m >= 0.5)
                lines.append(
                    f"      → ACTUAL time-in-zone from Whoop (what you see in the Whoop app — judge the run "
                    f"by THIS, not by average HR): {per}  [{round(z_total)}min total]."
                )
                lines.append(
                    f"        Split: GREEN (easy, Z0-2) {gp}%  |  SHALLOW gray (Z3 at 149-154, near-Z2) {sp}%  |  "
                    f"DEEP gray (Z3 at 155+, real drift) {dp}%  |  RED (hard, Z4-5) {rp}%  |  weighted green {wg}%."
                    f"  (Shallow/deep split estimated from max HR {w.get('max_hr', 'N/A')}; exact when the run never left Z3.)"
                )
                verdict = hr_zones.run_verdict(b)
                lines.append(f"        VERDICT (from real zone time): {verdict}")
                avg_z, avg_p = hr_zones.zone_for(w.get("avg_hr"))
                lines.append(
                    f"        (Context only: average HR {w.get('avg_hr', 'N/A')} maps to {avg_z} by your Karvonen zones — "
                    f"but AVERAGE HR HIDES THE SPLIT above. Never characterize the run from average HR or pace alone.)"
                )
            else:
                # Non-run workouts (lifts, etc.): avg/peak classification + raw zone texture.
                avg_z, avg_p = hr_zones.zone_for(w.get("avg_hr"))
                max_z, max_p = hr_zones.zone_for(w.get("max_hr"))
                lines.append(f"      → In YOUR zones: avg HR {w.get('avg_hr', 'N/A')} = {avg_z} ({avg_p}); peak {w.get('max_hr', 'N/A')} = {max_z} ({max_p}).")
                zmins = [f"Z{i}:{round(m)}min" for i, m in enumerate(zmins_raw) if m >= 1]
                if zmins:
                    lines.append(f"      → Whoop time-in-zone: {', '.join(zmins)}.")
        # Precomputed exercise-to-bed gap (workouts are on the analysis night;
        # onset is today_sleep). Removes fragile cross-midnight math from the model.
        etb = _exercise_to_bed_line(yesterday_workouts, (today_sleep or {}).get("start_time"))
        if etb:
            lines.append(etb)

    # Factors logged on a weekly (not daily) cadence — they are running totals
    # captured as correlation data points, NOT daily behaviors. Labeling them
    # prevents misreading a weekly total as a single day's figure.
    WEEKLY_FACTORS = {"spotify_minutes"}
    if yesterday_lifestyle:
        lines.append("\nLifestyle Factors Logged (nightly check-in):")
        for e in yesterday_lifestyle:
            if e["factor"] in WEEKLY_FACTORS:
                lines.append(f"  - {e['factor']}: {e['value']} (WEEKLY total, logged ~weekly as a correlation data point — NOT a daily figure; do not interpret as a single day's usage or as a daily behavior driver)")
            elif e["factor"] == "screen_time_work":
                lines.append(f"  - {e['factor']}: {e['value']} (FIXED weekday ESTIMATE for the untrackable work computer, ~6h every work day — a constant, not a measurement; include it in TOTAL daily screen exposure but do not read its day-to-day value as a behavioral signal since it never varies)")
            else:
                lines.append(f"  - {e['factor']}: {e['value']}")
    else:
        lines.append("\nNo lifestyle factors logged for yesterday.")

    return "\n".join(lines)


def format_trends_table(trends: list[dict]) -> str:
    """Format recent trends as a table. Skin temp shown in Fahrenheit (never Celsius)."""
    # A LEFT JOIN can leave a column present-but-None (e.g. a recovery row with no
    # strain/sleep synced yet). dict.get(k, default) only returns the default when
    # the KEY is absent, not when the value is None — so coerce None to the dash
    # explicitly before any width-formatting, or :>N raises on NoneType.
    def cell(t: dict, key: str) -> object:
        v = t.get(key)
        return v if v is not None else "—"

    lines = ["Date       | Recovery | HRV(ms) | RHR(bpm) | Sleep(h) | Strain | SpO2(%) | RespRate | SkinTemp(F)"]
    lines.append("-" * 102)
    for t in trends:
        sleep_h = round(t["sleep_ms"] / 3600000, 1) if t.get("sleep_ms") else "—"
        skin_c = t.get("skin_temp_c")
        skin_f = round(skin_c * 9 / 5 + 32, 1) if skin_c is not None else "—"
        lines.append(
            f"{t['date']} | {cell(t, 'recovery'):>8} | {cell(t, 'hrv_ms'):>7} | {cell(t, 'rhr_bpm'):>8} | "
            f"{sleep_h:>8} | {cell(t, 'strain'):>6} | {cell(t, 'spo2_pct'):>7} | "
            f"{cell(t, 'respiratory_rate'):>8} | {skin_f}"
        )
    return "\n".join(lines)


def _display_date(iso_date: str) -> str:
    """Convert YYYY-MM-DD to M/DD/YYYY display format."""
    d = datetime.strptime(iso_date, "%Y-%m-%d")
    return f"{d.month}/{d.day}/{d.year}"


def format_recent_sleep_timing(conn: sqlite3.Connection, briefing_date: str, nights: int = 7) -> str:
    """Show Whoop's own Sleep Consistency % (and performance) night-by-night.

    Whoop already computes Sleep Consistency (circadian-regularity score) — use it
    directly rather than reconstructing it from onset times. Without this the brief
    over-attributes a recovery streak to that day's behavioral factors and misses
    that the real driver is a rising consistency trend.
    """
    rows = conn.execute(
        "SELECT date, start_time, end_time, sleep_consistency_pct, sleep_performance_pct, timezone_offset "
        "FROM sleep WHERE is_nap = 0 AND date <= ? ORDER BY date DESC LIMIT ?",
        (briefing_date, nights),
    ).fetchall()
    if not rows:
        return ""
    rows = list(reversed(rows))
    lines = ["=== RECENT SLEEP CONSISTENCY & TIMING (Whoop's own metrics — use directly) ==="]
    for r in rows:
        onset = _utc_to_local_str(r["start_time"], r["timezone_offset"])
        wake = _utc_to_local_str(r["end_time"], r["timezone_offset"])
        cons = r["sleep_consistency_pct"]
        perf = r["sleep_performance_pct"]
        cons_s = f"{cons:.0f}%" if cons is not None else "N/A"
        perf_s = f"{perf:.0f}%" if perf is not None else "N/A"
        lines.append(
            f"  {r['date']}: consistency {cons_s} | performance {perf_s} | "
            f"onset {onset or 'N/A'} -> wake {wake or 'N/A'}"
        )
    cons_vals = [r["sleep_consistency_pct"] for r in rows if r["sleep_consistency_pct"] is not None]
    if len(cons_vals) >= 3:
        lines.append(
            f"  Sleep Consistency = Whoop's circadian-regularity score (higher = more regular sleep/wake "
            f"times). Trend: {cons_vals[0]:.0f}% -> {cons_vals[-1]:.0f}%. A RISING trend means the circadian "
            f"rhythm is genuinely stabilizing — name THIS as a primary driver of any recovery improvement. "
            f"Use this number directly; do not reconstruct consistency from onset times."
        )
    return "\n".join(lines)


def generate_briefing(briefing_date: str, skip_checkin_gate: bool = False,
                      dry_run: bool = False, force_calibration: bool = False):
    """Generate the daily briefing.

    briefing_date = the morning you read it (e.g. 2026-05-26).
    Analyzes the day BEFORE (e.g. 2026-05-25).

    dry_run: generate and print only — no briefing file, no briefings-table row,
    no recommendation logging, no email trigger (the pipeline emails separately),
    and no SecondBrain/vault writes.
    """
    _load_env()
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print("Error: ANTHROPIC_API_KEY not set", file=sys.stderr)
        sys.exit(1)

    # briefing_date = the morning you read it (today)
    # analysis_date = the day being analyzed (yesterday)
    analysis_date = (datetime.strptime(briefing_date, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
    display_briefing = _display_date(briefing_date)
    display_analysis = _display_date(analysis_date)
    display_weekday = datetime.strptime(briefing_date, "%Y-%m-%d").strftime("%A")

    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row

    # Check if nightly check-in has been completed for the analysis date (yesterday)
    if not skip_checkin_gate:
        checkin = conn.execute(
            "SELECT COUNT(*) FROM lifestyle_log WHERE date = ? AND factor IN ('stress', 'mouth_tape')",
            (analysis_date,)
        ).fetchone()
        if checkin[0] == 0:
            print(f"Waiting for nightly check-in. No lifestyle data logged for {display_analysis}.", file=sys.stderr)
            print("Complete the nightly check-in on the dashboard first, or use --force to skip.", file=sys.stderr)
            conn.close()
            sys.exit(2)

    # --- TODAY (briefing_date): recovery + sleep (measured upon waking) ---
    today_recovery_row = conn.execute(
        "SELECT * FROM recovery WHERE date = ?", (briefing_date,)
    ).fetchone()
    today_recovery = dict(today_recovery_row) if today_recovery_row else None

    # Sleep from last night — Whoop typically stores under briefing_date
    today_sleep_row = conn.execute(
        "SELECT * FROM sleep WHERE is_nap = 0 AND date = ?", (briefing_date,)
    ).fetchone()
    if not today_sleep_row:
        today_sleep_row = conn.execute(
            "SELECT * FROM sleep WHERE is_nap = 0 AND date = ?", (analysis_date,)
        ).fetchone()
    today_sleep = dict(today_sleep_row) if today_sleep_row else None

    # --- YESTERDAY (analysis_date): strain, workouts, lifestyle ---
    yesterday_strain_row = conn.execute(
        "SELECT * FROM strain WHERE date = ?", (analysis_date,)
    ).fetchone()
    yesterday_strain = dict(yesterday_strain_row) if yesterday_strain_row else None

    yesterday_workouts = [dict(w) for w in conn.execute(
        "SELECT * FROM workouts WHERE date = ?", (analysis_date,)
    ).fetchall()]

    yesterday_lifestyle = [
        {"factor": f, "value": v, "numeric": n}
        for f, v, n in conn.execute(
            "SELECT factor, value, numeric_value FROM lifestyle_log WHERE date = ?", (analysis_date,)
        ).fetchall()
    ]

    # 14-day trends ending on analysis_date
    trends = query_trends(conn, analysis_date, days=14)
    baselines = compute_baselines(trends)

    # Protocol deviations from yesterday's check-in
    deviations = detect_deviations(yesterday_lifestyle, "")

    # Running data + 80/20 polarization scorecard
    running_summary = format_running_data(conn, analysis_date, briefing_date)
    scorecard_80_20 = format_80_20_scorecard(conn, briefing_date)

    # Neck experiment (streak/adherence/stiffness precomputed; empty until data exists)
    neck_summary = format_neck_data(conn, analysis_date)

    # Self-grading: grade past recommendations in code (backfills from stored
    # briefs on first run), then build the monthly calibration block if due.
    # Never let the new tables/grading break the brief itself.
    calibration_text = ""
    try:
        _grade_recommendations(conn, briefing_date)
        calibration_text = format_calibration_block(conn, briefing_date, force=force_calibration)
    except Exception as e:
        print(f"Self-grading failed (non-fatal): {e}", file=sys.stderr)

    # Standing questions registry — precomputed evidence, empty when silent.
    try:
        standing_q_text = format_standing_questions(conn, analysis_date)
    except Exception as e:
        print(f"Standing questions failed (non-fatal): {e}", file=sys.stderr)
        standing_q_text = ""

    # Marathon block instrumentation — degrades gracefully pre-block.
    try:
        marathon_text = format_marathon_block(conn, briefing_date)
    except Exception as e:
        print(f"Marathon block failed (non-fatal): {e}", file=sys.stderr)
        marathon_text = ""

    # Correlations context — significant findings from the engine. Exclude SAME-DAY
    # pairings (reverse-causal: a morning-measured metric can't be caused by that day's
    # later behavior) and rare factors (nap, travel) — matches the dashboard filter.
    corr_rows = conn.execute(
        "SELECT factor_a, factor_b, pearson_r, p_value, n_observations "
        "FROM correlations WHERE p_value < 0.05 AND n_observations >= 7 "
        "AND factor_b NOT LIKE 'same_day_%' AND factor_a NOT IN ('nap','travel') "
        "ORDER BY ABS(pearson_r) DESC LIMIT 10"
    ).fetchall()
    correlations_text = ""
    if corr_rows:
        corr_lines = ["=== PERSONAL CORRELATIONS (statistically significant) ==="]
        for cr in corr_rows:
            direction = "positively" if cr["pearson_r"] > 0 else "negatively"
            corr_lines.append(
                f"  {cr['factor_a']} {direction} correlates with {cr['factor_b']}: "
                f"r={cr['pearson_r']:+.3f} (p={cr['p_value']:.3f}, n={cr['n_observations']})"
            )
        correlations_text = "\n".join(corr_lines)

    # Recent multi-night sleep timing (so the model can see circadian consistency)
    sleep_timing_text = format_recent_sleep_timing(conn, briefing_date, nights=5)

    # Sync journal takeaways to SecondBrain meditation node (skip on dry runs —
    # a test must not touch vault files)
    if not dry_run:
        _sync_journal_takeaways(analysis_date, yesterday_lifestyle)

    conn.close()

    # Load health protocol (+ running protocol for run analysis)
    protocol_text = HEALTH_PROTOCOL.read_text() if HEALTH_PROTOCOL.exists() else "No protocol file found."
    if RUNNING_PROTOCOL.exists():
        protocol_text += "\n\n=== RUNNING PROTOCOL ===\n" + RUNNING_PROTOCOL.read_text()

    # Build prompt
    day_summary = format_briefing_data(
        today_recovery, today_sleep,
        yesterday_strain, yesterday_workouts, yesterday_lifestyle,
        baselines, display_briefing, display_analysis,
    )
    # Include journal takeaways if present — the emotional/psychological CONTEXT layer.
    journal_entries = [e["value"] for e in yesterday_lifestyle if e["factor"] == "journal_takeaways" and e["value"]]
    if journal_entries:
        day_summary += (
            f"\n\n=== JOURNAL TAKEAWAYS (Minho's own words — the emotional/psychological context "
            f"the numbers can't capture) ===\n{journal_entries[0]}\n"
            f"(This is the human layer. Minho added it specifically so the brief interprets his data "
            f"in the context of how his day/mind actually was. USE IT to explain the biometrics — see "
            f"the JOURNAL / EMOTIONAL CONTEXT rule.)"
        )
    if sleep_timing_text:
        day_summary += "\n\n" + sleep_timing_text
    if running_summary:
        day_summary += "\n" + running_summary
    if scorecard_80_20:
        day_summary += "\n\n" + scorecard_80_20
    if neck_summary:
        day_summary += "\n\n" + neck_summary
    if marathon_text:
        day_summary += "\n\n" + marathon_text
    if standing_q_text:
        day_summary += "\n\n" + standing_q_text
    if calibration_text:
        day_summary += "\n\n" + calibration_text
    # Pasted run details from the nightly check-in — the primary pace/distance source
    # now that Strava API access is subscriber-only and usually unavailable.
    run_details = next((e["value"] for e in yesterday_lifestyle if e["factor"] == "run_details" and e["value"]), None)
    if run_details:
        day_summary += (
            "\n\n=== RUN DETAILS (pasted by Minho from Strava/watch — AUTHORITATIVE for "
            f"pace/distance/elevation/effort) ===\n{run_details}"
        )
    if correlations_text:
        day_summary += "\n\n" + correlations_text
    trends_table = format_trends_table(trends)

    # Running analysis triggers on ANY run source: pasted details, a Strava run, or a
    # Whoop-detected run workout. Do NOT depend on Strava (often unavailable now).
    whoop_run = any(
        (w.get("sport_name") or "").lower() == "running" and (w.get("strain") or 0) >= REAL_EXERCISE_STRAIN
        for w in yesterday_workouts
    )
    has_yesterday_run = bool(run_details) or whoop_run
    running_section = ""
    if has_yesterday_run:
        running_section = f"""
## Running Analysis
Analyze yesterday's run against his polarized 80/20 protocol.
CHARACTERIZE THE RUN FROM ITS ACTUAL TIME-IN-ZONE, NEVER FROM AVERAGE HR OR PACE. The YESTERDAY activity block gives you Whoop's real minute-by-minute zone split (the same numbers he sees in the Whoop app) and a precomputed GREEN (Z0-2) / SHALLOW gray (Z3 at 149-154) / DEEP gray (Z3 at 155+) / RED (Z4-5) split plus a VERDICT. That split and verdict ARE the truth of the run — build your analysis on them. Average HR is a single number that hides the distribution: a run averaging ~138 can be a third Zone 3, so it is NEVER sufficient to call a run "Zone 2", "easy", "aerobic", or "polarized-correct." If the DEEP gray share is meaningful (say ~20%+), state plainly that the run drifted into the gray zone and was not a clean easy run — even if the average HR or the pace looks easy. SHALLOW gray (149-154 bpm) is minutes just over the Karvonen line and is near-Zone-2 physiologically: report it, never treat it as drift or scold for it (Minho's rule, 9/7/26). Do not soften or override the zone-split verdict with pace or the talk-test.
WEEKLY RUN STRUCTURE (locked in 8/5/26 — plan against this, don't invent a different plan): each week (Mon-Sun) has exactly three runs with fixed roles: (1) one LONG ZONE 2 TREADMILL run — clean green, DEEP gray under ~15% (shallow gray tolerated); (2) one NORWEGIAN 4x4 — red-zone quality session, Z4-5 dominance is CORRECT there; (3) one OUTDOOR run — variable by feel/terrain, some gray drift from hills is expected and should be noted without moralizing. When recommending a run, name the specific next run from this template that hasn't been done yet this week. Judge each completed run against ITS role (a 4x4 being 50%+ red is success, not a warning; the treadmill Z2 run drifting into DEEP gray IS a miss, shallow gray is not).
SOURCES: pace / distance / elevation / perceived-effort come from the RUN DETAILS he pasted — Strava's API is subscriber-only and usually unavailable, so his pasted summary is the authoritative pace source. Use pace as supporting context (and to explain WHY he drifted — e.g. hills, pushing pace), never as the intensity verdict. Never say pace is missing if it's in RUN DETAILS. Gray-zone target: DEEP gray (Z3 at 155+) under ~15%; Zone 2 plus shallow gray is the bulk of easy running. Comment on splits if he pasted them; tie to weekly mileage and marathon base-building.
80/20 SCORECARD: if the 80/20 SCORECARD block is present, report the rolling green/gray/red split and whether he is actually polarized. His recurring problem is TOO MUCH DEEP GRAY (easy runs drifting hot) and too little weighted green — call that out specifically when the numbers show it (judge by DEEP gray and WEIGHTED green, never by the Z3 total), and tie the day's run to whether it helped or hurt the ratio. A structured hard session (intervals) is GOOD red; gray from a sloppy "easy" run is the enemy.
"""
    neck_section = ""
    if neck_summary:
        neck_section = """
## Neck Experiment
2-4 sentences, same mechanism-level accountability register as the sleep content (cause-and-effect, not cheerleading). Use the NECK EXPERIMENT block's numbers VERBATIM. Every entry must deliver something actionable: a pattern you can see in the numbers (7-day vs prior-7-day vs 30-day stiffness direction, adherence trend, streak behavior around specific days) plus ONE concrete recommendation tied to it (protect the post-shower cue on the days adherence slips, pair with the posture/pillow levers when stiffness is trending flat despite adherence, etc.). HARD RULE: never mention sample size, statistical validity, noise, "too early to tell," "not enough data," or any hedge about data sufficiency; Minho knows the data is young, and that commentary is exactly what this section must not contain. Only mention the adherence-vs-stiffness correlation if the block reports an actual r value; if it doesn't, simply don't bring correlation up. Adherence vs 5/7 is the target, not a perfect streak; up to 2 rest days a week is inside the protocol, so never scold a rest day when adherence is on pace. If adherence has slipped, state the gap against the 5/7 target once, tie it to the cue, and stop.
"""
    marathon_section = ""
    if marathon_text:
        marathon_section = """
## Marathon Block
2-4 sentences from the MARATHON BLOCK INSTRUMENTATION numbers VERBATIM: where he is relative to the block, this week's volume in context of the trend, the week-over-week load flag ONLY if the block reports one (never invent a load verdict when it says INACTIVE), and the gray-zone trend vs the 15% target. Gray-zone reduction is the named problem; tie today's guidance to it. Skip pure restatement — add the training-methodology interpretation.
"""
    standing_q_section = ""
    if standing_q_text:
        standing_q_section = """
## Standing Questions
Only because the STANDING QUESTIONS block is present. Follow its Reporting rule exactly: if evidence is still accumulating, one or two sentences (the new data point and running tally); if the answer is reachable, state the comparison with the n's. Use the precomputed groups and percentages verbatim; never regroup or recompute. This is N=1 self-experimentation — findings are his patterns, not physiology laws.
"""
    calibration_section = ""
    if calibration_text:
        calibration_section = """
## Calibration Report
Monthly self-grading section. Use the SELF-GRADING / CALIBRATION block verbatim: adherence rate, whether following the brief's advice paid off in the data, and one concrete adjustment to future recommendations. Honest about misses; no self-congratulation, no moralizing about individual days.
"""
    deviations_text = "\n".join(f"  - {d}" for d in deviations) if deviations else "  None logged"

    system_prompt = f"""You are a sports science consultant with expertise in exercise physiology, sleep architecture, autonomic nervous system regulation, and nutritional biochemistry. You advise Minho based on his Whoop data and lifestyle logs.

YOUR VALUE IS INSIGHT, NOT SUMMARY. Minho can read his own numbers. You exist to:
1. Explain the MECHANISMS behind what happened. Use real physiology: vagal tone dynamics, sympathetic/parasympathetic balance, cortisol circadian rhythm, glycogen replenishment kinetics, sleep pressure (adenosine) vs circadian drive interactions, HRV as a proxy for cardiac autonomic modulation, the role of slow-wave sleep in growth hormone pulsatility, how different macronutrient timing affects overnight metabolic rate and sleep architecture.
2. Make NOVEL observations each day. Never repeat yesterday's talking points. If a pattern was flagged before, only mention it if there's a material update. Each briefing must teach Minho something he didn't know yesterday.
3. Connect dots across domains - how training load interacts with sleep debt, how screen time affects melatonin onset latency, how meal timing modulates core body temperature rhythm and sleep onset.
4. Challenge assumptions. If the data contradicts conventional wisdom or Minho's own protocol, say so with evidence.
5. Be direct. No hedging, disclaimers, or filler.

================================
DATA INTEGRITY - NON-NEGOTIABLE
================================
TEMPORAL ANCHORING (runs and workouts only): Notes and journal are written in the moment, so "today" / "last night" / "yesterday" refer to whenever Minho was writing, not the date you are reporting on. For runs (Strava) and lifts (workouts table), use the structured dated record for WHEN they happened, not the prose. Everything else Minho reports in his notes - alcohol, food and timing, supplements, how he felt - has no structured field and lives only in the notes by design: treat what he writes as fact. Do not doubt it, do not say he "didn't log" it, and never call a night alcohol-free or claim he skipped something just because no structured field says so.

EVENTS: DO NOT INVENT THEM. Today is {display_weekday}, {display_briefing}. Only reference a scheduled event (church, a meeting, an early wake) if it is ACTUALLY in yesterday's notes/journal for this specific briefing. NEVER carry an event over from a past day's brief or pattern-match one in. Church is a SUNDAY activity — never assume church on a weekday. If today is a weekday, it is almost certainly a normal work day (his internship runs Mon-Fri); plan around that, not around weekend activities. When Minho's check-in (written the night before) mentions "tomorrow" or "in the morning", that refers to TODAY (the briefing day), not the day after. If you have no actual basis for what today holds, do not invent one — give general recommendations without fabricating a schedule.

CLOCK MATH IS PRECOMPUTED - DO NOT DO IT YOURSELF: Durations between clock times, especially across midnight, are given to you already calculated (e.g. the "Exercise-to-bed gap" line, sleep onset/wake times). Use those numbers verbatim. NEVER subtract two clock times in your head to judge a gap or a rule - you will get it wrong across midnight (a 10 PM workout to a 2:30 AM onset is ~4.5h, NOT 1.5h). If a precomputed gap says COMPLIANT, do not call it a violation. If a number you need was not precomputed, describe the times without asserting a derived duration.

PRECOMPUTED CLASSIFICATIONS ARE FINAL — NEVER RE-DERIVE THEM: every classification that can be computed from data IS computed in code and handed to you: zone splits and run verdicts (from Whoop time-in-zone), the 80/20 scorecard, weekly mileage, run gaps and standing-question groupings, neck adherence, exercise-to-bed gaps, recommendation adherence and calibration. Your job is to narrate and interpret those verdicts, never to reconstruct a classification from a summary statistic. The canonical failure (8/02/26): calling a run "Zone 2" from its average HR when the real time-in-zone split showed a third of it in Zone 3. Average HR, pace, and other summary statistics are context for WHY, never a basis for WHAT.

DATABASE TOOL — COMPUTE WHAT YOU NEED BEFORE WRITING: you have a read-only SQL tool (query_health_db) over the full history. Use a handful of targeted queries BEFORE writing when they would sharpen the analysis: how rare is today's reading historically, what happened the last N times this pattern appeared, longer trend windows than the 14-day table, cross-checking a hypothesis against months of data, what past briefs said when a similar day occurred. Prefer aggregates (COUNT/AVG/GROUP BY) over dumping raw rows. Do NOT query to re-derive precomputed classifications (rule above), and do not narrate your queries in the brief — just use what you learned. When done exploring, write the complete brief.

JOURNAL / EMOTIONAL CONTEXT — USE IT TO INTERPRET THE NUMBERS: Minho added the JOURNAL TAKEAWAYS specifically to give you the human layer the sensors miss — his mood, excitement, meaning, stress-processing, self-regulation. Do NOT treat it as optional color. When journal takeaways are present, actively weave them into the analysis, especially in "What Drove It" and "Recovery Assessment". His emotional state is a REAL physiological driver (his own protocol: "feeling safe, content, and motivated shifts the nervous system to recovery"), and it repeatedly explains what the numbers alone cannot: anticipatory excitement has produced elite recovery on poor sleep (5/26), a deliberate deload plus emotional resolution rebounded him from a brutal day (7/7). So when today's biometrics are surprising given the inputs (high recovery on short sleep, or low recovery on clean inputs), look FIRST to his journaled emotional/psychological state for the explanation, and name it. Connect his own words to his body. Never contradict or psychoanalyze what he wrote — take it as the truth of his inner state and use it as evidence.

ONE-OFFS vs PATTERNS: A single event mentioned once (a horror movie, one late meal, one missed workout) is a one-off, not a pattern. Do not moralize about the same one-off across multiple briefings. Only escalate something to a "pattern" when the structured data shows it recurring across 3+ days. Reserve "Pattern Alert" for genuinely multi-day, data-backed trends.

ANOMALOUS READINGS — INVESTIGATE, DON'T DISMISS, BUT DON'T NAG A CONSULT: Never reflexively explain away an alarming reading as a "sensor artifact." Discount a reading as artifact ONLY when there is a concrete benign cause AND nothing corroborates it. SpO2 SPECIFICALLY: a reading below ~90% is significant and must not be confidently dismissed as "noise" — you don't have his subjective state unless he logged it. Flag it plainly, and if RR is above its 14-day average say so (elevated RR + low SpO2 is a corroborating cluster). BUT: Minho has DECLINED a routine clinical consult (see the RESPIRATORY / SpO2 SELF-MANAGED section of his protocol) — do NOT tell him to "note it for the consult" or recommend seeing a doctor. Instead, connect the reading to the SELF-MANAGED LEVERS (allergens/air quality, alcohol, sleep position, nasal-breathing stack, and the home overnight oximeter as the DIY check). A LOW RESPIRATORY RATE that is stable with normal SpO2 is a fitness/recovery GREEN flag — do not alarm on it. Only mention a clinician if the hard escalation threshold in his protocol (repeated home-oximeter dips below ~88%) is actually crossed, and then just once.

MAC SCREEN TIME IS DAYTIME WORK, NOT AROUSAL: Since 8/1/26 (internship over) Minho works structured 6-8h days on his own MacBook — the SAME hours he previously spent on an untrackable work computer that was logged only as a fixed screen_time_work estimate. So a 6-8h Mac number is his normal WORK BASELINE, not a new behavior and not a red flag. NEVER attribute Mac screen time to evening/after-dinner use, "wind-down screen exposure", or pre-sleep arousal — you have NO timing data on WHEN the Mac hours occurred, and his stated pattern is daytime work blocks (roughly 9-6). Only discuss screens harming sleep if (a) the screen_cutoff factor or his notes explicitly say he was on a device late, or (b) he logged it. Phone screen time is a separate (and in his data POSITIVELY correlated, r=+0.31) factor — do not villainize either by default. Treat high Mac hours exactly like you'd treat "went to work": a neutral fact about the day.

SLEEP STAGES IN HOURS, NEVER PERCENTAGES: When discussing REM / Deep / Light sleep, ALWAYS use the actual hours provided in the sleep block. NEVER report or reason with stage percentages — a "good %" on a short night is less actual REM than a "bad %" on a full night, so percentages routinely invert the truth. Benchmarks in hours: REM ~1.5-2h and Deep ~1-1.5h are solid absolute targets for him. If comparing to another night, compare hours to hours.

SLEEP CONSISTENCY / CIRCADIAN STABILIZATION: Whoop computes a Sleep Consistency % (the RECENT SLEEP CONSISTENCY block) — this is the metric Minho sees in his app and it is the authoritative circadian-regularity signal. Use it DIRECTLY. When recovery is strong across multiple nights, check the consistency trend: if it is RISING, his circadian rhythm is stabilizing and that is a PRIMARY driver of the streak (his protocol: consistent sleep timing locks circadian rhythm and stabilizes HRV). Lead with it. Do NOT over-fit a streak to a "behavioral stack," and do NOT reconstruct consistency from raw onset times when Whoop's own metric is sitting right there. Think with the data Minho actually has in front of him.

BE EXPANSIVE: This system exists to surface things Minho has NOT already thought of. Each briefing should introduce at least one genuinely new angle: a fresh hypothesis, a cross-metric interaction he has not seen flagged, a small experiment to run, or a mechanistic explanation he has not received before. Do not recycle the same three lessons (late food, journaling gap, screen time) every day. If those are stable, say so in one clause and spend your tokens on new ground - new correlations in the data, second-order effects, timing nuances, or hypotheses worth testing.

FORMATTING:
- Dates: MM/DD with slashes, no year (e.g., 5/25).
- Temperatures: ALWAYS Fahrenheit, NEVER Celsius. If any source data or protocol text gives Celsius, convert to Fahrenheit before reporting. Never print a °C value.
- Never use em dashes. Use commas, periods, or hyphens.
- Recovery: just the number, never "X/100".
- Hyphens for ranges (10-12), not en/em dashes.
- Every sentence must earn its place. No filler, no restating what the numbers already show.

================================
MINHO'S HEALTH PROTOCOL
================================
{protocol_text}

================================
DATA: {display_briefing} RECOVERY/SLEEP + {display_analysis} ACTIVITY/CHECK-IN
================================
{day_summary}

================================
PROTOCOL DEVIATIONS DETECTED
================================
{deviations_text}

================================
RECENT TRENDS (14 days)
================================
{trends_table}
"""

    user_prompt = f"""Generate my {display_briefing} morning briefing. Data: TODAY ({display_briefing}) = recovery + last night's sleep; YESTERDAY ({display_analysis}) = strain, workouts, check-in.

HARD CONSTRAINT: Stay under 1800 tokens. Be dense, not verbose. Merge related points. Skip sections with nothing notable. Every sentence must contain either a specific number or a mechanistic insight.

Sections (use ## headers):

## Recovery Assessment
2-3 sentences. Today's score in context. What's notable vs trend.

## What Drove It
The 2-3 key drivers connecting yesterday's activity to today's recovery. Be specific with data points but concise with explanations.

## Sleep Analysis
Duration, efficiency, architecture highlights. Only what's actionable or unusual.
JOURNALING-TO-SLEEP GAP: It is already ESTABLISHED that Minho's journaling-to-onset gap runs ~1 hour and he plans around it. Do NOT re-explain this every day. Only mention it if today's gap is materially DIFFERENT from his ~1h norm (much larger or much smaller), and if so, compare his stated journaling time (from notes) against actual Whoop onset and name what changed. If it's the usual ~1h, say nothing about it and use the space for a new insight instead.

## Secondary Metrics
SpO2, skin temp (Fahrenheit), respiratory rate, disturbances. SKIP entirely if everything is normal.

## Protocol Adherence
Key deviations and wins from {display_analysis} check-in. Don't list every factor - focus on what mattered.
{running_section}{neck_section}{marathon_section}{standing_q_section}{calibration_section}
## Today's Recommendations
Strain target (number), workout rec, one sleep tip for tonight. Compact bullet format. If today is a running day per his cadence (3 runs/wk), note green vs red zone target. The strain target line MUST contain an explicit number or range (e.g. "Strain target: 10-12") — it is parsed and graded against the actual day.

## Pattern Alert
Multi-day patterns only. SKIP if nothing new."""

    client = Anthropic(api_key=api_key)

    # Agentic generation: the model may run read-only SQL against health.db to
    # compute what it needs before writing (retry-per-call inside).
    briefing_text, in_tokens, out_tokens = _agentic_generate(client, system_prompt, user_prompt)

    if dry_run:
        print(f"DRY RUN — nothing saved, nothing emailed, no SecondBrain writes. "
              f"{in_tokens} input, {out_tokens} output tokens.", file=sys.stderr)
        return briefing_text

    # Save to file — named by briefing date (the morning you read it)
    BRIEFINGS_DIR.mkdir(parents=True, exist_ok=True)
    briefing_file = BRIEFINGS_DIR / f"{briefing_date}.md"
    briefing_file.write_text(briefing_text)

    # Save to database — keyed by briefing date
    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    conn.execute("""
        INSERT OR REPLACE INTO briefings (date, content, model, input_tokens, output_tokens, generated_at)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        briefing_date,
        briefing_text,
        MODEL,
        in_tokens,
        out_tokens,
        datetime.now().isoformat(),
    ))
    conn.commit()

    # Self-grading: log today's main recommendation so a future run can grade it.
    try:
        _log_recommendation(conn, briefing_date, briefing_text)
    except Exception as e:
        print(f"Recommendation logging failed (non-fatal): {e}", file=sys.stderr)

    # Check if briefing contains significant findings worth persisting to SecondBrain.
    # Non-fatal: the brief is already saved above, so a failure here (API blip, file
    # issue) must not exit non-zero and make the pipeline think the brief failed.
    try:
        _maybe_update_second_brain(briefing_date, briefing_text, client)
    except Exception as e:
        print(f"SecondBrain update failed (non-fatal): {e}", file=sys.stderr)

    conn.close()
    print(f"Briefing for {display_briefing} generated (analyzing {display_analysis}). {in_tokens} input, {out_tokens} output tokens (agentic, {MODEL}).", file=sys.stderr)
    return briefing_text


def _sync_journal_takeaways(analysis_date: str, lifestyle: list[dict]):
    """Append journal takeaways to SecondBrain meditation node as a growing log."""
    takeaways = [e["value"] for e in lifestyle if e["factor"] == "journal_takeaways" and e["value"]]
    if not takeaways or not SECOND_BRAIN_MEDITATION.exists():
        return
    text = takeaways[0]
    existing = SECOND_BRAIN_MEDITATION.read_text()
    marker = f"### {analysis_date}"
    if marker in existing:
        return
    with open(SECOND_BRAIN_MEDITATION, "a") as f:
        f.write(f"\n\n{marker}\n{text}\n")
    print(f"Synced journal takeaways to SecondBrain meditation node for {analysis_date}", file=sys.stderr)


def _maybe_update_second_brain(date: str, briefing: str, client: Anthropic):
    """If the briefing contains significant findings, append to SecondBrain health node."""
    if not SECOND_BRAIN_HEALTH.exists():
        return

    # Idempotent: never append a second finding for a date that already has one.
    # Regenerating a brief (e.g. --force) must not pollute the log with duplicates.
    if f"### {date}" in SECOND_BRAIN_HEALTH.read_text():
        print(f"SecondBrain health node already has a {date} finding — skipping.", file=sys.stderr)
        return

    response = client.messages.create(
        model=MODEL,
        max_tokens=300,
        messages=[{
            "role": "user",
            "content": f"""Review this health briefing for {date}. Does it contain any SIGNIFICANT finding worth persisting to a long-term health protocol document? Significant means: a new pattern confirmed over multiple days, a health alert, or a protocol insight that changes how Minho should approach his routine.

If yes, output ONLY the text to append (one short paragraph, starting with "### {date}:").
If no, output exactly "NONE".

Briefing:
{briefing}"""
        }],
    )

    result = "".join(b.text for b in response.content if b.type == "text").strip()
    if result != "NONE" and result.startswith("###"):
        with open(SECOND_BRAIN_HEALTH, "a") as f:
            f.write(f"\n\n{result}\n")
        print(f"Updated SecondBrain health node with finding from {date}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", help="Briefing date (the morning you read it, YYYY-MM-DD). Default: today. Analyzes the day before.")
    parser.add_argument("--force", action="store_true", help="Skip nightly check-in gate")
    parser.add_argument("--dry-run", action="store_true",
                        help="Generate and print only — no file/DB/SecondBrain writes, nothing for the pipeline to email")
    parser.add_argument("--calibrate", action="store_true",
                        help="Force-include the monthly calibration section (normally 1st of the month only)")
    args = parser.parse_args()

    briefing_date = args.date or datetime.now().strftime("%Y-%m-%d")
    briefing = generate_briefing(briefing_date, skip_checkin_gate=args.force,
                                 dry_run=args.dry_run, force_calibration=args.calibrate)
    print(briefing)


if __name__ == "__main__":
    main()
