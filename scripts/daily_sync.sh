#!/usr/bin/env bash
# Daily sync pipeline: Whoop data + screen time + AI briefing + email
# Triggers on computer wake/login via launchd (RunAtLoad + KeepAlive after crash)
# Only runs once per calendar day — skips if already ran today.
#
# Flow:
#   1. Sync Whoop data (recovery, sleep, strain, workouts)
#   2. Pull Mac screen time from macOS
#   3. Generate AI briefing (only if nightly check-in was completed)
#   4. Email the briefing
#   5. Sync to Google Sheet
#
# The briefing analyzes yesterday's data. The nightly check-in gate ensures
# it only generates if Minho logged his data before bed.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VENV="$ROOT/.venv/bin/python"
LOG_PREFIX="$(date '+%Y-%m-%d %H:%M:%S')"
TODAY="$(date '+%Y-%m-%d')"
LOCK_FILE="$ROOT/logs/.last_sync_date"

# Prevent concurrent runs (Whoop rotates refresh tokens — a race corrupts auth).
# mkdir is atomic; stale locks (>1h, e.g. after a crash) are stolen.
mkdir -p "$ROOT/logs"
RUN_LOCK="$ROOT/logs/.sync.lock.d"
if ! mkdir "$RUN_LOCK" 2>/dev/null; then
    if [[ -n "$(find "$RUN_LOCK" -maxdepth 0 -mmin +60 2>/dev/null)" ]]; then
        echo "$LOG_PREFIX - Stealing stale lock (>1h old)."
    else
        echo "$LOG_PREFIX - Another sync is already running. Skipping."
        exit 0
    fi
fi
# On any failure, email an alert (rate-limited to 1/day) — failures must never be silent
CURRENT_STEP="startup"
ALERTS_ENABLED=1
on_exit() {
    code=$?
    rmdir "$RUN_LOCK" 2>/dev/null
    if [[ $code -ne 0 && $ALERTS_ENABLED -eq 1 ]]; then
        "$VENV" "$ROOT/scripts/send_alert.py" "Pipeline failed during: $CURRENT_STEP (exit $code)" || true
    fi
}
trap on_exit EXIT

# Only run once per calendar day, and not before 6 AM
HOUR="$(date '+%H')"
if [[ "$HOUR" -lt 6 ]]; then
    echo "$LOG_PREFIX - Too early ($HOUR:xx). Waiting until after 6 AM."
    exit 0
fi
if [[ -f "$LOCK_FILE" ]] && [[ "$(cat "$LOCK_FILE")" == "$TODAY" ]]; then
    echo "$LOG_PREFIX - Already synced today ($TODAY). Skipping."
    exit 0
fi

# Load .env.local
if [[ -f "$ROOT/.env.local" ]]; then
    set -a
    source "$ROOT/.env.local"
    set +a
fi

# Wait for internet connectivity (up to 5 minutes)
echo "$LOG_PREFIX - Waiting for internet..."
WAITED=0
while ! curl -s --max-time 5 https://api.prod.whoop.com > /dev/null 2>&1; do
    WAITED=$((WAITED + 10))
    if [[ $WAITED -ge 300 ]]; then
        # No alert here: without internet the alert email can't send anyway;
        # the 15-min retry loop keeps trying until connectivity returns.
        echo "$LOG_PREFIX - No internet after 5 minutes. Will retry next cycle."
        ALERTS_ENABLED=0
        exit 1
    fi
    sleep 10
done
echo "$LOG_PREFIX - Internet connected. Starting daily sync..."

# 1. Sync Whoop data (last 2 days to handle timezone edges)
CURRENT_STEP="Whoop sync"
echo "Syncing Whoop data..."
"$VENV" "$ROOT/scripts/whoop_sync.py" --days 2

# Gate: Whoop must have processed LAST NIGHT's sleep (recovery row for today).
# The 6 AM floor only proves it's morning, not that Minho is awake — if the Mac
# wakes on its own (Power Nap etc.) while he's still asleep, Whoop has no
# recovery yet and the briefing would analyze a half-finished night (6/12 bug).
# Exit WITHOUT the daily lock so the 15-min cycle retries until recovery lands.
RECOVERY_COUNT=$(sqlite3 "$ROOT/data/health.db" "SELECT COUNT(*) FROM recovery WHERE date='$TODAY';" 2>/dev/null || echo 0)
if [[ "$RECOVERY_COUNT" -eq 0 ]]; then
    echo "$LOG_PREFIX - Whoop has no recovery for $TODAY yet (Minho likely still asleep). Will retry next cycle."
    ALERTS_ENABLED=0
    exit 0
