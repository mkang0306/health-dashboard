#!/usr/bin/env python3
"""Generate the Sunday weekly review.

Computes week-over-week metrics, training load, lifestyle adherence, sleep
consistency, best/worst day, and streaks. Then calls Claude for a synthesis
plus one concrete focus for next week. Stores to DB and emails.

The review covers the just-completed week (Mon-Sun). Run on Sunday evening.

Usage:
  python scripts/weekly_review.py                  # most recent completed week
  python scripts/weekly_review.py --week-end 2026-05-24  # week ending this Sunday
  python scripts/weekly_review.py --force          # regenerate if exists
"""
from __future__ import annotations
import argparse
import json
import os
import sqlite3
import statistics
import sys
from datetime import datetime, timedelta
from pathlib import Path

from anthropic import Anthropic

# Reuse the SAME corrected run/gym logic as the daily brief + sheet sync, so the weekly
# review stays consistent (multi-source run counting, cardio-only ≠ gym day).
sys.path.insert(0, str(Path(__file__).resolve().parent))
from daily_briefing import _run_days, format_80_20_scorecard, REAL_EXERCISE_STRAIN
from sheet_sync import _is_gym_day

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "health.db"
HEALTH_PROTOCOL = Path.home() / "Documents" / "SecondBrain" / "wiki" / "self" / "health.md"
MODEL = "claude-sonnet-4-6"

RUN_TYPES = ("Run", "VirtualRun")
M_PER_MILE = 1609.34

# Lifestyle factors tracked for adherence (factor -> "good" values)
ADHERENCE = {
    "mouth_tape": lambda v: v.lower() in ("yes", "true", "1"),
    "meditation": lambda v: v.lower() in ("yes", "true", "1"),
    "journal": lambda v: v.lower() in ("yes", "true", "1"),
    "read": lambda v: v.lower() in ("yes", "true", "1"),
    "career_dev": lambda v: v.lower() in ("yes", "true", "1"),
}


def _load_env():
    env_file = ROOT / ".env.local"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def _week_bounds(week_end: str | None) -> tuple[str, str]:
    """Return (monday, sunday) for the target week.

    If week_end given, use that Sunday. Otherwise use the most recent
    completed Sunday (yesterday or earlier).
    """
    if week_end:
        sunday = datetime.strptime(week_end, "%Y-%m-%d")
    else:
        today = datetime.now()
        # Most recent Sunday strictly before today (last completed week)
        days_since_sunday = (today.weekday() + 1) % 7  # Mon=0..Sun=6 -> Sun=0
        sunday = today - timedelta(days=days_since_sunday or 7)
    monday = sunday - timedelta(days=6)
    return monday.strftime("%Y-%m-%d"), sunday.strftime("%Y-%m-%d")


def _avg(vals: list[float | None]) -> float | None:
    clean = [v for v in vals if v is not None]
    return round(sum(clean) / len(clean), 1) if clean else None


def _pct_change(this: float | None, last: float | None) -> float | None:
    if this is None or last is None or last == 0:
        return None
    return round((this - last) / abs(last) * 100, 1)


def _utc_to_local(iso: str | None) -> datetime | None:
    """Parse a UTC ISO timestamp and convert to local time."""
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso)
        # If it has no timezone info, assume UTC (Whoop stores UTC)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone()  # convert to local timezone
    except Exception:
        return None


def _bedtime_minutes(iso: str | None) -> float | None:
    """Minutes-from-noon-anchored bedtime in LOCAL time.
    e.g. 1am -> 780+60; 11pm -> 23*60. Anchored so bigger = later."""
    dt = _utc_to_local(iso)
    if not dt:
        return None
    mins = dt.hour * 60 + dt.minute
    # Anchor at noon: times after noon stay, before noon add 24h
    if dt.hour < 12:
        mins += 24 * 60
    return mins


def _waketime_minutes(iso: str | None) -> float | None:
    dt = _utc_to_local(iso)
    if not dt:
        return None
    return dt.hour * 60 + dt.minute


