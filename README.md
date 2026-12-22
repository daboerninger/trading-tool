# Trading Tool

Persönliches Trading-Tool (Positions-Tracking, Stats, Journal, Rechner) für Daniel.
Live: https://trading-tool-181ce.web.app · Firebase-Projekt `trading-tool-181ce`.

---

## ⚠️ Wichtigste Regel für Änderungen

**Der gesamte App-Code ist inline in `index.html`**: CSS im `<style>`, die App in einem `<script type="module">` (~3.450 Zeilen, Stand 4.12.2026). Firebase 10.8 und Chart.js kommen vom CDN, es gibt keinen Build-Schritt.

Weitere Dateien:
- `ibkr_bridge/` — lokale Brücke zur TWS (`http://127.0.0.1:8765`), siehe dortige README.
- `themes/` — lokale Berechnung der Sub-Theme-Körbe (siehe unten).
- `_archiv/` — die allererste Version und die alte Positions-Sizing-CSV. Nur lokal (in `.gitignore`), wird nicht deployt.

Der Login läuft per `signInWithPopup`, ein `redirect.html` gibt es nicht mehr.

### Aufbau der Oberfläche (seit 4.12.2026)
Reiter: **Themes │ Positionen │ Kandidaten · Rechner │ Journal · Stats** (Positionen seit 8.12.2026 an zweiter Stelle). Startseite ist seit 5.12.2026 Themes (vorher Positionen).
- Reiterwechsel über `activateTab`; bereits geöffnete Reiter werden beim Wechsel neu gerendert (kein „Aktualisieren“-Knopf).
- Meldungen über `showToast(msg, type, action)`; Fehler bleiben 6 s, mit Aktion (z. B. Rückgängig) 8 s.
- Speichern und Löschen laufen über `syncTrack`; die Topbar zeigt den Sync-Stand (synchron / ausstehend / Fehler).
- Farben nur über die CSS-Variablen (`--card`, `--card2`, `--accent`, `--green`, `--red`, `--amber`); die Chart-Farben (`CH`) werden daraus gelesen.
- Edge-Schwelle `EDGE_SCHWELLE = 4`; 1–3 Edges gelten als Pilot.
- Hintergrund der Änderungen: `../research/trading_tool_usability_2026-12-04.md`.

---

## Firestore-Struktur (verifiziert)

**Auth-UID (Daniel):** `OPfY8xdywLTU9wqWFwmtLRl7YFr2` · Google-Auth (`signInWithPopup`).

Alle Collections liegen als **Subcollections unter `users/{uid}/`** — NIE top-level (die sind leer!):

```
users/OPfY8xdywLTU9wqWFwmtLRl7YFr2/positions/{docId}   status: 'offen'
users/OPfY8xdywLTU9wqWFwmtLRl7YFr2/trades/{docId}      status: 'closed'   (abgeschlossenes Archiv)
users/OPfY8xdywLTU9wqWFwmtLRl7YFr2/kandidaten/{docId}
users/OPfY8xdywLTU9wqWFwmtLRl7YFr2/passes/{docId}
users/OPfY8xdywLTU9wqWFwmtLRl7YFr2/settings/{depot|review_notes}
```

**Status-Konvention:** offene Positionen = `positions` mit `status:'offen'` (deutsch). Geschlossene Trades = `trades` mit `status:'closed'` (englisch). Nicht verwechseln.

### Storage-Architektur
- **localStorage** (`tt_positions`, `tt_trades`, …) = primärer Lese-Cache der App.
- **Firestore** = autoritativer Sync-Speicher; bei App-Start Firestore → localStorage gespiegelt.
- Der Stats-Tab rechnet aus localStorage (`LS.get(KEY_TRADES)`).

---

## Daten-Schema (Kernfelder)

**positions / trades** teilen sich weitgehend die Felder:
`ticker, entry, kaufdatum, aktien, stopp_hard, stopp_066r, stopp_033r, stopp_breakeven, stopp_aktuell, oneR, risk_pct, risk_eur, edge_count, setup_grad, theme, fomo, modus, kurs_aktuell, teilverkäufe[], status, updated_at`

