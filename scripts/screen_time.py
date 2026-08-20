#!/usr/bin/env python3
"""Pull screen time from macOS knowledgeC.db (iPhone via iCloud + Mac).

Queries Apple's local usage database for total screen time per day.
iPhone data syncs via iCloud; Mac data is tracked locally.

Usage:
  python scripts/screen_time.py                  # yesterday
  python scripts/screen_time.py --date 2026-05-24
  python scripts/screen_time.py --days 7         # last 7 days
"""
from __future__ import annotations
import argparse
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
HEALTH_DB = ROOT / "data" / "health.db"

KNOWLEDGE_DB = Path.home() / "Library" / "Application Support" / "Knowledge" / "knowledgeC.db"
# Fallback path for newer macOS versions
KNOWLEDGE_DB_ALT = Path.home() / "Library" / "Application Support" / "Knowledge" / "KnowledgeC.db"

SCREEN_TIME_QUERY = """
SELECT
    ZOBJECT.ZVALUESTRING AS app_bundle,
    (ZOBJECT.ZENDDATE - ZOBJECT.ZSTARTDATE) AS duration_secs,
    ZOBJECT.ZSTARTDATE AS start_epoch,
    ZOBJECT.ZSOURCE AS source
FROM ZOBJECT
WHERE ZSTREAMNAME = '/app/usage'
  AND ZOBJECT.ZSTARTDATE >= ?
  AND ZOBJECT.ZSTARTDATE < ?
ORDER BY ZOBJECT.ZSTARTDATE
"""

CORE_DATA_EPOCH = 978307200  # 2001-01-01 00:00:00 UTC


def get_knowledge_db() -> Path:
    if KNOWLEDGE_DB.exists():
        return KNOWLEDGE_DB
    if KNOWLEDGE_DB_ALT.exists():
        return KNOWLEDGE_DB_ALT
    print("Error: knowledgeC.db not found. Screen Time may not be enabled.", file=sys.stderr)
    sys.exit(1)


def query_screen_time(date_str: str) -> dict:
    """Query screen time for a specific date. Returns {total_hours, iphone_hours, mac_hours, top_apps}."""
    db_path = get_knowledge_db()

    local_tz = ZoneInfo("America/New_York")
    target_start = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=local_tz)
    target_end = target_start + timedelta(days=1)
    core_data_epoch = datetime(2001, 1, 1, tzinfo=ZoneInfo("UTC"))
    start_epoch = (target_start - core_data_epoch).total_seconds()
    end_epoch = (target_end - core_data_epoch).total_seconds()

    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        rows = conn.execute(SCREEN_TIME_QUERY, (start_epoch, end_epoch)).fetchall()
        conn.close()
    except sqlite3.OperationalError as e:
        print(f"Error reading knowledgeC.db: {e}", file=sys.stderr)
        print("You may need to grant Full Disk Access to Terminal in System Settings.", file=sys.stderr)
        return {"total_hours": None, "error": str(e)}

    iphone_secs = 0
    mac_secs = 0
    app_durations: dict[str, float] = {}

    for bundle, duration, _, source in rows:
        if duration and duration > 0:
            app_durations[bundle or "unknown"] = app_durations.get(bundle or "unknown", 0) + duration
            if source and "iphone" in str(source).lower():
                iphone_secs += duration
            else:
                mac_secs += duration

    total_secs = iphone_secs + mac_secs
    top_apps = sorted(app_durations.items(), key=lambda x: x[1], reverse=True)[:5]

    return {
        "date": date_str,
        "total_hours": round(total_secs / 3600, 2),
        "iphone_hours": round(iphone_secs / 3600, 2),
        "mac_hours": round(mac_secs / 3600, 2),
        "top_apps": [{"app": app, "hours": round(dur / 3600, 2)} for app, dur in top_apps],
    }


