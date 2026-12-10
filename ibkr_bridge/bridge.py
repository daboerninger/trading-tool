"""Brücke Trading Tool → TWS (16.11.2026).

Nimmt eine Order aus dem Trading Tool entgegen und legt sie in TWS als
Bracket-Order an — mit transmit=False. Die Order erscheint im TWS-Orderfenster,
geht aber NICHT an die Börse. Übermitteln musst du selbst in TWS.
Einzige Ausnahme (Variante B, 10.12.2026): nach dem Fill übermittelt die Brücke die
Block-Stopps des 3-Stopp-Modells selbst (splitter.py). Ausschalten: --no-split.

Start:   ./start.sh            (erkennt selbst, welches TWS läuft: Paper 7497 oder Live 7496)
         ./start.sh --port 7497  (nur diesen Port)
         ./start.sh --dry-run  (ohne TWS: prüft nur und zeigt, was angelegt würde)
Normalerweise startet sie automatisch mit dem Mac (install_autostart.sh).

PAPER oder LIVE wird am Konto erkannt (Paper-Konten beginnen mit „D“), nicht am Port.
Das Tool schickt mit, welchen Modus es angezeigt hat (expect_mode); passt der
nicht zum verbundenen TWS, wird abgelehnt.

Das Trading Tool schickt per POST an http://127.0.0.1:8765/order:
  {"ticker": "DOCU", "shares": 12, "trigger": 81.40, "limit": 81.60,
   "stop": 79.10, "stop_limit": null, "max_notional": 450, "start_et": "09:40"}
stops (optional, 3-Block-Modell) = Liste [{"price": 79.10, "qty": 4}, ...]; Summe = shares,
alle unter dem Trigger, keiner unter dem harten Stopp "stop".
⭐ Variante B (10.12.2026): TWS gibt angehängten Stopps immer die volle Stückzahl und legt
mehrere in eine OCA-Gruppe (AZTA 9.12.). Deshalb hängt die Brücke nur EINEN Stopp über alle
Stück an "stop" (−1R) und merkt sich die Blöcke in plans.json. Nach dem Fill teilt sie selbst
auf und ÜBERMITTELT die Block-Stopps (splitter.py) — Freigabe Daniel 10.12.2026, nur Schutz-Stopps.
start_et (optional) = Uhrzeit in US-Ostküstenzeit, ab der der Kauf aktiv wird
(TWS „Good After Time“). Leer = sofort ab Börseneröffnung.
"""
import argparse
import json
import math
import sys
import threading
import time as clock
from datetime import datetime, time, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

HOST, HTTP_PORT = "127.0.0.1", 8765
# Seiten, die die Brücke ansprechen dürfen (Trading Tool + lokale Tests).
ALLOWED_ORIGINS = {
    "https://trading-tool-181ce.web.app", "https://trading-tool-181ce.firebaseapp.com",
    "https://daboerninger.github.io",
    "http://localhost:5000", "http://127.0.0.1:5000",
    "http://localhost:8080", "http://127.0.0.1:8080",
}

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, help="nur diesen TWS-Port versuchen (sonst 7497, dann 7496)")
ap.add_argument("--dry-run", action="store_true", help="ohne TWS, nur prüfen")
ap.add_argument("--client-id", type=int, default=17)
ap.add_argument("--http-port", type=int, default=HTTP_PORT, help="HTTP-Port der Brücke (Tests: anderer Port)")
ap.add_argument("--allow-origin", action="append", default=[], help="zusätzliche erlaubte Seite (Tests)")
ap.add_argument("--plans", help="Plan-Datei (Tests); Standard plans.json neben bridge.py")
ap.add_argument("--no-split", action="store_true", help="Aufteilung nach dem Fill ausschalten (dann bleibt ein Stopp über alles)")
args = ap.parse_args()
ALLOWED_ORIGINS |= set(args.allow_origin)
HTTP_PORT = args.http_port
PORTS = [args.port] if args.port else [7497, 7496]

from splitter import Plans, Splitter, WARTEN, now_txt  # noqa: E402

ib = None
ib_lock = threading.Lock()
Stock = Order = None
if not args.dry_run:
    from ib_insync import IB, Stock, Order  # noqa: E402
    ib = IB()
plans = Plans(args.plans) if args.plans else Plans()


