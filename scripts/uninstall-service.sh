#!/usr/bin/env bash
set -euo pipefail

LABEL="com.local.better-lyrics-gen"
PLIST_PATH="$HOME/Library/LaunchAgents/${LABEL}.plist"
UID_NUM="$(id -u)"

launchctl bootout "gui/${UID_NUM}/${LABEL}" 2>/dev/null || true
rm -f "$PLIST_PATH"

echo "Stopped and removed LaunchAgent: ${LABEL}"
