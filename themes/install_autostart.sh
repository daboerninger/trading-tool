#!/bin/bash
# Themes-Lauf automatisch: Mo–Sa 8:00 und bei jeder Anmeldung (holt verpasste Handelstage nach;
# ist der Stand schon aktuell, beendet sich run.sh sofort). Schlaeft der Mac um 8:00, laeuft der
# Job beim Aufwachen. Entfernen: ./uninstall_autostart.sh
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
LABEL=local.tradingtool-themes
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
mkdir -p "$HOME/Library/LaunchAgents"
DAYS=""
for d in 1 2 3 4 5 6; do DAYS="$DAYS<dict><key>Weekday</key><integer>$d</integer><key>Hour</key><integer>8</integer><key>Minute</key><integer>0</integer></dict>"; done
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>/bin/zsh</string><string>$DIR/run.sh</string></array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>StartCalendarInterval</key><array>$DAYS</array>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$DIR/run.log</string>
  <key>StandardErrorPath</key><string>$DIR/run.log</string>
</dict></plist>
PL
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Autostart eingerichtet (Mo–Sa 8:00 + bei Anmeldung). Log: $DIR/run.log"
