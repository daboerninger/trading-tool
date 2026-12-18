#!/bin/bash
# Themes-Lauf automatisch: Mo–Fr 22:30 (nach US-Schluss 16:00 ET, auch in den DST-Wochen) und bei jeder
# Anmeldung (holt verpasste Handelstage nach; ist der Stand schon aktuell, beendet sich run.sh sofort).
# Schlaeft der Mac um 22:30, laeuft der Job beim Aufwachen, also am naechsten Morgen. Bis 18.12.2026: Mo–Sa 8:00. Entfernen: ./uninstall_autostart.sh
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
# bootout arbeitet asynchron: erst weiter, wenn der alte Dienst wirklich weg ist (sonst „Bootstrap failed: 5“, 18.12.2026)
reload() {
  launchctl bootout "gui/$(id -u)/$1" 2>/dev/null || true
  for _ in {1..50}; do launchctl print "gui/$(id -u)/$1" >/dev/null 2>&1 || break; sleep 0.2; done
  launchctl bootstrap "gui/$(id -u)" "$2"
}
LABEL=local.tradingtool-themes
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
mkdir -p "$HOME/Library/LaunchAgents"
DAYS=""
for d in 1 2 3 4 5; do DAYS="$DAYS<dict><key>Weekday</key><integer>$d</integer><key>Hour</key><integer>22</integer><key>Minute</key><integer>30</integer></dict>"; done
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
reload "$LABEL" "$PLIST"

# Knopf „Jetzt rechnen“: firestore.js watch dauerhaft, Neustart bei Absturz oder Verbindungsabbruch
NODE="$(command -v node || ls -d $HOME/.nvm/versions/node/*/bin/node 2>/dev/null | sort -V | tail -1)"
[ -x "$NODE" ] || { echo "node nicht gefunden"; exit 1; }
WLABEL=local.tradingtool-themes-watch
WPLIST="$HOME/Library/LaunchAgents/$WLABEL.plist"
cat > "$WPLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$WLABEL</string>
  <key>ProgramArguments</key><array><string>$NODE</string><string>$DIR/firestore.js</string><string>watch</string></array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>$(dirname "$NODE"):/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string></dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>$DIR/watch.log</string>
  <key>StandardErrorPath</key><string>$DIR/watch.log</string>
</dict></plist>
PL
reload "$WLABEL" "$WPLIST"
echo "Autostart eingerichtet (Mo–Fr 22:30 + bei Anmeldung/Aufwachen) und Dienst für „Jetzt rechnen“. Logs: $DIR/run.log, $DIR/watch.log"
