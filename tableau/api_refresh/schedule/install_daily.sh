#!/usr/bin/env bash
# Install a macOS launchd job that refreshes the Tableau CSVs every day at 08:00 local time
# (npm registry + OSV -> local SQLite -> tableau/extracts). If the Mac is asleep at 08:00,
# launchd runs the job when it wakes up.
#
# Usage (from the repo root):  bash tableau/api_refresh/schedule/install_daily.sh
# Run once now:                launchctl kickstart gui/$(id -u)/com.sscri.refresh-csv
# Log:                         tail -f ~/.sscri/logs/refresh.log
# Remove:                      bash tableau/api_refresh/schedule/install_daily.sh --remove
# Other time:                  HOUR=9 MINUTE=30 bash tableau/api_refresh/schedule/install_daily.sh
# Without Azure (npm + OSV):   SOURCE=api bash tableau/api_refresh/schedule/install_daily.sh
#   (reads AZURE_SQL_CONNECTION_STRING from chatbot/.env; override with ENV_FILE=/path/.env)
#
# The scripts, Python venv and downloads are copied to ~/.sscri (outside iCloud: iCloud syncs and
# evicts files in Mobile Documents, which breaks a venv there). Only the finished CSV/.hyper files
# are written to tableau/extracts in the repo, which is where the Tableau workbook reads them.
# Re-run this installer after changing anything in tableau/api_refresh/scripts.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/.." && pwd)"
LABEL="com.sscri.refresh-csv"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOCAL="$HOME/.sscri"

if [ "${1:-}" = "--remove" ]; then
  launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
  rm -f "$PLIST"; echo "Removed $LABEL"; exit 0
fi

OUT="${OUT:-$(cd "$ROOT/.." && pwd)/extracts}"
HOUR="${HOUR:-8}"; MINUTE="${MINUTE:-0}"
SOURCE="${SOURCE:-azure}"                                       # azure (default) or api (npm + OSV, no Azure)
EVIDENCE="${EVIDENCE-$(cd "$ROOT/../.." && pwd)/evidence}"   # manifest + log excerpt + summary per day; EVIDENCE= to skip
REPO="$(cd "$ROOT/../.." && pwd)"
FRESHNESS_SCRIPT="${FRESHNESS_SCRIPT-$REPO/chatbot/scripts/check_freshness.py}"   # FRESHNESS_SCRIPT= to skip
# Python with the chatbot's packages: chatbot/.venv if there is one, else the python3 on PATH now.
if [ -z "${FRESHNESS_PY:-}" ]; then
  if [ -x "$REPO/chatbot/.venv/bin/python" ]; then FRESHNESS_PY="$REPO/chatbot/.venv/bin/python"; else FRESHNESS_PY="$(command -v python3)"; fi
fi
ENV_FILE="${ENV_FILE:-$(cd "$ROOT/../.." && pwd)/chatbot/.env}"  # AZURE_SQL_CONNECTION_STRING, azure only
mkdir -p "$LOCAL/logs" "$LOCAL/app" "$HOME/Library/LaunchAgents"
rm -rf "$LOCAL/app/scripts"
cp -R "$ROOT/scripts" "$LOCAL/app/scripts"
find "$LOCAL/app/scripts" -name __pycache__ -prune -exec rm -rf {} +

# launchd starts with a minimal PATH, so keep the current one (python3, node, npm).
cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>-c</string>
    <string>echo "=== \$(date) start ===" &amp;&amp; bash "$LOCAL/app/scripts/refresh_csv_from_api.sh" &amp;&amp; date &gt; "$LOCAL/logs/last_success" &amp;&amp; echo "=== \$(date) ok ==="</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key><string>$PATH</string>
    <key>VENV</key><string>$LOCAL/venv</string>
    <key>WORK</key><string>$LOCAL/work</string>
    <key>OUT</key><string>$OUT</string>
    <key>SOURCE</key><string>$SOURCE</string>
    <key>ENV_FILE</key><string>$ENV_FILE</string>
    <key>EVIDENCE</key><string>$EVIDENCE</string>
    <key>FRESHNESS_SCRIPT</key><string>$FRESHNESS_SCRIPT</string>
    <key>FRESHNESS_PY</key><string>$FRESHNESS_PY</string>
  </dict>
  <key>StartCalendarInterval</key>
  <dict><key>Hour</key><integer>$HOUR</integer><key>Minute</key><integer>$MINUTE</integer></dict>
  <key>StandardOutPath</key><string>$LOCAL/logs/refresh.log</string>
  <key>StandardErrorPath</key><string>$LOCAL/logs/refresh.log</string>
</dict>
</plist>
PLIST
plutil -lint "$PLIST" >/dev/null

launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
printf 'Installed %s (source: '"$SOURCE"'): every day %02d:%02d\n  Output: %s\n  Log:    %s\n' "$LABEL" "$HOUR" "$MINUTE" "$OUT" "$LOCAL/logs/refresh.log"
[ -n "$EVIDENCE" ] && echo "  Evidence: $EVIDENCE/YYYY-MM-DD/"
echo "Run once now:  launchctl kickstart gui/$(id -u)/$LABEL"
