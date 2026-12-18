#!/bin/zsh
# Themes: Konfiguration aus Firestore holen → Koerbe rechnen → Ergebnis hochladen.
# Laeuft per LaunchAgent Mo–Fr 22:30 (verpasst → beim Aufwachen) und bei jeder Anmeldung (holt verpasste Tage nach).
# Von Hand: ./run.sh   ·   erzwingen (gleicher Stand nochmal): ./run.sh --force
# Aus dem Tool: Knopf „Jetzt rechnen“ → firestore.js watch (LaunchAgent local.tradingtool-themes-watch) → run.sh --force
cd "$(dirname "$0")"
NODE="$(command -v node || ls -d $HOME/.nvm/versions/node/*/bin/node 2>/dev/null | sort -V | tail -1)"
TMP="$(mktemp -d -t themes)"
trap 'rm -rf "$TMP"' EXIT
log() { print -- "$(date '+%Y-%m-%d %H:%M:%S') $*"; }
fail() {
  log "FEHLER: $1"
  "$NODE" firestore.js status error "$1" >/dev/null 2>&1
  osascript -e "display notification \"$1\" with title \"Trading Tool · Themes\" subtitle \"Lauf fehlgeschlagen\"" 2>/dev/null
  exit 1
}
# Nur ein Lauf gleichzeitig (8-Uhr-Lauf, Login-Lauf und Knopf im Tool können sich überschneiden)
LOCK="$PWD/.run.lock"
if ! mkdir "$LOCK" 2>/dev/null; then
  if kill -0 "$(cat "$LOCK/pid" 2>/dev/null)" 2>/dev/null; then log "läuft schon – übersprungen"; exit 4; fi
  rm -rf "$LOCK"; mkdir "$LOCK"
fi
print $$ > "$LOCK/pid"
trap 'rm -rf "$TMP" "$LOCK"' EXIT
log "Start"
[ -x "$NODE" ] || fail "node nicht gefunden"
"$NODE" firestore.js export "$TMP/cfg.json" || fail "Export aus Firestore fehlgeschlagen (offline?)"
python3 basket_calc.py --cfg "$TMP/cfg.json" --json "$TMP/res.json" "$@"
rc=$?
if [ $rc -eq 3 ]; then "$NODE" firestore.js status skip "geprüft, kein neuer Handelstag" >/dev/null; log "kein neuer Handelstag – nichts zu tun"; exit 0; fi
[ $rc -eq 0 ] || fail "Rechnung fehlgeschlagen (Yahoo nicht erreichbar?)"
"$NODE" firestore.js upload "$TMP/res.json" || fail "Upload nach Firestore fehlgeschlagen"
N=$(python3 -c "import json;print(len(json.load(open('$TMP/res.json'))['signals_new']))")
if [ "$N" -gt 0 ]; then
  osascript -e "display notification \"$N neue Signale – Reiter Themes\" with title \"Trading Tool · Themes\"" 2>/dev/null
fi
log "fertig"