def save_to_db(date_str: str, total_hours: float, iphone_hours: float = 0.0, mac_hours: float = 0.0):
    """Save Mac screen time to lifestyle_log.

    OWNERSHIP MODEL — do not change without checking sheet_sync.py and the dashboard:
      screen_time_iphone = Minho's MANUAL nightly check-in entry. This script must
      NEVER write or delete it (knowledgeC.db has no real iPhone data; auto-writing
      0.0 here once destroyed a manual entry and broke the Google Sheet sync).
      screen_time_mac = auto-pulled here from knowledgeC.db.
    """
    conn = sqlite3.connect(str(HEALTH_DB))

    conn.execute("DELETE FROM lifestyle_log WHERE date = ? AND factor = ?", (date_str, "screen_time_mac"))
    conn.execute("""
        INSERT INTO lifestyle_log (date, factor, value, numeric_value, logged_at)
        VALUES (?, ?, ?, ?, ?)
    """, (date_str, "screen_time_mac", f"{mac_hours:.1f}h", mac_hours, datetime.now().isoformat()))

    conn.commit()
    conn.close()


# Fixed daily work-computer screen-time estimate. Minho works ~9 AM-4 PM with a
# 1h lunch on a work computer that cannot be auto-tracked (no knowledgeC access),
# so we estimate a flat figure on work days: 7h on-clock minus 1h lunch = 6h.
WORK_SCREEN_HOURS = 6.0

# Deloitte internship window. Forward-only by design (WORK_START is in the
# future relative to setup, so a backfill run can never apply the estimate to
# earlier days). The estimate AUTO-STOPS after WORK_END — no cleanup needed when
# the internship ends. WORK_OFF_DAYS are known non-working weekdays (PTO/holiday)
# inside the window. To add a day off later, append its date here.
WORK_START = date(2026, 6, 22)   # first work day this estimate applies to
WORK_END = date(2026, 7, 31)     # last day of internship (inclusive)
WORK_OFF_DAYS = {date(2026, 7, 2), date(2026, 7, 3)}  # not working these weekdays


def save_work_estimate(date_str: str):
    """Write the fixed work-computer screen-time estimate for an actual work day.

    OWNERSHIP MODEL:
      screen_time_work = a fixed ESTIMATE (not a measurement) written only on
      Mon-Fri inside the internship window (WORK_START..WORK_END), excluding
      WORK_OFF_DAYS. Weekends, days outside the window, and days off get no entry.
      Idempotent (delete+insert), so re-running is safe.
    """
    d = datetime.strptime(date_str, "%Y-%m-%d").date()
    if d.weekday() >= 5:           # 5=Sat, 6=Sun — no work-computer time on weekends
        return
    if d < WORK_START or d > WORK_END:  # outside the internship window
        return
    if d in WORK_OFF_DAYS:         # known PTO/holiday weekday
        return
    conn = sqlite3.connect(str(HEALTH_DB))
    conn.execute("DELETE FROM lifestyle_log WHERE date = ? AND factor = ?", (date_str, "screen_time_work"))
    conn.execute("""
        INSERT INTO lifestyle_log (date, factor, value, numeric_value, logged_at)
        VALUES (?, ?, ?, ?, ?)
    """, (date_str, "screen_time_work", f"{WORK_SCREEN_HOURS:.1f}h", WORK_SCREEN_HOURS, datetime.now().isoformat()))
    conn.commit()
    conn.close()
    print(f"{date_str}: work screen estimate {WORK_SCREEN_HOURS:.1f}h (weekday)", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", help="Date to query (YYYY-MM-DD)")
    parser.add_argument("--days", type=int, default=1, help="Number of days to query")
    parser.add_argument("--no-save", action="store_true", help="Don't save to health.db")
    args = parser.parse_args()

    if args.date:
        dates = [args.date]
    else:
        dates = [
            (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
            for i in range(1, args.days + 1)
        ]

    for d in dates:
        result = query_screen_time(d)
        if result.get("total_hours") is not None:
            print(f"{d}: {result['total_hours']:.1f}h total "
                  f"(iPhone: {result['iphone_hours']:.1f}h, Mac: {result['mac_hours']:.1f}h)",
                  file=sys.stderr)
            if not args.no_save:
                save_to_db(d, result["total_hours"], result["iphone_hours"], result["mac_hours"])
        else:
            print(f"{d}: no data", file=sys.stderr)
        # Work-computer estimate is independent of knowledgeC data — write it
        # for every processed date (weekdays only; the function no-ops weekends).
        if not args.no_save:
            save_work_estimate(d)


if __name__ == "__main__":
    main()