fi

# 2. Pull Mac screen time from macOS
CURRENT_STEP="screen time pull"
echo "Pulling screen time..."
"$VENV" "$ROOT/scripts/screen_time.py"

# Non-fatal steps: log a warning, collect for a single end-of-run alert
WARNINGS=""
warn() {
    echo "Warning: $1 (continuing)"
    WARNINGS="$WARNINGS$1; "
}

# 2b. Sync Strava activities (last 7 days)
# Exit 3 = Strava API app is inactive (subscriber-only as of 2026-07-01) — a known
# external state, logged quietly and NOT alerted. Any other non-zero exit is a real
# failure and gets the usual warning/alert.
CURRENT_STEP="Strava sync"
echo "Syncing Strava activities..."
STRAVA_EXIT=0
"$VENV" "$ROOT/scripts/strava_sync.py" --days 7 || STRAVA_EXIT=$?
if [[ $STRAVA_EXIT -eq 3 ]]; then
    echo "Strava API inactive (subscriber-only) — skipping quietly, no alert."
elif [[ $STRAVA_EXIT -ne 0 ]]; then
    warn "Strava sync failed (exit $STRAVA_EXIT)"
fi

# 3. Generate today's morning briefing (analyzes yesterday's data)
# Exit code 2 = nightly check-in not done yet, skip silently
CURRENT_STEP="daily briefing"
echo "Generating daily briefing..."
BRIEFING_EXIT=0
"$VENV" "$ROOT/scripts/daily_briefing.py" || BRIEFING_EXIT=$?

if [[ $BRIEFING_EXIT -eq 2 ]]; then
    echo "Nightly check-in not completed for yesterday - skipping briefing and email."
elif [[ $BRIEFING_EXIT -ne 0 ]]; then
    warn "briefing generation failed (exit $BRIEFING_EXIT)"
    # Don't exit — still run sheet sync and backup below
else
    # 4. Email the briefing (only if briefing succeeded)
    CURRENT_STEP="briefing email"
    echo "Sending briefing email..."
    "$VENV" "$ROOT/scripts/send_email.py" || warn "briefing email failed"
fi

# 5. Sync yesterday's data to Google Sheet
CURRENT_STEP="Google Sheet sync"
echo "Syncing to Google Sheet..."
"$VENV" "$ROOT/scripts/sheet_sync.py" || warn "Google Sheet sync failed"

# 6. Recompute correlations (skips if already computed in last 24h)
CURRENT_STEP="correlations"
echo "Computing correlations..."
"$VENV" "$ROOT/scripts/compute_correlations.py" || warn "correlations failed"

# 7. Weekly review (self-healing: generates + emails only if the most recent
#    completed week (Mon-Sun) has no review yet. Both scripts are idempotent.)
CURRENT_STEP="weekly review"
echo "Checking weekly review..."
"$VENV" "$ROOT/scripts/weekly_review.py" || warn "weekly review failed"
"$VENV" "$ROOT/scripts/send_email.py" --weekly || warn "weekly email failed"

# 7b. Weekly DEEP ANALYSIS (self-healing: runs + emails once per completed week;
#     mines interactions/thresholds/lagged/anomalies, novelty-filtered so it never repeats).
CURRENT_STEP="deep analysis"
echo "Checking weekly deep analysis..."
"$VENV" "$ROOT/scripts/deep_analysis.py" || warn "deep analysis failed"

# 8. Backup database (symlinked into SecondBrain)
CURRENT_STEP="database backup"
echo "Backing up database..."
mkdir -p "$ROOT/backups"
cp "$ROOT/data/health.db" "$ROOT/backups/health.db" || warn "database backup failed"

# Alert (once/day) if any non-fatal step failed — partial runs must not be silent
if [[ -n "$WARNINGS" ]]; then
    "$VENV" "$ROOT/scripts/send_alert.py" "Sync completed with failures: $WARNINGS" || true
fi

# Mark today as synced
echo "$TODAY" > "$LOCK_FILE"

echo "$LOG_PREFIX - Daily sync complete."