def tws_orders():
    """Orderstand, wie TWS ihn führt — über eine EIGENE Nur-Lese-Verbindung (clientId + 50).
    Nur so sind von TWS gesetzte Felder (OCA-Gruppe) sichtbar; das eigene ib-Objekt zeigt sie nicht."""
    r = IB()
    try:
        r.connect("127.0.0.1", ib.client.port, clientId=args.client_id + 50, timeout=6, readonly=True)
        r.reqAllOpenOrders()
        r.sleep(1.0)
        return [dict(orderId=t.order.orderId, clientId=t.order.clientId, qty=t.order.totalQuantity,
                     aux=t.order.auxPrice, oca=t.order.ocaGroup, status=t.orderStatus.status)
                for t in r.openTrades()]
    finally:
        r.disconnect()


splitter = Splitter(ib, plans, args.client_id, log=lambda m: print(f"{now_txt()} {m}", flush=True),
                    Order=Order, Stock=Stock, reader=tws_orders) if ib else None


def check(o):
    """Plausibilität — lieber ablehnen als eine falsche Order anlegen."""
    err = []
    t = str(o.get("ticker", "")).strip().upper()
    if not t.isalnum() or len(t) > 6:
        err.append("Ticker ungültig")
    try:
        n = int(o.get("shares"))
        trig, lim, stp = float(o["trigger"]), float(o["limit"]), float(o["stop"])
    except Exception:
        return None, ["Stück, Trigger, Limit und Stopp sind Pflicht"]
    sl = o.get("stop_limit")
    sl = float(sl) if sl not in (None, "", 0) else None
    if n <= 0:
        err.append("Stückzahl muss > 0 sein")
    if not (stp < trig <= lim):
        err.append("Reihenfolge muss Stopp < Trigger ≤ Limit sein")
    if trig > 0 and lim / trig > 1.01:
        err.append(f"Limit liegt {(lim / trig - 1) * 100:.2f} % über dem Trigger (max. 1 %)")
    if trig > 0 and (trig - stp) / trig > 0.08:
        err.append("Stopp mehr als 8 % unter dem Trigger")
    if sl is not None and sl > stp:
        err.append("Stopp-Limit liegt über dem Stopp")
    mx = o.get("max_notional")
    if mx not in (None, "") and n * lim > float(mx) * 1.001:
        err.append(f"Positionswert {n * lim:.0f} über der Kapitalgrenze {float(mx):.0f}")
    stops = None
    raw_stops = o.get("stops")
    if raw_stops not in (None, [], ""):
        try:
            stops = [(float(s["price"]), int(s["qty"])) for s in raw_stops]
        except Exception:
            return None, ["Stopp-Liste ungültig (je Eintrag price und qty)"]
        stops = [(p, q) for p, q in stops if q != 0]
        if not 1 <= len(stops) <= 3:
            err.append("1 bis 3 Stopps erlaubt")
        if any(q < 0 for _, q in stops):
            err.append("Stückzahl je Stopp muss ≥ 0 sein")
        if sum(q for _, q in stops) != n:
            err.append(f"Stopp-Stückzahlen ergeben {sum(q for _, q in stops)} statt {n}")
        if any(not (stp - 0.005 <= p < trig) for p, _ in stops):
            err.append("Jeder Stopp muss zwischen hartem Stopp und Trigger liegen")
        if sl is not None:
            err.append("Mehrere Stopps nur ohne Stopp-Limit")
        stops = sorted(stops, key=lambda x: x[0])   # tiefster (−1R) zuerst
    gat, gat_txt = None, None
    start = str(o.get("start_et") or "").strip()
    if start:
        try:
            hh, mm = (int(x) for x in start.split(":"))
            if not (time(9, 30) <= time(hh, mm) < time(16, 0)):
                raise ValueError
            day = session_day_et()
            gat = f"{day:%Y%m%d} {hh:02d}:{mm:02d}:00 US/Eastern"
            gat_txt = f"gültig ab {hh:02d}:{mm:02d} ET ({day:%d.%m.})"
        except ValueError:
            err.append("Startzeit muss HH:MM zwischen 09:30 und 15:59 US-Zeit (ET) sein")
    r = lambda x: round(x, 2) if x >= 1 else round(x, 4)
    return dict(ticker=t, shares=n, trigger=r(trig), limit=r(lim), stop=r(stp),
                stop_limit=r(sl) if sl else None, stops=[(r(p), q) for p, q in stops] if stops else None,
                good_after=gat, good_after_txt=gat_txt), err


