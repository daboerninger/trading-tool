# IBKR-Brücke (Trading Tool → TWS)

Legt die Order aus dem Rechner („An TWS senden") in **TWS** als Bracket-Order an:
Kauf STP LMT (DAY) + angehängter Stopp STP (GTC). **transmit=False** — die Order
erscheint im TWS-Orderfenster, geht aber erst an die Börse, wenn du dort „Übermitteln" klickst.

## Einmalig in TWS
Datei → Globale Konfiguration → API → Einstellungen:
- ActiveX- und Socket-Clients aktivieren ✅
- Schreibgeschützte API ⬜
- Nur Verbindungen vom lokalen Host zulassen ✅
- Socket Port: Paper 7497 · Live 7496

## Start
Läuft automatisch ab der Mac-Anmeldung (LaunchAgent `local.ibkr-bridge`, Log `bridge.log`).
Sie erkennt selbst, welches TWS läuft (Port 7497 oder 7496) und ob es Paper oder Live ist
(Paper-Konten beginnen mit „D"). Das Tool zeigt den Modus unter dem Knopf und in der Rückfrage.

    ./install_autostart.sh     # Autostart einrichten
    ./uninstall_autostart.sh   # Autostart entfernen (z. B. bei Workflow-Wechsel)
    ./start.sh --dry-run       # manuell, ohne TWS, nur prüfen (Autostart vorher beenden)

## Startzeit („Kauf gültig ab")
Im Rechner über dem Knopf „An TWS senden" — Eingabe in **US-Ostküstenzeit (ET)**, z. B. `09:40`
(Knöpfe +10′ = 09:40, +30′ = 10:00). Die Brücke setzt daraus an der Kauforder das TWS-Feld
**Good After Time** (`YYYYMMDD HH:MM:SS US/Eastern`), der Kauf ist vorher inaktiv. Der Stopp hängt
am Kauf und wird ohnehin erst nach dessen Ausführung scharf. Leer = sofort ab Börseneröffnung.
Warum ET und nicht MEZ: Europa und die USA stellen die Uhr an verschiedenen Tagen um — „Open + 10 Min"
ist immer 09:40 ET, aber nicht immer 15:40 MEZ. Datum = heutiger US-Handelstag (nach 16:00 ET bzw.
am Wochenende der nächste Wochentag; US-Feiertage kennt die Brücke nicht).

## 3-Stopp-Modell (seit 8.12.2026, optional)
Schalter „3-Stopp-Modell" im Rechner über „An TWS senden" (wird lokal gemerkt). Dann hängt die Brücke
statt eines Stopps bis zu **drei Verkaufs-Stopps (STP, GTC)** mit eigener Stückzahl an den Kauf:
−1R (= harter Stopp), −0,66R, −0,33R — Preise wie `stopp_066r` / `stopp_033r` der Position.
Bewusst **ohne OCA-Gruppe**: jeder Block wird für sich ausgelöst (3-Block-Modell, `trading_rules.json`
→ `day_structure_derisking`).
Vorschlag der Stückzahlen: Drittel, Rest zuerst auf die weiteren Stopps (5 → 2/2/1, 4 → 2/1/1,
2 → 1/1/0, 1 → 1/0/0); im Rechner überschreibbar, „Vorschlag" setzt zurück. Die Zeile darunter zeigt
den Verlust, wenn alle Blöcke ausgelöst werden.
Die Brücke lehnt ab: Summe ≠ Stückzahl, ein Stopp über dem Trigger oder unter dem harten Stopp,
mehr als drei Stopps, Kombination mit Stopp-Limit.
⚠️ **Teilausführung des Kaufs mit mehreren Stopps vor dem ersten Live-Einsatz im Paper-Konto testen**
— bei einem einzelnen Stopp passt TWS die Stückzahl an, bei mehreren ist das nicht geprüft.
Test ohne TWS: `python3 bridge.py --dry-run --http-port 8766 --allow-origin http://localhost:8777`.

## Sicherungen
Abgelehnt wird: Stopp ≥ Trigger, Limit > 1 % über Trigger, Stopp > 8 % unter Trigger,
Positionswert über der Kapitalgrenze aus dem Rechner, Modus im Tool ≠ verbundenes TWS, fremde Webseiten (nur Trading Tool).