Bei geschlossenen `trades` zusätzlich: `exit_datum, exit_kurs, exit_grund, pnl_abs, pnl_r, haltedauer, lernpunkt`.

### ⚠️ Feld-Gotcha
- **`oneR` ist NICHT R in $** — es ist der **+1R-Kurszielpreis** (= entry + R). Das echte R = `entry − stopp_hard`.
- `modus` (A/B) = Trail-Modus für den Stop-Trail-Prozess (von `/setupanalyse` gesetzt, von `/trail` gelesen).

---

## Admin-SDK-Zugriff (Skripte / Skills)

Service Account: `/Users/dgaubinger/Dev/Trading/trading-tool-181ce-firebase-adminsdk-fbsvc-e37af9bb04.json`

```js
const admin = require('.../node_modules/firebase-admin');
const sa = require('.../trading-tool-181ce-firebase-adminsdk-fbsvc-e37af9bb04.json');
admin.initializeApp({ credential: admin.credential.cert(sa) });
const db = admin.firestore();
const UID = 'OPfY8xdywLTU9wqWFwmtLRl7YFr2';
await db.collection('users').doc(UID).collection('positions').get();   // offene Positionen
```

## Zugehörige Claude-Skills
`/trail` (Stop nachziehen), `/entryline` & `/exitline` (TV-Linien), `/review` (Post-Trade-Analyse) — alle lesen die Subcollection oben. Details im Memory `reference_trading_skills`.

## Deploy
`firebase deploy --only hosting`. Braucht echtes Terminal-Login. no-cache-Header sind in `firebase.json` gesetzt.
Die `ignore`-Liste dort hält `.md`, `.json`, `.csv`, `_archiv/`, `ibkr_bridge/` und `themes/` vom Hosting fern. Neue Dateitypen im Ordner vorher dort prüfen.

---

## Reiter Themes (seit 4.12.2026)

Sub-Theme-Körbe unterhalb der Theme-ETFs: Scatter, Rangliste, Signale mit Rückblick, Schlagzeilen, Pflege.
Die Rechnung läuft **lokal** (der Browser darf Yahoo nicht direkt abfragen), das Tool liest nur Firestore.