def session_day_et():
    """Handelstag, für den die Order gilt: heute (US-Ostküste), nach 16:00 ET oder am
    Wochenende der nächste Wochentag. US-Feiertage kennt die Funktion nicht."""
    now = datetime.now(ET)
    d = now.date() + timedelta(days=1) if now.time() >= time(16, 0) else now.date()
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def ensure_connected():
    """Verbindet bei Bedarf mit dem TWS, das gerade läuft. Liefert (Modus, Port)."""
    if not ib.isConnected():
        last = None
        for port in PORTS:
            try:
                ib.connect("127.0.0.1", port, clientId=args.client_id, timeout=4)
                break
            except Exception as e:
                last = e
                try:
                    ib.disconnect()
                except Exception:
                    pass
        else:
            raise RuntimeError(f"TWS nicht erreichbar ({last.__class__.__name__})")
    accts = ib.managedAccounts()
    mode = "PAPER" if accts and all(a.startswith("D") for a in accts) else "LIVE"
    return mode, ib.client.port


def current_mode():
    if args.dry_run:
        return "TROCKENLAUF", None
    with ib_lock:
        return ensure_connected()


def place(o):
    """Bracket: Kauf STP LMT (DAY) + EIN angehängter Stopp (GTC), alles transmit=False.
    Mit o["stops"] (3-Block-Modell) zusätzlich ein Plan in plans.json — aufgeteilt wird nach dem Fill."""
    with ib_lock:
        ensure_connected()
        c = Stock(o["ticker"], "SMART", "USD")
        if not ib.qualifyContracts(c):
            raise RuntimeError(f"{o['ticker']} bei IBKR nicht gefunden")
        parent = Order(action="BUY", orderType="STP LMT", totalQuantity=o["shares"],
                       auxPrice=o["trigger"], lmtPrice=o["limit"], tif="DAY",
                       outsideRth=False, transmit=False)
        if o.get("good_after"):
            # Kauf erst ab dieser Uhrzeit aktiv (TWS: „Good After Time“). Der Stopp hängt
            # am Kauf und wird ohnehin erst nach dessen Ausführung scharf.
            parent.goodAfterTime = o["good_after"]
        parent.orderId = ib.client.getReqId()
        children = []
        if o.get("stops"):
            # Variante B: EIN Stopp über alles am harten Stopp; Aufteilung erst nach dem Fill (splitter.py)
            children.append(Order(action="SELL", orderType="STP", auxPrice=o["stop"], totalQuantity=o["shares"]))
        elif o["stop_limit"]:
            children.append(Order(action="SELL", orderType="STP LMT", auxPrice=o["stop"], lmtPrice=o["stop_limit"],
                                  totalQuantity=o["shares"]))
        else:
            children.append(Order(action="SELL", orderType="STP", auxPrice=o["stop"], totalQuantity=o["shares"]))
        for ch in children:
            ch.tif = "GTC"
            ch.parentId = parent.orderId
            ch.transmit = False
        trades = [ib.placeOrder(c, parent)] + [ib.placeOrder(c, ch) for ch in children]
        ib.sleep(1.0)
        ids = [t.order.orderId for t in trades]
        if o.get("stops") and len(o["stops"]) > 1 and not args.no_split:
            plans.add({"ticker": o["ticker"], "parent_id": ids[0], "child_id": ids[1], "shares": o["shares"],
                       "hard_stop": o["stop"], "blocks": [[p, q] for p, q in o["stops"]], "port": ib.client.port,
                       "created": now_txt(), "status": WARTEN, "log": []})
        return ids