def _fmt_clock(minutes: float | None) -> str:
    if minutes is None:
        return "N/A"
    m = int(minutes) % (24 * 60)
    h = m // 60
    mm = m % 60
    ampm = "AM" if h < 12 else "PM"
    h12 = h % 12 or 12
    return f"{h12}:{mm:02d} {ampm}"


def compute_metrics(conn: sqlite3.Connection, monday: str, sunday: str) -> dict:
    """Compute all weekly stats."""
    prev_monday = (datetime.strptime(monday, "%Y-%m-%d") - timedelta(days=7)).strftime("%Y-%m-%d")
    prev_sunday = (datetime.strptime(sunday, "%Y-%m-%d") - timedelta(days=7)).strftime("%Y-%m-%d")

    def _recovery_avgs(start, end):
        rows = conn.execute(
            "SELECT score, hrv_ms, rhr_bpm, spo2_pct FROM recovery WHERE date >= ? AND date <= ?",
            (start, end),
        ).fetchall()
        return {
            "recovery": _avg([r["score"] for r in rows]),
            "hrv": _avg([r["hrv_ms"] for r in rows]),
            "rhr": _avg([r["rhr_bpm"] for r in rows]),
            "spo2": _avg([r["spo2_pct"] for r in rows]),
        }

    def _sleep_avgs(start, end):
        rows = conn.execute(
            "SELECT total_ms, awake_ms, sleep_efficiency FROM sleep WHERE is_nap = 0 AND date >= ? AND date <= ?",
            (start, end),
        ).fetchall()
        hours = []
        for r in rows:
            if r["total_ms"]:
                hours.append((r["total_ms"] - (r["awake_ms"] or 0)) / 3600000)
        return {
            "sleep_hours": round(sum(hours) / len(hours), 1) if hours else None,
            "sleep_efficiency": _avg([r["sleep_efficiency"] for r in rows]),
        }

    this_rec = _recovery_avgs(monday, sunday)
    last_rec = _recovery_avgs(prev_monday, prev_sunday)
    this_sleep = _sleep_avgs(monday, sunday)
    last_sleep = _sleep_avgs(prev_monday, prev_sunday)

    # Week-over-week table
    wow = {}
    for key, this_v, last_v in [
        ("recovery", this_rec["recovery"], last_rec["recovery"]),
        ("hrv", this_rec["hrv"], last_rec["hrv"]),
        ("rhr", this_rec["rhr"], last_rec["rhr"]),
        ("sleep_hours", this_sleep["sleep_hours"], last_sleep["sleep_hours"]),
        ("sleep_efficiency", this_sleep["sleep_efficiency"], last_sleep["sleep_efficiency"]),
    ]:
        wow[key] = {"this_week": this_v, "last_week": last_v, "pct_change": _pct_change(this_v, last_v)}

    # Training load
    strain_rows = conn.execute(
        "SELECT score FROM strain WHERE date >= ? AND date <= ?", (monday, sunday)
    ).fetchall()
    total_strain = round(sum((r["score"] or 0) for r in strain_rows), 1)
    avg_strain = _avg([r["score"] for r in strain_rows])

    # Only count GENUINE training sessions — exclude Whoop's low-strain "activity"/
    # "walking" auto-detections (same REAL_EXERCISE_STRAIN filter as the daily brief),
    # so the summary reflects real workouts, not ambient-movement noise.
    workout_rows = conn.execute(
        "SELECT sport_name, strain FROM workouts WHERE date >= ? AND date <= ?", (monday, sunday)
    ).fetchall()
    workout_types: dict[str, int] = {}
    for w in workout_rows:
        if (w["strain"] or 0) < REAL_EXERCISE_STRAIN:
            continue  # phantom auto-detection / casual walk, not a training session
        name = w["sport_name"] or "Unknown"
        workout_types[name] = workout_types.get(name, 0) + 1

    # Running: count distinct run-DAYS across ALL sources (Whoop runs + pasted Run
    # Details + Strava), deduped — same logic as the daily brief. Strava is dead now,
    # so the old Strava-only query returned 0 miles/0 runs (the bug being fixed here).
    run_days = _run_days(conn, monday, sunday)
    run_miles = round(sum(m for m in run_days.values() if m), 1)

    # Gym sessions = actual lifting days only (Push/Pull/Legs/Abs/Hybrid). A cardio/run-
    # only day is NOT a gym day — same rule enforced in the Google Sheet.
    gym_rows = conn.execute(
        "SELECT date, value FROM lifestyle_log WHERE factor = 'gym_type' AND date >= ? AND date <= ?",
        (monday, sunday),
    ).fetchall()
    gym_sessions = sum(1 for r in gym_rows if _is_gym_day(r["value"] or ""))

    training = {
        "total_strain": total_strain,
        "avg_strain": avg_strain,
        "run_miles": run_miles,
        "run_count": len(run_days),
        "gym_sessions": gym_sessions,
        "workout_types": workout_types,
        # 80/20 polarization scorecard (rolling 4 weeks ending Sunday) — same mechanism
        # as the daily brief so the weekly view tracks green/gray/red training balance.
        "scorecard_80_20": format_80_20_scorecard(conn, sunday),
    }

    # Lifestyle adherence
    adherence = {}
    for factor, test in ADHERENCE.items():
        rows = conn.execute(
            "SELECT value FROM lifestyle_log WHERE factor = ? AND date >= ? AND date <= ?",
            (factor, monday, sunday),
        ).fetchall()
        logged = len(rows)
        adhered = sum(1 for r in rows if r["value"] and test(r["value"]))
        adherence[factor] = {"adhered": adhered, "logged": logged}

    # Sleep consistency — lead with WHOOP'S NATIVE metric (sleep_consistency_pct), the
    # same signal the daily brief uses. Do NOT reconstruct it from bedtime variance; that
    # proxy is kept only as secondary color. Also pull sleep performance %.
    sleep_times = conn.execute(
        "SELECT start_time, end_time, sleep_consistency_pct, sleep_performance_pct "
        "FROM sleep WHERE is_nap = 0 AND date >= ? AND date <= ? ORDER BY date",
        (monday, sunday),
    ).fetchall()
    bedtimes = [_bedtime_minutes(r["start_time"]) for r in sleep_times]
    waketimes = [_waketime_minutes(r["end_time"]) for r in sleep_times]
    bedtimes = [b for b in bedtimes if b is not None]
    waketimes = [w for w in waketimes if w is not None]
    cons_vals = [r["sleep_consistency_pct"] for r in sleep_times if r["sleep_consistency_pct"] is not None]
    perf_vals = [r["sleep_performance_pct"] for r in sleep_times if r["sleep_performance_pct"] is not None]

    consistency = {
        # Whoop's own circadian-regularity score, averaged over the week (+ first->last trend)
        "whoop_consistency_avg": round(sum(cons_vals) / len(cons_vals)) if cons_vals else None,
        "whoop_consistency_trend": (f"{round(cons_vals[0])}% -> {round(cons_vals[-1])}%" if len(cons_vals) >= 2 else None),
        "whoop_performance_avg": round(sum(perf_vals) / len(perf_vals)) if perf_vals else None,
        "avg_bedtime": _fmt_clock(sum(bedtimes) / len(bedtimes)) if bedtimes else "N/A",
        "bedtime_stdev_min": round(statistics.stdev(bedtimes)) if len(bedtimes) > 1 else 0,
        "avg_waketime": _fmt_clock(sum(waketimes) / len(waketimes)) if waketimes else "N/A",
        "waketime_stdev_min": round(statistics.stdev(waketimes)) if len(waketimes) > 1 else 0,
        "nights": len(bedtimes),
    }

    # Best/worst day by recovery
    day_rows = conn.execute(
        "SELECT date, score FROM recovery WHERE date >= ? AND date <= ? AND score IS NOT NULL ORDER BY score DESC",
        (monday, sunday),
    ).fetchall()
    best_worst = {}
    if day_rows:
        best_worst["best"] = {"date": day_rows[0]["date"], "recovery": day_rows[0]["score"]}
        best_worst["worst"] = {"date": day_rows[-1]["date"], "recovery": day_rows[-1]["score"]}

    # Streaks (running + mouth tape), counting back from sunday
    streaks = {
        "running_days_this_week": len(run_days),  # distinct run-days, all sources (see above)
        "mouth_tape_streak": _trailing_streak(conn, "mouth_tape", sunday),
    }

    return {
        "week_over_week": wow,
        "training": training,
        "adherence": adherence,
        "sleep_consistency": consistency,
        "best_worst": best_worst,
        "streaks": streaks,
    }


