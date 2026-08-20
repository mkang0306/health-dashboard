#!/usr/bin/env bash
# Make the health dashboard always-on at health.local.
#
# What this does:
#   1. Adds 127.0.0.1 health.local to /etc/hosts
#   2. Appends to system Caddyfile (imports our config)
#   3. Restarts Caddy
#   4. Installs launchd plists for the Next.js server and daily sync
#
# Usage: sudo ./scripts/setup_always_on.sh

set -euo pipefail

if [[ $EUID -ne 0 ]]; then
  echo "Run with sudo: sudo $0" >&2
  exit 1
fi

REAL_USER="${SUDO_USER:-$USER}"
REAL_HOME="$(dscl . -read /Users/$REAL_USER NFSHomeDirectory | awk '{print $2}')"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo "Setting up for user: $REAL_USER"
echo "Project root: $ROOT"
echo ""

# --- 1. /etc/hosts ---
if grep -q "health.local" /etc/hosts; then
  echo "[hosts] health.local already in /etc/hosts — skipping"
else
  echo "127.0.0.1   health.local" >> /etc/hosts
  echo "[hosts] added 127.0.0.1 health.local"
fi

# --- 2. Caddy config ---
SYS_CADDYFILE="/opt/homebrew/etc/Caddyfile"
if [[ -f "$SYS_CADDYFILE" ]]; then
  if grep -q "health.local" "$SYS_CADDYFILE"; then
    echo "[caddy] health.local already in Caddyfile — skipping"
  else
    echo "" >> "$SYS_CADDYFILE"
    cat "$ROOT/Caddyfile" >> "$SYS_CADDYFILE"
    echo "[caddy] appended health.local config to $SYS_CADDYFILE"
  fi
else
  cp "$ROOT/Caddyfile" "$SYS_CADDYFILE"
  echo "[caddy] created $SYS_CADDYFILE from project Caddyfile"
fi

# --- 3. Restart Caddy ---
brew services restart caddy >/dev/null 2>&1 || true
echo "[caddy] restarted"

# --- 4. Install dashboard launchd plist ---
USER_UID="$(id -u "$REAL_USER")"

for PLIST_NAME in com.minho.health-dashboard.plist com.minho.whoop-sync.plist; do
  PLIST_SRC="$ROOT/scripts/$PLIST_NAME"
  PLIST_DST="$REAL_HOME/Library/LaunchAgents/$PLIST_NAME"
  LABEL="${PLIST_NAME%.plist}"

  mkdir -p "$(dirname "$PLIST_DST")"
  cp "$PLIST_SRC" "$PLIST_DST"
  chown "$REAL_USER" "$PLIST_DST"

  sudo -u "$REAL_USER" launchctl bootout "gui/$USER_UID/$LABEL" 2>/dev/null || true
  sudo -u "$REAL_USER" launchctl bootstrap "gui/$USER_UID" "$PLIST_DST"
  sudo -u "$REAL_USER" launchctl enable "gui/$USER_UID/$LABEL"

  echo "[launchd] installed $LABEL"
done

sudo -u "$REAL_USER" launchctl kickstart -k "gui/$USER_UID/com.minho.health-dashboard"
echo "[launchd] dashboard started"

echo ""
echo "Done. Open http://health.local in any browser."
echo ""
echo "Daily sync runs at 7:00 AM (Whoop + screen time + AI briefing)."
echo ""
echo "Logs:"
echo "  tail -f $ROOT/.cache/dashboard.log"
echo "  tail -f $ROOT/.cache/sync.log"
