#!/usr/bin/env bash
set -euo pipefail

LABEL="com.local.better-lyrics-gen"
PROJ_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PLIST_PATH="$HOME/Library/LaunchAgents/${LABEL}.plist"
LOG_PATH="$HOME/Library/Logs/better-lyrics-gen.log"
BIN_PATH="$PROJ_DIR/.venv/bin/lyrics-gen"

if [ ! -x "$BIN_PATH" ]; then
  echo "Error: $BIN_PATH not found. Run 'uv sync' in $PROJ_DIR first." >&2
  exit 1
fi

mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"

cat <<EOF > "$PLIST_PATH"
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>${LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>${BIN_PATH}</string>
    <string>serve</string>
    <string>--no-open</string>
    <string>--host</string>
    <string>127.0.0.1</string>
    <string>--port</string>
    <string>8765</string>
  </array>
  <key>WorkingDirectory</key>
  <string>${PROJ_DIR}</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>${PROJ_DIR}/.venv/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>${LOG_PATH}</string>
  <key>StandardErrorPath</key>
  <string>${LOG_PATH}</string>
</dict>
</plist>
EOF

UID_NUM="$(id -u)"
launchctl bootout "gui/${UID_NUM}/${LABEL}" 2>/dev/null || true

# Stop any leftover manual `lyrics-gen serve` holding port 8765 so launchd can take over cleanly.
pkill -f "lyrics-gen serve" 2>/dev/null || true
sleep 0.5

launchctl bootstrap "gui/${UID_NUM}" "$PLIST_PATH"
launchctl kickstart -k "gui/${UID_NUM}/${LABEL}"

echo "Installed and started LaunchAgent: ${LABEL}"
echo "  Plist: ${PLIST_PATH}"
echo "  Logs:  ${LOG_PATH}"
echo "  URL:   http://127.0.0.1:8765"
