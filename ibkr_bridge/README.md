# IBKR-Brücke (Trading Tool → TWS)

Legt die Order aus dem Rechner („An TWS senden") in **TWS** als Bracket-Order an:
Kauf STP LMT (DAY) + angehängter Stopp STP (GTC). **transmit=False** — die Order
erscheint im TWS-Orderfenster, geht aber erst an die Börse, wenn du dort „Übermitteln" klickst.

**Prüfbericht mit offenen Befunden und Checkliste für den ersten Live-Kauf:**
`../../research/ibkr_bruecke_pruefung_2026-12-25.md` (vor Änderungen an der Brücke lesen).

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
ist immer 09:40 ET, aber nicht immer 15:40 MEZ. Datum = heutiger US-Handelstag, nach Börsenschluss der nächste.
Wochenenden, NYSE-Feiertage und verkürzte Tage (Schluss 13:00 ET) berechnet `us_calendar.py`; außerplanmäßige
Schließungen kennt sie nicht. Eine Order am vorgesehenen Tag übermitteln: Später ist die Startzeit schon vorbei.

## 3-Stopp-Modell — Variante 1: getrennte Käufe (Standard seit 23.12.2026)
Je Block legt die Brücke einen **eigenen Kauf mit genau einem angehängten Stopp** an (`orders.py`), alles
nicht übermittelt. Beispiel 2 Stück: Kauf 1 mit Stopp −1R, Kauf 1 mit Stopp −0,66R; Trigger, Limit und Startzeit gleich.
- **In TWS alle Käufe übermitteln** (2 bzw. 3 statt einem). Danach liegt alles bei IBKR, Mac und TWS dürfen aus sein.
- Die Stückzahl passt von selbst: TWS gibt einem angehängten Stopp immer die Stückzahl seines Kaufs.
- Es kann nur ein Teil der Käufe ausgeführt werden (Limit). Beim Erfassen im Tool die Stückzahl prüfen.
- Scheitert das Anlegen mittendrin, storniert die Brücke die schon angelegten Orders. Bestätigt TWS das nicht für
  jede, nennt die Meldung die Nummern: diese in TWS von Hand löschen.
- ⚠️ **Live noch ungetestet:** nach dem ersten Kauf prüfen, ob jeder Stopp seine Stückzahl und keine gemeinsame OCA-Gruppe hat.
- Zurück zu Variante B: Brücke mit `--one-buy` starten.

## Konzept: Käufe, Stopps und Gebühren (25.12.2026)
**Standard ist Variante 1 mit dem IBKR-Tarif „Gestaffelt" (Tiered).** Ein Kauf pro Block: 1 Stück = 1 Kauf,
2 Stück = 2 Käufe, ab 3 Stück = 3 Käufe.

| Kaufwert der Position | 1 Kauf, Fixed | 3 Käufe, Fixed | 3 Käufe, Tiered |
|---|---|---|---|
| bis 100 $ | 1 % | 1 % | 1 %, höchstens 1,05 $ |
| 150 $ | 1,00 $ | 1,50 $ | 1,05 $ |
| 200 $ | 1,00 $ | 2,00 $ | 1,05 $ |
| ab 300 $ | 1,00 $ | 3,00 $ | 1,05 $ |

- Fixed: mind. 1,00 $ pro Order. Tiered: mind. 0,35 $ pro Order, dazu Börsen- und Clearinggebühren (bei kleinen
  Stückzahlen geschätzt wenige Cent). Beide höchstens 1 % des Orderwerts. Beispiele für drei gleich große Blöcke.
- Der Unterschied entsteht nur beim Kauf; die Block-Stopps lösen in beiden Varianten einzeln aus.
- **Warum nicht ein Kauf (Variante B):** Die Aufteilung braucht Mac, TWS und Brücke. Am 23.12. kam sie ohne
  TWS-Verbindung erst 3 h 46 min (SPCX) bzw. 2 h 03 min (TENB) nach dem Kauf. Bis dahin gilt für alle Stück −1R
  statt im Schnitt rund −0,66R (drei gleiche Blöcke).
- **Tarif:** am 25.12.2026 auf Tiered umgestellt, wirksam voraussichtlich ab 28.12., spätestens 29.12. Tiered gilt nur
  für SMART-Orders; die Brücke sendet über SMART.
- **Rückfallebene:** Hat nach dem ersten echten Kauf ein Stopp die falsche Stückzahl oder liegen Stopps in einer
  gemeinsamen OCA-Gruppe, auf Variante B (`--one-buy`) umstellen. Dann müssen Mac und TWS in der US-Handelszeit laufen.
- R und P&L bleiben brutto, Gebühren fließen dort nicht ein.

Quelle: https://www.interactivebrokers.ie/en/pricing/commissions-stocks.php?region=americas (Stand 24.12.2026)

## 3-Stopp-Modell — Variante B (10.12.–23.12.2026, nur noch mit `--one-buy`)
Schalter „3-Stopp-Modell" im Rechner über „An TWS senden" (wird lokal gemerkt). Blöcke: −1R (= harter Stopp),
−0,66R, −0,33R; Stückzahl-Vorschlag Drittel, Rest zuerst auf die tieferen Stopps (5 → 2/2/1), überschreibbar.

**Warum nicht mehr drei angehängte Stopps:** TWS gibt angehängten Stopps immer die Stückzahl der Kauforder und
legt mehrere in eine **OCA-Gruppe (Typ 3)** — aus 1/1/1 wurde bei AZTA am 9.12. 3/3/3, der engste Stopp hätte
alles verkauft. Von Hand auf 1/1/1 korrigiert, kürzt der erste Fill die anderen auf 0 → ungeschützte Stück.

**Ablauf jetzt:**
1. Die Brücke legt den Kauf plus **einen** angehängten Stopp über **alle** Stück am −1R-Stopp an (nicht
   übermittelt — du übermittelst wie bisher) und merkt sich die Blöcke in `plans.json`.
2. Ab dem Fill schützt dieser Stopp jedes Stück, auch wenn Laptop/TWS/Brücke nicht laufen.
3. Sieht die Brücke den Fill (alle 10 s, solange ein Plan wartet), teilt sie auf **und übermittelt selbst**:
   zuerst den −1R-Stopp auf seinen Block verkleinern, dann −0,66R / −0,33R als eigenständige STP-GTC-Orders
   ohne OCA. Nie liegen mehr Stück in Stopps als im Depot.
4. Kontrolle über eine eigene Nur-Lese-Verbindung (clientId 67): Stückzahlen, aktiv, keine OCA-Gruppe.
   Passt etwas nicht → Rückbau auf einen Stopp über alles, Eintrag im Log.

**Freigabe Daniel 10.12.2026:** nur diese Schutz-Stopps, nur zu den mitgesendeten Preisen. Keine Käufe,
keine Preisänderungen, kein Nachziehen.

| Fall | Verhalten |
|---|---|
| Teilausführung | wartet, bis der Kauf zu ist; teilt dann die gekauften Stück auf |
| Kauf verfällt / storniert | Plan „verfallen", nichts passiert |
| Laptop/TWS aus beim Fill | −1R-Stopp über alles schützt; Aufteilung beim nächsten Verbinden |
| Kurs schon unter einem Block | dieser Block bleibt beim −1R-Stopp (nie sofort verkaufen) |
| kein Echtzeitkurs (Abo, nachts) | Aufteilung wartet |
| Depot zeigt weniger als gekauft | 5 Min. warten, dann „abgebrochen", nichts angefasst |
| Stopp von Hand geändert / ausgelöst | „abgebrochen", nichts angefasst |

Ausschalten: Brücke mit `--no-split` starten — dann bleibt es bei einem Stopp über alles.
Offene Pläne: `/status` (Feld `plans_waiting`) oder `plans.json`. Tests: `.venv/bin/python -m unittest test_splitter -v`.
⚠️ **Vor dem ersten Live-Einsatz im Paper-Konto testen** (voller Fill und Teilausführung).
Test ohne TWS: `python3 bridge.py --dry-run --http-port 8766 --allow-origin http://localhost:8777`.

## Sicherungen
Abgelehnt wird: Stopp ≥ Trigger, Limit > 1 % über Trigger, Stopp > 8 % unter Trigger,
Positionswert über der Kapitalgrenze aus dem Rechner, Modus im Tool ≠ verbundenes TWS, fremde Webseiten (nur Trading Tool).

**Doppelt senden:** Je Titel und Konto (Paper/Live) nimmt die Brücke nur einen Kauf pro Handelstag an und merkt ihn in
`sent.json`. Der Eintrag entsteht vor dem Anlegen, die Sperre greift also auch nach „Keine Antwort“. Das Tool fragt
dann nach, ob trotzdem angelegt werden soll. Blieb ein Abbruch unbestätigt, gilt die Sperre auch über den Tag hinaus.

Tests: `.venv/bin/python -m unittest test_orders test_splitter test_calendar test_sent test_bridge -v`.