class H(BaseHTTPRequestHandler):
    def _cors(self):
        origin = self.headers.get("Origin", "")
        if origin in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        if self.path != "/status":
            return self._json(404, {"ok": False})
        try:
            mode, port = current_mode()
        except Exception as e:
            return self._json(200, {"ok": True, "mode": None, "tws": False, "error": str(e)[:200]})
        waiting = [f"{p['ticker']} ({p['shares']} Stk.)" for p in plans.waiting()]
        self._json(200, {"ok": True, "mode": mode, "tws": True if port else None, "port": port,
                         "split": bool(ib) and not args.no_split, "plans_waiting": waiting})

    def do_POST(self):
        if self.path != "/order":
            return self._json(404, {"ok": False})
        if self.headers.get("Origin", "") not in ALLOWED_ORIGINS:
            return self._json(403, {"ok": False, "error": "Herkunft nicht erlaubt"})
        try:
            n = int(self.headers.get("Content-Length", 0))
            raw = json.loads(self.rfile.read(min(n, 10000)) or b"{}")
        except Exception:
            return self._json(400, {"ok": False, "error": "kein gültiges JSON"})
        o, err = check(raw)
        if err:
            print("ABGELEHNT", raw, err, flush=True)
            return self._json(422, {"ok": False, "error": " · ".join(err)})
        try:
            mode, _ = current_mode()
        except Exception as e:
            return self._json(502, {"ok": False, "error": str(e)[:200]})
        exp = raw.get("expect_mode")
        if exp and exp != mode:
            print("ABGELEHNT Modus", exp, "erwartet, verbunden", mode, flush=True)
            return self._json(409, {"ok": False, "error": f"Tool zeigte {exp}, verbunden ist aber {mode} — Seite neu prüfen"})
        if o.get("stops") and not args.no_split:
            stop_txt = (f"STOPP STP {o['stop']} GTC über {o['shares']} · nach dem Kauf Aufteilung "
                        + " / ".join(f"{q}× {p}" for p, q in o["stops"]))
        elif o.get("stops"):
            stop_txt = f"STOPP STP {o['stop']} GTC über {o['shares']} (Aufteilung aus — selbst in TWS)"
        else:
            stop_txt = f"STOPP {'STP LMT ' + str(o['stop']) + '/' + str(o['stop_limit']) if o['stop_limit'] else 'STP ' + str(o['stop'])} GTC"
        text = (f"{o['ticker']}: KAUF {o['shares']} STP LMT {o['trigger']}/{o['limit']} DAY"
                f" · {stop_txt}"
                + (f" · {o['good_after_txt']}" if o.get("good_after_txt") else ""))
        if args.dry_run:
            print("TROCKENLAUF", text, flush=True)
            return self._json(200, {"ok": True, "mode": mode, "order": o, "text": text, "ids": None})
        try:
            ids = place(o)
        except Exception as e:
            print("FEHLER", text, e, flush=True)
            return self._json(502, {"ok": False, "error": str(e)[:300]})
        print(f"ANGELEGT ({mode}, nicht übermittelt)", text, ids, flush=True)
        self._json(200, {"ok": True, "mode": mode, "order": o, "text": text, "ids": ids})


if __name__ == "__main__":
    print(f"IBKR-Brücke · {'TROCKENLAUF' if args.dry_run else 'TWS-Ports ' + '/'.join(map(str, PORTS))} · http://{HOST}:{HTTP_PORT}", flush=True)
    print("Kauforders werden NUR angelegt (transmit=False) — übermitteln in TWS selbst. Beenden: Ctrl+C", flush=True)
    print("Aufteilung nach dem Fill: " + ("AUS (Trockenlauf)" if not ib else "AUS (--no-split)" if args.no_split else "AN — Block-Stopps werden nach dem Kauf selbst übermittelt"), flush=True)
    if plans.waiting():
        print("Offene Aufteilungen: " + ", ".join(f"{p['ticker']} ({p['shares']})" for p in plans.waiting()), flush=True)
    srv = HTTPServer((HOST, HTTP_PORT), H)
    srv.timeout = 0.5
    next_tick, next_connect = 0.0, 0.0
    try:
        # einthreadig: ib_insync braucht seinen Event-Loop im Hauptthread
        while True:
            srv.handle_request()
            if ib is None:
                continue
            if ib.isConnected():
                ib.sleep(0.05)          # Nachrichten von TWS verarbeiten (Ausführungen, Status)
            now = clock.monotonic()
            if args.no_split or now < next_tick or not plans.waiting():
                continue
            next_tick = now + 10
            if not ib.isConnected() and now < next_connect:
                continue
            try:
                with ib_lock:
                    ensure_connected()
                    splitter.tick()
            except Exception as e:
                next_connect = now + 60     # TWS aus: nicht alle 10 s neu versuchen
                if ib.isConnected():
                    print(f"{now_txt()} AUFTEILUNG Fehler: {e}", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        if ib and ib.isConnected():
            ib.disconnect()