def _trailing_streak(conn: sqlite3.Connection, factor: str, end_date: str, max_back: int = 60) -> int:
    """Count consecutive days (ending at end_date) where factor was 'yes'."""
    streak = 0
    d = datetime.strptime(end_date, "%Y-%m-%d")
    for _ in range(max_back):
        ds = d.strftime("%Y-%m-%d")
        row = conn.execute(
            "SELECT value FROM lifestyle_log WHERE factor = ? AND date = ?", (factor, ds)
        ).fetchone()
        if row and row["value"] and row["value"].lower() in ("yes", "true", "1"):
            streak += 1
            d -= timedelta(days=1)
        else:
            break
    return streak


def collect_week_alerts(conn: sqlite3.Connection, monday: str, sunday: str) -> str:
    """Pull Pattern Alert / Secondary Metrics sections from the week's briefings."""
    rows = conn.execute(
        "SELECT date, content FROM briefings WHERE date >= ? AND date <= ? ORDER BY date",
        (monday, (datetime.strptime(sunday, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")),
    ).fetchall()
    alerts = []
    for r in rows:
        content = r["content"]
        for header in ("## Pattern Alert", "## Secondary Metrics"):
            if header in content:
                section = content.split(header, 1)[1]
                # Cut at next ## header
                section = section.split("\n##", 1)[0].strip()
                if section:
                    alerts.append(f"[{r['date']}] {header.replace('## ', '')}: {section[:400]}")
    return "\n".join(alerts) if alerts else "No alerts flagged this week."


def format_metrics_for_prompt(m: dict, monday: str, sunday: str) -> str:
    lines = [f"=== WEEK: {monday} to {sunday} ===\n"]

    lines.append("WEEK-OVER-WEEK (this week vs last week):")
    labels = {"recovery": "Recovery", "hrv": "HRV", "rhr": "RHR",
              "sleep_hours": "Sleep hrs", "sleep_efficiency": "Sleep eff%"}
    for key, label in labels.items():
        w = m["week_over_week"][key]
        chg = f"{w['pct_change']:+.1f}%" if w["pct_change"] is not None else "n/a"
        lines.append(f"  {label}: {w['this_week']} (last: {w['last_week']}, {chg})")

    t = m["training"]
    lines.append(f"\nTRAINING LOAD:")
    lines.append(f"  Total strain: {t['total_strain']} (avg {t['avg_strain']}/day)")
    lines.append(f"  Running: {t['run_miles']} mi across {t['run_count']} runs")
    lines.append(f"  Gym sessions: {t['gym_sessions']}")
    if t["workout_types"]:
        types = ", ".join(f"{k} x{v}" for k, v in t["workout_types"].items())
        lines.append(f"  Workout types: {types}")
    if t.get("scorecard_80_20"):
        lines.append("\n" + t["scorecard_80_20"])

    lines.append(f"\nLIFESTYLE ADHERENCE:")
    for factor, a in m["adherence"].items():
        lines.append(f"  {factor}: {a['adhered']}/{a['logged']} days")

    c = m["sleep_consistency"]
    lines.append(f"\nSLEEP CONSISTENCY ({c['nights']} nights):")
    if c.get("whoop_consistency_avg") is not None:
        trend = f", trend {c['whoop_consistency_trend']}" if c.get("whoop_consistency_trend") else ""
        lines.append(f"  Whoop Sleep Consistency (native metric): {c['whoop_consistency_avg']}% avg{trend} — this is the circadian-regularity signal, use it directly")
    if c.get("whoop_performance_avg") is not None:
        lines.append(f"  Whoop Sleep Performance: {c['whoop_performance_avg']}% avg")
    lines.append(f"  Bedtime (secondary): {c['avg_bedtime']} (±{c['bedtime_stdev_min']}min) | Wake: {c['avg_waketime']} (±{c['waketime_stdev_min']}min)")

    if m["best_worst"]:
        bw = m["best_worst"]
        lines.append(f"\nBEST DAY: {bw['best']['date']} (recovery {bw['best']['recovery']})")
        lines.append(f"WORST DAY: {bw['worst']['date']} (recovery {bw['worst']['recovery']})")

    s = m["streaks"]
    lines.append(f"\nSTREAKS:")
    lines.append(f"  Runs this week: {s['running_days_this_week']}")
    lines.append(f"  Mouth tape streak: {s['mouth_tape_streak']} days")

    return "\n".join(lines)


def generate_review(week_end: str | None, force: bool = False) -> dict | None:
    _load_env()
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print("Error: ANTHROPIC_API_KEY not set", file=sys.stderr)
        sys.exit(1)

    monday, sunday = _week_bounds(week_end)

    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row

    existing = conn.execute("SELECT week_start FROM weekly_reviews WHERE week_start = ?", (monday,)).fetchone()
    if existing and not force:
        print(f"Weekly review for {monday} already exists. Use --force to regenerate.", file=sys.stderr)
        conn.close()
        return None

    metrics = compute_metrics(conn, monday, sunday)
    alerts = collect_week_alerts(conn, monday, sunday)

    # This week's journal takeaways (inner world, from nightly check-ins)
    takeaway_rows = conn.execute(
        "SELECT date, value FROM lifestyle_log WHERE factor = 'journal_takeaways' "
        "AND date BETWEEN ? AND ? ORDER BY date", (monday, sunday)
    ).fetchall()
    journal_text = "\n\n".join(f"[{r['date']}]\n{r['value']}" for r in takeaway_rows) or "None logged this week."
    conn.close()

    protocol_text = HEALTH_PROTOCOL.read_text() if HEALTH_PROTOCOL.exists() else "No protocol."

    # Known psychological patterns from SecondBrain (user.md), for synthesis context
    patterns_text = ""
    user_node = Path.home() / "Documents" / "SecondBrain" / "wiki" / "self" / "user.md"
    if user_node.exists():
        text = user_node.read_text()
        start = text.find("## Known Patterns")
        end = text.find("## How This File Updates")
        if start != -1:
            patterns_text = text[start:end if end != -1 else None].strip()
    metrics_text = format_metrics_for_prompt(metrics, monday, sunday)

    system_prompt = f"""You are Minho's performance coach writing his Sunday weekly review. You have his Whoop data, training load, lifestyle logs, and sleep patterns for the week.

This is a SYNTHESIS, not a data dump. He can see the numbers. Your job:
1. Tell the story of the week. What was the through-line? What drove the good and bad days?
2. Be honest and direct. If he was inconsistent, say so with the data.
3. Connect training, sleep, and recovery into one narrative using real physiology.
4. End with ONE specific, measurable focus for next week. Not three. One. Something next week's review can grade.

DATA INTEGRITY (same standard as the daily brief):
- USE THE PRECOMPUTED NUMBERS in the DATA verbatim - run count, mileage, gym sessions, the 80/20 scorecard, Whoop Sleep Consistency %. Do NOT recompute, recount, or re-derive them from prose; they were computed correctly for you.
- SLEEP CONSISTENCY: cite Whoop's native Sleep Consistency % (given in the data), not a reconstructed variance. Rising consistency = circadian stabilization, a primary recovery lever.
- 80/20: judge by WEIGHTED green and DEEP gray (Z3 at 155+), never by the Z3 total. Shallow gray (149-154) is near-Zone-2 and gets half credit; it is not drift. If deep gray is over 15% or weighted green under ~75%, say so plainly - his recurring issue is easy runs drifting hot.
- Trust his journal and notes as fact (alcohol, food, how he felt live only there). Never invent an event, a schedule, or a workout that is not in the data. If you lack a basis for a claim, omit it.
- Temperatures in Fahrenheit only. Dates are the ones given; do not do your own calendar math.

FORMATTING:
- Dates: MM/DD with slashes, no year.
- Never use em dashes. Use commas, periods, or hyphens.
- Be concise and dense. Stay under 1500 tokens.

MINHO'S PROTOCOL:
{protocol_text}

MINHO'S KNOWN PSYCHOLOGICAL PATTERNS (from his SecondBrain - use to interpret behavior, never to diagnose):
{patterns_text}"""

    user_prompt = f"""Write my weekly review for {monday} to {sunday}.

DATA:
{metrics_text}

ALERTS FROM DAILY BRIEFINGS THIS WEEK:
{alerts}

JOURNAL TAKEAWAYS THIS WEEK (his own words, from nightly journaling):
{journal_text}

Use the journal takeaways and known patterns to ground the synthesis in what the week actually felt like, not just what the sensors measured. If a takeaway connects to the biometric story (stress, presence, gratitude, discipline), weave it in. If his stated intentions and his data diverge, name it - kindly but directly. Do not psychoanalyze for its own sake.

Sections (use ## headers):

## The Week in One Line
A single sentence capturing the week's story.

## What Happened
The narrative. Tie together recovery, sleep, training. Reference best/worst days and what made them so. 2-3 short paragraphs.

## Training & Body
Training load assessment. Was volume/intensity appropriate given recovery? Running progress toward marathon base. Sleep consistency callout (this is a key lever).

## Adherence Check
What held, what slipped. Be specific with the numbers.

## Next Week's Focus
ONE measurable commitment. State it as something gradeable (e.g., "bedtime before 1am at least 5 of 7 nights"). This is the most important section.

After the focus section, on a new line, output exactly: FOCUS: <one-line version of the commitment>"""

    client = Anthropic(api_key=api_key)
    response = client.messages.create(
        model=MODEL,
        max_tokens=2500,
        system=[{"type": "text", "text": system_prompt, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user_prompt}],
    )
    content = "".join(b.text for b in response.content if b.type == "text")

    # Extract the FOCUS line
    next_focus = ""
    if "FOCUS:" in content:
        parts = content.rsplit("FOCUS:", 1)
        next_focus = parts[1].strip().split("\n")[0].strip()
        content = parts[0].rstrip()

    # Store
    conn = sqlite3.connect(str(DB))
    conn.execute(
        """INSERT OR REPLACE INTO weekly_reviews
           (week_start, week_end, content, metrics_json, next_week_focus, model, input_tokens, output_tokens, generated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (monday, sunday, content, json.dumps(metrics), next_focus, MODEL,
         response.usage.input_tokens, response.usage.output_tokens, datetime.now().isoformat()),
    )
    conn.commit()
    conn.close()

    print(f"Weekly review for {monday} to {sunday} generated. {response.usage.input_tokens} in, {response.usage.output_tokens} out.", file=sys.stderr)
    print(content)

    # Persist significant findings to the SecondBrain protocol log (moved here from the
    # daily brief when dailies were retired 2026-08-06). Keyed by week_start for
    # idempotency; non-fatal so a SecondBrain hiccup never fails the review.
    try:
        from daily_briefing import _maybe_update_second_brain
        _maybe_update_second_brain(monday, content, client)
    except Exception as e:
        print(f"Warning: SecondBrain findings update failed ({e}) — review itself is fine.", file=sys.stderr)

    return {"week_start": monday, "week_end": sunday, "content": content, "next_week_focus": next_focus, "metrics": metrics}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--week-end", help="Sunday of the week to review (YYYY-MM-DD)")
    parser.add_argument("--force", action="store_true", help="Regenerate if exists")
    args = parser.parse_args()
    generate_review(args.week_end, args.force)


if __name__ == "__main__":
    main()