- `themes/run.sh` — Export aus Firestore → `basket_calc.py` (Yahoo-Tagesbars, nur abgeschlossene Handelstage) → Upload. `--force` rechnet denselben Stand neu.
- **Automatisch:** LaunchAgent `local.tradingtool-themes`, Mo–Fr 22:30 nach US-Schluss (schläft der Mac, läuft er beim Aufwachen) und bei jeder Anmeldung (holt verpasste Tage nach, beendet sich sofort, wenn nichts Neues da ist). Einrichten/Entfernen: `themes/install_autostart.sh` / `themes/uninstall_autostart.sh`. Log: `themes/run.log`. Fehler → Mac-Mitteilung + roter Status im Reiter.
- **Von Hand aus dem Tool:** Knopf „Jetzt rechnen“ oben rechts im Reiter Themes. Er schreibt `themes/request`; der Dienst `local.tradingtool-themes-watch` (`node firestore.js watch`, hört per Snapshot-Listener zu, kein Polling) startet `run.sh --force` und meldet Fortschritt und Ergebnis zurück. Danach lädt der Reiter neu. Antwortet der Mac nicht binnen 20 s, nennt das Tool den Terminal-Befehl. Anfragen älter als 15 Minuten verfallen. Wird mit `themes/install_autostart.sh` eingerichtet. Log: `themes/watch.log`.
- **Selbst aktualisieren:** Ein offener Reiter lauscht auf `themes/status` (klein, im selben Batch wie `themes/latest` geschrieben) und lädt die Daten nach, sobald `gerechnet` neuer ist als das geladene `updated_at`. Ansicht, Suche, Häkchen und Scrollstand bleiben. Bei ungespeicherten Eingaben in der Pflege erscheint stattdessen „Neue Daten anzeigen“.
- **Diagramm mit vier Feldern (Voreinstellung):** x = 1M, y = 1W gegen den QQQ. Oben rechts „Führt weiter“, oben links „Holt auf“, unten rechts „Lässt nach“, unten links „Fällt zurück“. Punktfarbe = letzte Woche (grün vor, rot hinter dem QQQ), Deckkraft = Anteil über 50 SMA, Auswahl mit gelbem Rand. Andere Achsen bleiben wählbar, dann ohne Feldnamen.
- **Wochenkarte** (Umschalter über dem Diagramm): je Korb acht nicht überlappende Wochen gegen den QQQ, kräftiger = deutlicher; am Handy vier. Geht mit dem Tagesregler mit, Klick wählt den Korb. Rangliste und Karte sind nach 1M sortiert.
- **Tagesregler:** Knöpfe ‹ › (1 Handelstag), « » (5 Handelstage) und „Heute“; Tastatur ← → (Umschalt = 5 Tage), Pos1/Ende, solange kein Eingabefeld aktiv ist.
- **Wochenblick:** Karte oben im Reiter Themes, am Wochenende aufgeklappt. Sie zeigt die letzten 5 Handelstage: stärkste und schwächste Sub-Themes nach 1W rel. QQQ, dazu Δ 1M und Δ Anteil über 50 SMA gegenüber dem Schluss vor der Woche, neue Signale der Woche und Rückblicke (+5/+10/+20 T), die in der Woche fertig wurden. Klick öffnet das Korb-Detail.
- **Korb-Vorschlag:** Die Suche im Reiter Themes zeigt bei einem Ticker ohne Korb den Knopf „Korb vorschlagen“. Er schreibt `themes/classify`; derselbe Dienst startet `themes/classify.py TICKER` (60 s Limit) und schreibt das Ergebnis zurück. Zwei Signale: Korrelation der Tagesrenditen **relativ zum QQQ** über 60 Bars gegen jeden Korb-Median (Referenz `themes/classify_ref.json`, schreibt jeder Lauf von `basket_calc.py`) und Yahoo-Branche gegen die Branchen der Korb-Mitglieder (Cache `themes/industry_cache.json`). Vorschlag nur bei Korrelation ≥ 0,30 **und** mindestens einem Drittel gleicher Branche; „nur Kurs“ ab 0,65, „nur Branche“ (junges Listing, < 30 Bars) ab der Hälfte. Sonst „Kein Korb passt“. Hinzufügen geht direkt aus dem Vorschlag. Ein Ticker darf in mehreren Körben stecken: Die Suche bietet auch bei Treffern „Weiterem Korb hinzufügen“ und „Weiteren Korb vorschlagen“ an; Körbe, in denen er schon ist, vergleicht `classify.py` nicht (zirkulär). Neu zugewiesene Körbe stehen bis zum nächsten Lauf als „neu · ab nächstem Lauf“ mit × zum Zurücknehmen da; Rückgängig im Toast (8 s) oder × in derselben Sitzung stellt auch das alte „seit“ wieder her.
- `run.sh` sperrt sich gegen parallele Läufe (`themes/.run.lock`, Exit-Code 4 = läuft schon).
- `themes/baskets.json`, `themes/news.json` — nur **Startwerte** (`node themes/firestore.js seed`). Gepflegt wird im Tool; jede Änderung eines Korbs setzt sein `seit`-Datum neu. Lokale Sicherung bei jedem Lauf: `themes/config_backup.json`.

```
users/{uid}/settings/themes_config   { themes: {Theme: {Sub: {seit, t:[…]}}}, rules }
users/{uid}/settings/themes_news     { items: {Sub: [{d, t, src, status}]} }
users/{uid}/themes/latest | status | request | classify | {YYYY-MM-DD}
users/{uid}/theme_signals/{Stand_korb_regel}   { members (eingefroren), werte, forward: {5,10,20}, rueckschau }
```
