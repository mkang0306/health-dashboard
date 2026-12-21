#!/usr/bin/env python3
"""Sync health dashboard data to Google Sheets habit tracker.

Updates ONLY the specific cells that need new data. Does NOT add columns,
change formulas, or modify any data that already exists.

Sheet column mapping (gid=0):
  A: Date (M/D/YY)     B: Day
  C: Gym (TRUE/FALSE)   D: Career Development (TRUE/FALSE)
  E: Read (TRUE/FALSE)   F: Journal (TRUE/FALSE)
  G: Run (miles)         H: Screen Time (hours)
  I: Sleep (hours) — from PREVIOUS night → THIS morning
  J: Recovery (0-100) — THIS morning   (Recovery column inserted 2026-07-31,
     which shifted HRV/RHR/Rating one column right — see below)
  K: HRV (ms) — THIS morning
  L: RHR (bpm) — THIS morning
  M: Rating (0-100)

Uses a Google service account for auth.
Save the service account JSON key as data/google_service_account.json
and share the sheet with the service account email as Editor.

Usage:
  python scripts/sheet_sync.py                    # sync yesterday
  python scripts/sheet_sync.py --date 2026-05-25  # specific date
  python scripts/sheet_sync.py --backfill 7       # last 7 days
"""
from __future__ import annotations
import argparse
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "health.db"
SERVICE_ACCOUNT_FILE = ROOT / "data" / "google_service_account.json"

SPREADSHEET_ID = os.environ.get("HEALTH_SHEET_ID", "")
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


# Lifting sessions that count as a "gym day". Cardio/Rest do NOT count on their own.
GYM_SESSIONS = {"push", "pull", "legs", "abs", "hybrid"}


def _is_gym_day(gym_type_value: str) -> bool:
    """True only if the day includes an actual lifting session (not a cardio-only day)."""
    tokens = {t.strip().lower() for t in (gym_type_value or "").split(",") if t.strip()}
    return bool(tokens & GYM_SESSIONS)


def _parse_run_miles(text: str) -> float | None:
    """Extract run distance in miles from a pasted run summary.

    e.g. "Morning Run - 3.20 mi, avg pace 12:42/mi, ..." -> 3.2
    Pace tokens like "12:42/mi" are stripped first so pace is never mistaken for
    distance. Returns None if no distance is found (caller then falls back).
    """
    if not text:
        return None
    cleaned = re.sub(r"\d+:\d+\s*/?\s*mi\w*", "", text, flags=re.IGNORECASE)  # drop pace (…/mi)
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:mi|mile)s?\b", cleaned, re.IGNORECASE)
    if m:
        try:
            return round(float(m.group(1)), 1)
        except ValueError:
            return None
    return None


def _load_env():
    env_file = ROOT / ".env.local"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def get_sheets_service():
    """Authenticate via service account and return Sheets API service."""
    if not SERVICE_ACCOUNT_FILE.exists():
        print(
            "Error: Service account key not found.\n"
            f"Expected at: {SERVICE_ACCOUNT_FILE}\n\n"
            "Setup:\n"
            "1. Go to https://console.cloud.google.com/iam-admin/serviceaccounts\n"
            "2. Create a service account\n"
            "3. Keys tab → Add Key → Create New Key → JSON\n"
            "4. Save the downloaded file as data/google_service_account.json\n"
            "5. Share your Google Sheet with the service account email as Editor",
            file=sys.stderr,
        )
        sys.exit(1)

    creds = Credentials.from_service_account_file(
        str(SERVICE_ACCOUNT_FILE), scopes=SCOPES
    )
    return build("sheets", "v4", credentials=creds)


def _execute_with_retry(request, attempts: int = 3):
    """Execute a Sheets API request, retrying transient failures (5xx, 429,
    connection resets). The daily sync runs once and marks the day done, so a
    single wake-moment blip must not lose the day's sheet write."""
    for attempt in range(1, attempts + 1):
        try:
            return request.execute()
        except HttpError as e:
            if attempt == attempts or e.resp.status not in (429, 500, 502, 503, 504):
                raise
            wait = 10 * attempt
            print(f"  Sheets API {e.resp.status}, retrying in {wait}s "
                  f"(attempt {attempt}/{attempts})...", file=sys.stderr)
        except (ConnectionError, TimeoutError, OSError) as e:
            if attempt == attempts:
                raise
            wait = 10 * attempt
            print(f"  Network error ({e}), retrying in {wait}s "
                  f"(attempt {attempt}/{attempts})...", file=sys.stderr)
        time.sleep(wait)


