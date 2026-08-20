#!/usr/bin/env python3
"""Send a pipeline-failure alert email via Gmail SMTP.

Used by daily_sync.sh when the pipeline fails, so failures are never silent.
Rate-limited to one alert per day (logs/.last_alert_date).

Usage:
  python scripts/send_alert.py "Whoop sync failed: 400 on token refresh"
"""
from __future__ import annotations
import os
import smtplib
import sys
from datetime import datetime
from email.mime.text import MIMEText
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GMAIL_USER = os.environ.get("GMAIL_USER", "")
ALERT_LOCK = ROOT / "logs" / ".last_alert_date"


def _load_env():
    env_file = ROOT / ".env.local"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def main():
    reason = sys.argv[1] if len(sys.argv) > 1 else "Unknown failure"
    today = datetime.now().strftime("%Y-%m-%d")

    # One alert per day — the pipeline retries every 15 min and we don't want 50 emails
    if ALERT_LOCK.exists() and ALERT_LOCK.read_text().strip() == today:
        print("Alert already sent today, skipping.", file=sys.stderr)
        return

    _load_env()
    app_password = os.environ.get("GMAIL_APP_PASSWORD")
    if not app_password:
        print("Error: GMAIL_APP_PASSWORD not set", file=sys.stderr)
        sys.exit(1)

    log_tail = ""
    err_log = ROOT / "logs" / "daily_sync.err.log"
    if err_log.exists():
        lines = err_log.read_text().splitlines()
        log_tail = "\n".join(lines[-15:])

    body = (
        f"The health dashboard daily sync FAILED at {datetime.now().strftime('%-I:%M %p')}.\n\n"
        f"Reason: {reason}\n\n"
        f"It will retry every 15 minutes automatically. If this is an auth failure "
        f"(Whoop/Strava token), it needs manual re-authentication and will NOT self-resolve.\n\n"
        f"Last error log lines:\n{'-' * 40}\n{log_tail}"
    )

    msg = MIMEText(body)
    msg["Subject"] = f"⚠️ Health sync FAILED — {today}"
    msg["From"] = GMAIL_USER
    msg["To"] = GMAIL_USER

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(GMAIL_USER, app_password)
        server.sendmail(GMAIL_USER, [GMAIL_USER], msg.as_string())

    ALERT_LOCK.parent.mkdir(exist_ok=True)
    ALERT_LOCK.write_text(today)
    print(f"Failure alert sent for {today}", file=sys.stderr)


if __name__ == "__main__":
    main()
