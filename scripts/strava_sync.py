#!/usr/bin/env python3
"""Sync Strava activities to SQLite.

Fetches runs, rides, and other activities. Stores detailed data
including splits for running analysis.

Usage:
  python scripts/strava_sync.py              # last 7 days
  python scripts/strava_sync.py --days 30    # last 30 days
  python scripts/strava_sync.py --backfill   # all time
"""
from __future__ import annotations
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "health.db"
TOKEN_FILE = ROOT / "data" / "strava_token.json"
TOKEN_URL = "https://www.strava.com/api/v3/oauth/token"
API_BASE = "https://www.strava.com/api/v3"


def _load_env():
    env_file = ROOT / ".env.local"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def _get_token() -> str:
    """Get a valid access token, refreshing if needed."""
    if not TOKEN_FILE.exists():
        print("Error: No Strava token found. Run strava_auth.py first.", file=sys.stderr)
        sys.exit(1)

    token_data = json.loads(TOKEN_FILE.read_text())
    expires_at = token_data.get("expires_at", 0)

    # Refresh if expired (or within 5 min of expiry)
    if datetime.now(timezone.utc).timestamp() > expires_at - 300:
        _load_env()
        client_id = os.environ.get("STRAVA_CLIENT_ID")
        client_secret = os.environ.get("STRAVA_CLIENT_SECRET")
        if not client_id or not client_secret:
            print("Error: STRAVA_CLIENT_ID/SECRET not set", file=sys.stderr)
            sys.exit(1)

        resp = requests.post(TOKEN_URL, data={
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "refresh_token",
            "refresh_token": token_data["refresh_token"],
        })
        resp.raise_for_status()
        new_data = resp.json()

        # Preserve athlete info, update tokens
        token_data.update({
            "access_token": new_data["access_token"],
            "refresh_token": new_data["refresh_token"],
            "expires_at": new_data["expires_at"],
        })
        TOKEN_FILE.write_text(json.dumps(token_data, indent=2))
        print("Strava token refreshed", file=sys.stderr)

    return token_data["access_token"]


def _api_get(token: str, endpoint: str, params: dict | None = None) -> dict | list:
    """Make an authenticated GET request to Strava API."""
    resp = requests.get(
        f"{API_BASE}{endpoint}",
        headers={"Authorization": f"Bearer {token}"},
        params=params or {},
    )
    resp.raise_for_status()
    return resp.json()


def fetch_activities(token: str, after: datetime | None = None, per_page: int = 50) -> list[dict]:
    """Fetch activities, optionally after a given date."""
    all_activities = []
    page = 1
    params = {"per_page": per_page}
    if after:
        params["after"] = int(after.timestamp())

    while True:
        params["page"] = page
        activities = _api_get(token, "/athlete/activities", params)
        if not activities:
            break
        all_activities.extend(activities)
        if len(activities) < per_page:
            break
        page += 1

    return all_activities


def fetch_activity_detail(token: str, activity_id: int) -> dict:
    """Fetch detailed activity data including splits."""
    return _api_get(token, f"/activities/{activity_id}")


def sync_activities(days: int | None = 7, backfill: bool = False):
    """Sync activities from Strava to SQLite."""
    _load_env()
    token = _get_token()

    after = None
    if not backfill and days:
        after = datetime.now(timezone.utc) - timedelta(days=days)

    print(f"Fetching Strava activities" + (f" (last {days} days)" if days and not backfill else " (all time)") + "...", file=sys.stderr)
    activities = fetch_activities(token, after=after)
    print(f"Found {len(activities)} activities", file=sys.stderr)

    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    now = datetime.now().isoformat()
    inserted = 0
    updated = 0

    for act in activities:
        act_id = act["id"]
        act_type = act.get("type", "Unknown")
        start = act.get("start_date_local", act.get("start_date", ""))
        date = start[:10] if start else None

        if not date:
            continue

        # Check if we already have this activity
        existing = conn.execute("SELECT id FROM strava_activities WHERE id = ?", (act_id,)).fetchone()

        # Fetch detailed data for runs (splits, etc.)
        splits_json = None
        avg_pace = None

        if act_type == "Run" and act.get("distance", 0) > 0:
            try:
                detail = fetch_activity_detail(token, act_id)
                splits = detail.get("splits_metric") or detail.get("splits_standard")
                if splits:
                    splits_json = json.dumps(splits)
                # Calculate average pace (seconds per km)
                dist_km = (act.get("distance") or 0) / 1000
                moving_s = act.get("moving_time") or 0
                if dist_km > 0:
                    avg_pace = moving_s / dist_km
            except Exception as e:
                print(f"  Warning: couldn't fetch details for activity {act_id}: {e}", file=sys.stderr)

        conn.execute("""
            INSERT OR REPLACE INTO strava_activities
            (id, date, type, name, distance_m, moving_time_s, elapsed_time_s,
             elevation_gain_m, avg_hr, max_hr, avg_pace_per_km_s, avg_cadence,
             calories, splits_json, start_time, map_polyline, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            act_id,
            date,
            act_type,
            act.get("name"),
            act.get("distance"),
            act.get("moving_time"),
            act.get("elapsed_time"),
            act.get("total_elevation_gain"),
            act.get("average_heartrate"),
            act.get("max_heartrate"),
            avg_pace,
            act.get("average_cadence"),
            act.get("calories"),  # Strava Premium only sometimes
            splits_json,
            start,
            act.get("map", {}).get("summary_polyline"),
            now,
        ))

        if existing:
            updated += 1
        else:
            inserted += 1

    conn.commit()
    conn.close()
    print(f"Strava sync complete: {inserted} new, {updated} updated", file=sys.stderr)


# Exit code the pipeline treats as a known, non-alerting condition (not a real failure).
EXIT_STRAVA_INACTIVE = 3


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=7, help="Number of days to sync (default: 7)")
    parser.add_argument("--backfill", action="store_true", help="Sync all activities")
    args = parser.parse_args()

    try:
        sync_activities(days=args.days, backfill=args.backfill)
    except requests.exceptions.HTTPError as e:
        resp = e.response
        # Strava moved API access to subscriber-only (2026-07-01). A free-tier app is
        # marked "Inactive" and every call returns 403 {"code":"Inactive"}. This is a
        # known external state, not a bug — exit quietly so the daily pipeline does NOT
        # fire a failure alert every day. Reactivate by subscribing at strava.com/settings/api.
        if resp is not None and resp.status_code == 403 and "Inactive" in resp.text:
            print("Strava API application is INACTIVE (subscriber-only access). "
                  "Skipping Strava sync — reactivate at https://www.strava.com/settings/api. "
                  "This is expected and not alerted.", file=sys.stderr)
            sys.exit(EXIT_STRAVA_INACTIVE)
        raise


if __name__ == "__main__":
    main()
