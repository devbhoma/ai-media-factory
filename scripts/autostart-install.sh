#!/bin/bash
# on: the app starts at every login and starts again when it stops. off: takes that away again.
set -eu
root="$(cd "$(dirname "$0")/.." && pwd)"
agents="$HOME/Library/LaunchAgents"
logs="$HOME/Library/Logs/ai-media-factory"
mkdir -p "$agents" "$logs"
for part in ollama backend frontend; do
  label="local.ai-media-factory.$part"
  file="$agents/$label.plist"
  launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
  if [ "${1:-}" = off ]; then rm -f "$file"; echo "$part: automatic start is off"; continue; fi
  cat > "$file" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$label</string>
  <key>ProgramArguments</key>
  <array><string>/bin/bash</string><string>$root/scripts/autostart.sh</string><string>$part</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>ProcessType</key><string>Interactive</string>
  <key>StandardOutPath</key><string>$logs/$part.log</string>
  <key>StandardErrorPath</key><string>$logs/$part.log</string>
</dict>
</plist>
PLIST
  plutil -lint -s "$file"
  for _ in 1 2 3 4 5; do launchctl bootstrap "gui/$(id -u)" "$file" 2>/dev/null && break; sleep 1; done
  launchctl print "gui/$(id -u)/$label" >/dev/null && echo "$part: automatic start is on"
done
