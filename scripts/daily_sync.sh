#!/usr/bin/env bash
# Daily sync pipeline: Whoop data + screen time + AI briefing + email
# Triggers on computer wake/login via launchd (RunAtLoad + KeepAlive after crash)
# Only runs once per calendar day — skips if already ran today.
#
# Flow (daily briefing retired 2026-08-06 — weekly-only cadence):
#   1. Sync Whoop data (recovery, sleep, strain, workouts)
#   2. Pull Mac screen time
#   5. Sync to Google Sheet
#   6. Recompute correlations
#   7. Weekly review + weekly deep analysis (self-healing, once per completed week)
#   8. Backup database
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
# 10# forces base-10: "08"/"09" are invalid octal and error out of [[ ... -lt ... ]]
if [[ $((10#$HOUR)) -lt 6 ]]; then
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
# Kept after the daily brief was retired: it guarantees each day's recovery lands in
# the DB before the day is marked synced, so weekly review / deep analysis / the sheet
# never see half-finished nights. Exit WITHOUT the daily lock so the 15-min cycle
# retries until recovery lands.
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

# 2b. Strava sync SUNSET 2026-09-05 (API subscriber-only since 7/01; Minho logs runs in the
#     nightly journal and Whoop carries zone distribution). Archived in archive/strava-sunset-2026-09-05/.

# 3+4. Daily briefing RETIRED 2026-08-06 (Minho's decision: weekly-only cadence).
# No daily generation, no daily email. Weekly review + deep analysis (steps 7/7b) are
# now the only Claude-generated reports; SecondBrain protocol-findings updates moved
# into weekly_review.py. One-off briefs on request:
#   scripts/daily_briefing.py && scripts/send_email.py --force

# 5. Sync yesterday's data to Google Sheet
CURRENT_STEP="Google Sheet sync"
echo "Syncing to Google Sheet..."
"$VENV" "$ROOT/scripts/sheet_sync.py" || warn "Google Sheet sync failed"

# 6. Recompute correlations (skips if already computed in last 24h)
CURRENT_STEP="correlations"
echo "Computing correlations..."
"$VENV" "$ROOT/scripts/compute_correlations.py" || warn "correlations failed"

# Materialize the vault nodes the weekly scripts read. iCloud evicts files under
# ~/Documents; an evicted node makes read_text() fail with OSError EDEADLK
# "Resource deadlock avoided" (2026-09-28: health.md evicted, both weekly steps died).
# Reading each file forces the download; retry briefly while it lands.
VAULT_SELF="$HOME/Documents/SecondBrain/wiki/self"
for f in "$VAULT_SELF/health.md" "$VAULT_SELF/user.md"; do
    [[ -e "$f" ]] || continue
    for _ in 1 2 3 4 5; do
        cat "$f" > /dev/null 2>&1 && break
        brctl download "$f" > /dev/null 2>&1 || true
        sleep 3
    done
done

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
