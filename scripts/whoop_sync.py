#!/usr/bin/env python3
"""Sync Whoop data to local SQLite database.

Usage:
  python scripts/whoop_sync.py              # last 2 days (default)
  python scripts/whoop_sync.py --days 7     # last 7 days
  python scripts/whoop_sync.py --backfill   # all available history
"""
from __future__ import annotations
import argparse
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "health.db"
API_BASE = "https://api.prod.whoop.com/developer/v2"
LOCAL_TZ = ZoneInfo("America/New_York")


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


def utc_to_local_date(utc_str: str, offset_str: str | None = None) -> str | None:
    """Convert a UTC ISO timestamp to a local-time date string (YYYY-MM-DD).

    Uses the record's OWN Whoop timezone_offset when given (correct during travel);
    falls back to the home tz (America/New_York) when no offset is available.
    """
    if not utc_str:
        return None
    try:
        dt = datetime.fromisoformat(utc_str.replace("Z", "+00:00"))
        tz = _parse_offset(offset_str) or LOCAL_TZ
        return dt.astimezone(tz).strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return utc_str[:10] if utc_str else None

sys.path.insert(0, str(ROOT / "scripts"))
from whoop_auth import get_valid_token


def api_get(path: str, token: str, params: dict | None = None) -> dict:
    resp = requests.get(
        f"{API_BASE}{path}",
        headers={"Authorization": f"Bearer {token}"},
        params=params or {},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


def paginate(path: str, token: str, params: dict | None = None) -> list[dict]:
    """Fetch all pages from a paginated Whoop endpoint."""
    all_records = []
    params = dict(params or {})
    params.setdefault("limit", 25)
    next_token = None

    while True:
        if next_token:
            params["nextToken"] = next_token
        data = api_get(path, token, params)
        all_records.extend(data.get("records", []))
        next_token = data.get("next_token")
        if not next_token:
            break

    return all_records


def sync_recovery(conn: sqlite3.Connection, token: str, start: str, end: str):
    """Sync recovery data from /recovery endpoint (v2)."""
    records = paginate("/recovery", token, {"start": start, "end": end})
    now = datetime.now(timezone.utc).isoformat()
    count = 0

    for r in records:
        score = r.get("score", {})
        if not score or r.get("score_state") != "SCORED":
            continue

        created = r.get("created_at", "")
        date = utc_to_local_date(created)
        if not date:
            continue

        conn.execute("""
            INSERT OR REPLACE INTO recovery (id, date, score, hrv_ms, rhr_bpm, spo2_pct, skin_temp_c, user_calibrating, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            str(r.get("cycle_id", "")),
            date,
            score.get("recovery_score"),
            score.get("hrv_rmssd_milli"),
            score.get("resting_heart_rate"),
            score.get("spo2_percentage"),
            score.get("skin_temp_celsius"),
            score.get("user_calibrating", False),
            now,
        ))
        count += 1

    conn.commit()
    return count


def sync_sleep(conn: sqlite3.Connection, token: str, start: str, end: str):
    """Sync sleep data."""
    sleeps = paginate("/activity/sleep", token, {"start": start, "end": end})
    now = datetime.now(timezone.utc).isoformat()
    count = 0

    for s in sleeps:
        score = s.get("score")
        if not score or s.get("score_state") != "SCORED":
            continue
        sleep_start = s.get("start", "")
        sleep_end = s.get("end", "")
        # Date the sleep by its WAKE (end) time, not its start. Whoop dates the
        # matching recovery by the wake morning, so dating sleep by start breaks
        # alignment whenever onset is before midnight: the night lands on day N
        # while its recovery lands on day N+1. That decoupling produced a date
        # with two sleeps (a pre-midnight + a post-midnight onset) and an adjacent
        # date with recovery but no sleep. Wake-date keeps sleep and recovery on
        # the same calendar day. Fall back to start only if end is missing.
        tz_offset = s.get("timezone_offset")
        date = utc_to_local_date(sleep_end, tz_offset) or utc_to_local_date(sleep_start, tz_offset)
        if not date:
            continue

        stage = score.get("stage_summary") or {}
        sleep_needed = score.get("sleep_needed") or {}

        conn.execute("""
            INSERT OR REPLACE INTO sleep (id, date, start_time, end_time, total_ms, rem_ms, sws_ms, light_ms, awake_ms,
                                          disturbances, sleep_efficiency, sleep_need_ms, sleep_debt_ms, respiratory_rate,
                                          sleep_consistency_pct, sleep_performance_pct, timezone_offset, sleep_cycle_count,
                                          need_from_strain_ms, need_from_nap_ms, is_nap, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            str(s.get("id", "")),
            date,
            sleep_start,
            s.get("end"),
            stage.get("total_in_bed_time_milli"),
            stage.get("total_rem_sleep_time_milli"),
            stage.get("total_slow_wave_sleep_time_milli"),
            stage.get("total_light_sleep_time_milli"),
            stage.get("total_awake_time_milli"),
            stage.get("disturbance_count"),
            score.get("sleep_efficiency_percentage"),
            sleep_needed.get("baseline_milli"),
            sleep_needed.get("need_from_sleep_debt_milli"),
            score.get("respiratory_rate"),
            score.get("sleep_consistency_percentage"),
            score.get("sleep_performance_percentage"),
            tz_offset,
            stage.get("sleep_cycle_count"),
            sleep_needed.get("need_from_recent_strain_milli"),
            sleep_needed.get("need_from_recent_nap_milli"),
            s.get("nap", False),
            now,
        ))
        count += 1

    conn.commit()
    return count


def sync_workouts(conn: sqlite3.Connection, token: str, start: str, end: str):
    """Sync workout data."""
    workouts = paginate("/activity/workout", token, {"start": start, "end": end})
    now = datetime.now(timezone.utc).isoformat()
    count = 0

    for w in workouts:
        # Whoop returns "score": null for PENDING_SCORE / UNSCORABLE workouts;
        # skip them (a pending one is re-fetched by the next run's 3-day window).
        score = w.get("score")
        if not score or w.get("score_state") != "SCORED":
            continue
        zones = score.get("zone_durations") or {}
        workout_start = w.get("start", "")
        tz_offset = w.get("timezone_offset")
        date = utc_to_local_date(workout_start, tz_offset)
        if not date:
            continue

        conn.execute("""
            INSERT OR REPLACE INTO workouts (id, date, sport_id, sport_name, start_time, end_time,
                                             strain, avg_hr, max_hr, kilojoules, distance_m,
                                             zone_0_ms, zone_1_ms, zone_2_ms, zone_3_ms, zone_4_ms, zone_5_ms,
                                             timezone_offset, percent_recorded, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            str(w.get("id", "")),
            date,
            w.get("sport_id"),
            w.get("sport_name"),
            workout_start,
            w.get("end"),
            score.get("strain"),
            score.get("average_heart_rate"),
            score.get("max_heart_rate"),
            score.get("kilojoule"),
            score.get("distance_meter"),
            zones.get("zone_zero_milli"),   # zone_0 = <50% max (was previously dropped/misaligned)
            zones.get("zone_one_milli"),
            zones.get("zone_two_milli"),
            zones.get("zone_three_milli"),
            zones.get("zone_four_milli"),
            zones.get("zone_five_milli"),   # zone_5 = 90-100% max (was previously dropped entirely)
            tz_offset,
            score.get("percent_recorded"),
            now,
        ))
        count += 1

    conn.commit()
    return count


def sync_strain(conn: sqlite3.Connection, token: str, start: str, end: str):
    """Derive daily strain from cycle data (v2: strain is flat in cycle.score)."""
    cycles = paginate("/cycle", token, {"start": start, "end": end})
    now = datetime.now(timezone.utc).isoformat()
    count = 0

    for c in cycles:
        score = c.get("score")
        if not score or c.get("score_state") != "SCORED":
            continue

        cycle_id = str(c.get("id", ""))
        # Whoop cycles run sleep-onset to sleep-onset and STRADDLE MIDNIGHT, so dating a
        # cycle by its START misassigns a day's strain to the previous day — and when two
        # cycles land on one calendar date, the UNIQUE(date) constraint drops one entirely
        # (this silently corrupted strain for weeks: wrong values + missing days).
        # Recovery shares the cycle_id and is dated by wake-morning (correct), so use its
        # date. Fall back to start-date only when no recovery exists yet (brand-new
        # ongoing cycle that hasn't been scored a recovery).
        rec = conn.execute("SELECT date FROM recovery WHERE id = ?", (cycle_id,)).fetchone()
        date = rec[0] if rec else utc_to_local_date(c.get("start", ""), c.get("timezone_offset"))
        if not date:
            continue

        conn.execute("""
            INSERT OR REPLACE INTO strain (id, date, score, avg_hr, max_hr, kilojoules, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            cycle_id,
            date,
            score.get("strain"),
            score.get("average_heart_rate"),
            score.get("max_heart_rate"),
            score.get("kilojoule"),
            now,
        ))
        count += 1

    conn.commit()
    return count


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=2)
    parser.add_argument("--backfill", action="store_true")
    args = parser.parse_args()

    token = get_valid_token()
    conn = sqlite3.connect(str(DB))

    if args.backfill:
        start = "2020-01-01T00:00:00.000Z"
    else:
        start = (datetime.now(timezone.utc) - timedelta(days=args.days)).strftime("%Y-%m-%dT00:00:00.000Z")
    end = datetime.now(timezone.utc).strftime("%Y-%m-%dT23:59:59.999Z")

    print(f"Syncing from {start[:10]} to {end[:10]}...", file=sys.stderr)

    n_recovery = sync_recovery(conn, token, start, end)
    n_sleep = sync_sleep(conn, token, start, end)
    n_strain = sync_strain(conn, token, start, end)
    n_workouts = sync_workouts(conn, token, start, end)

    conn.close()
    print(f"Synced: {n_recovery} recovery, {n_sleep} sleep, {n_strain} strain, {n_workouts} workouts", file=sys.stderr)


if __name__ == "__main__":
    main()
