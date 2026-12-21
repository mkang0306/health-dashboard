#!/usr/bin/env python3
"""Full raw Whoop export: every record from every v2 endpoint, saved as untouched JSON.

The DB keeps only selected fields; this is the lossless archive (made 2026-09-23
ahead of letting the Whoop membership lapse).

Usage:
  python scripts/whoop_export.py    # writes data/whoop_export/YYYY-MM-DD/
"""
from __future__ import annotations
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from whoop_auth import get_valid_token
from whoop_sync import api_get, paginate

START = "2015-01-01T00:00:00.000Z"
COLLECTIONS = {
    "cycles": "/cycle",
    "recovery": "/recovery",
    "sleep": "/activity/sleep",
    "workouts": "/activity/workout",
}
SINGLES = {
    "profile": "/user/profile/basic",
    "body_measurement": "/user/measurement/body",
}


def main():
    out = ROOT / "data" / "whoop_export" / date.today().isoformat()
    out.mkdir(parents=True, exist_ok=True)
    token = get_valid_token()
    for name, path in SINGLES.items():
        (out / f"{name}.json").write_text(json.dumps(api_get(path, token), indent=2))
        print(f"{name}: ok")
    for name, path in COLLECTIONS.items():
        recs = paginate(path, token, {"start": START})
        (out / f"{name}.json").write_text(json.dumps(recs, indent=2))
        print(f"{name}: {len(recs)} records")
    print(f"saved to {out}")


if __name__ == "__main__":
    main()