def find_row_for_date(service, target_date: str) -> int | None:
    """Find the 1-indexed row number for a date in column A."""
    d = datetime.strptime(target_date, "%Y-%m-%d")
    date_variants = {
        f"{d.month}/{d.day}/{d.strftime('%y')}",
        f"{d.month}/{d.day}/{d.year}",
        f"{d.month:02d}/{d.day:02d}/{d.strftime('%y')}",
    }

    result = _execute_with_retry(service.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID,
        range="A:A",
    ))
    values = result.get("values", [])

    for i, row in enumerate(values):
        if row and row[0].strip() in date_variants:
            return i + 1
    return None


def get_data_for_date(conn: sqlite3.Connection, target_date: str) -> dict:
    """Get all data for a sheet row.

    Sheet row for date X:
      - Lifestyle: from X's nightly check-in
      - Sleep/HRV/RHR: Whoop recovery dated X (= sleep from X-1 night → X morning)
    """
    recovery = conn.execute(
        "SELECT score, hrv_ms, rhr_bpm FROM recovery WHERE date = ?", (target_date,)
    ).fetchone()

    sleep = conn.execute(
        "SELECT total_ms, awake_ms FROM sleep WHERE is_nap = 0 AND date = ?",
        (target_date,),
    ).fetchone()

    lifestyle_rows = conn.execute(
        "SELECT factor, value, numeric_value FROM lifestyle_log WHERE date = ? ORDER BY logged_at",
        (target_date,),
    ).fetchall()
    # Build lookup, preferring non-zero values when duplicates exist
    lifestyle: dict = {}
    for r in lifestyle_rows:
        f = r["factor"]
        if f not in lifestyle or (r["numeric_value"] and r["numeric_value"] > 0):
            lifestyle[f] = {"value": r["value"], "numeric": r["numeric_value"]}

    data = {}

    # Gym box = an actual lifting session only. A run/cardio-ONLY day does NOT count;
    # a day with any lifting session (Push/Pull/Legs/Abs/Hybrid) counts even if a run
    # was also logged (e.g. "Pull,Cardio" -> TRUE, "Cardio" alone -> FALSE).
    data["gym"] = "TRUE" if _is_gym_day(lifestyle.get("gym_type", {}).get("value", "")) else "FALSE"

    # Boolean toggles
    for key in ("career_dev", "read", "journal"):
        val = lifestyle.get(key, {}).get("value", "").lower()
        data[key] = "TRUE" if val in ("yes", "true", "1") else "FALSE"

    # Run miles — parse distance from the pasted Run Details (the run_miles input was
    # retired once the Run Details field replaced it). Fall back to the legacy
    # run_miles factor for older dates that still have it.
    parsed_miles = _parse_run_miles(lifestyle.get("run_details", {}).get("value", ""))
    if parsed_miles is not None:
        data["run"] = parsed_miles
    else:
        run_val = lifestyle.get("run_miles", {}).get("numeric")
        data["run"] = run_val if run_val and run_val > 0 else 0

    # Screen time (phone)
    screen_val = lifestyle.get("screen_time_iphone", {}).get("numeric")
    data["screen_time"] = round(screen_val, 1) if screen_val else None

    # Sleep hours
    if sleep and sleep["total_ms"]:
        awake = sleep["awake_ms"] or 0
        data["sleep"] = round((sleep["total_ms"] - awake) / 3600000, 1)
    else:
        data["sleep"] = None

    # Recovery / HRV / RHR
    data["recovery"] = round(recovery["score"]) if recovery and recovery["score"] is not None else None
    data["hrv"] = round(recovery["hrv_ms"]) if recovery and recovery["hrv_ms"] else None
    data["rhr"] = round(recovery["rhr_bpm"]) if recovery and recovery["rhr_bpm"] else None

    # Day rating
    rating_val = lifestyle.get("day_rating", {}).get("numeric")
    data["rating"] = int(rating_val) if rating_val else None

    return data


def sync_date(service, conn: sqlite3.Connection, target_date: str) -> bool:
    """Sync one date to the sheet. Only writes cells that have data."""
    row_num = find_row_for_date(service, target_date)
    if row_num is None:
        d = datetime.strptime(target_date, "%Y-%m-%d")
        print(f"  Row not found for {d.month}/{d.day}, skipping", file=sys.stderr)
        return False

    data = get_data_for_date(conn, target_date)

    # Check if we have anything to write
    has_lifestyle = any([
        data["gym"] == "TRUE",
        data["career_dev"] == "TRUE",
        data["read"] == "TRUE",
        data["journal"] == "TRUE",
        data["run"] > 0,
        data["screen_time"] is not None,
        data["rating"] is not None,
    ])
    has_whoop = data["sleep"] is not None or data["recovery"] is not None or data["hrv"] is not None

    if not has_lifestyle and not has_whoop:
        d = datetime.strptime(target_date, "%Y-%m-%d")
        print(f"  No data for {d.month}/{d.day}, skipping", file=sys.stderr)
        return False

    # Build batch update — only cells with actual data
    updates = []

    if has_lifestyle:
        updates.append({"range": f"C{row_num}", "values": [[data["gym"]]]})
        updates.append({"range": f"D{row_num}", "values": [[data["career_dev"]]]})
        updates.append({"range": f"E{row_num}", "values": [[data["read"]]]})
        updates.append({"range": f"F{row_num}", "values": [[data["journal"]]]})
        updates.append({"range": f"G{row_num}", "values": [[data["run"]]]})
        if data["screen_time"] is not None:
            updates.append({"range": f"H{row_num}", "values": [[data["screen_time"]]]})
        if data["rating"] is not None:
            updates.append({"range": f"M{row_num}", "values": [[data["rating"]]]})

    if data["sleep"] is not None:
        updates.append({"range": f"I{row_num}", "values": [[data["sleep"]]]})
    if data["recovery"] is not None:
        updates.append({"range": f"J{row_num}", "values": [[data["recovery"]]]})
    if data["hrv"] is not None:
        updates.append({"range": f"K{row_num}", "values": [[data["hrv"]]]})
    if data["rhr"] is not None:
        updates.append({"range": f"L{row_num}", "values": [[data["rhr"]]]})

    if not updates:
        return False

    _execute_with_retry(service.spreadsheets().values().batchUpdate(
        spreadsheetId=SPREADSHEET_ID,
        body={"valueInputOption": "USER_ENTERED", "data": updates},
    ))

    d = datetime.strptime(target_date, "%Y-%m-%d")
    print(
        f"  Updated row {row_num} ({d.month}/{d.day}) — "
        f"gym={data['gym']}, sleep={data['sleep']}, recovery={data['recovery']}, "
        f"hrv={data['hrv']}, rhr={data['rhr']}, rating={data['rating']}",
        file=sys.stderr,
    )
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", help="Date to sync (YYYY-MM-DD). Default: yesterday.")
    parser.add_argument("--backfill", type=int, help="Sync last N days")
    args = parser.parse_args()

    _load_env()
    service = get_sheets_service()

    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row

    if args.backfill:
        print(f"Backfilling last {args.backfill} days...", file=sys.stderr)
        updated = 0
        for i in range(args.backfill):
            d = (datetime.now() - timedelta(days=i + 1)).strftime("%Y-%m-%d")
            if sync_date(service, conn, d):
                updated += 1
        print(f"Updated {updated}/{args.backfill} rows", file=sys.stderr)
    else:
        # Sync last 3 days by default to catch late check-ins
        print(f"Syncing last 3 days to Google Sheet...", file=sys.stderr)
        for i in range(3):
            d = (datetime.now() - timedelta(days=i + 1)).strftime("%Y-%m-%d")
            sync_date(service, conn, d)

    conn.close()


if __name__ == "__main__":
    main()
