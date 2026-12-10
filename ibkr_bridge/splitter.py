"""Variante B (10.12.2026): Stopps erst NACH dem Fill aufteilen.

Warum: TWS gibt angehängten Stopps immer die Stückzahl der Kauforder und legt mehrere
davon in eine OCA-Gruppe (AZTA 9.12.: aus 1/1/1 wurde 3/3/3, OCA-Typ 3). Deshalb hängt die
Brücke nur EINEN Stopp über alle Stück an (−1R). Ist der Kauf ausgeführt, teilt sie auf:
  1. den angehängten Stopp auf die Stückzahl des −1R-Blocks verkleinern,
  2. die übrigen Blöcke als eigenständige Verkaufs-Stopps (STP, GTC, ohne OCA) übermitteln,
  3. zurücklesen; passt etwas nicht → Rückbau auf einen Stopp über alles.
In dieser Reihenfolge liegen nie mehr Stück in Stopps als im Depot.

Freigabe Daniel 10.12.2026: NUR Schutz-Stopps, nur zu den mitgesendeten Preisen, nie mehr
Stück als im Depot. Keine Käufe, keine Preisänderungen, kein Nachziehen.

decide() ist rein (ohne TWS) und getestet; Splitter führt aus.
"""
import copy
import json
import math
import os
from datetime import datetime

PLAN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plans.json")
WARTEN, AUFGETEILT, ABGEBROCHEN, VERFALLEN, FEHLER = "warten", "aufgeteilt", "abgebrochen", "verfallen", "fehler"
POS_GRACE = 300       # Sekunden: so lange darf das Depot weniger zeigen als gekauft, dann Abbruch
PRICE_MARGIN = 0.002   # Block-Stopp muss mind. 0,2 % unter dem Kurs liegen, sonst bleibt er am −1R-Stopp


def now_txt():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def split_qty(n, k):
    """n Stück auf k Blöcke (tiefster Preis zuerst). Rest zuerst auf die tieferen Stopps —
    wie suggestSplit im Tool: 5/3 → 2/2/1, 4/3 → 2/1/1, 2/3 → 1/1/0."""
    b, r = divmod(n, k)
    return [b + (1 if i < r else 0) for i in range(k)]


def decide(plan, snap):
    """Was ist jetzt zu tun?  plan: Eintrag aus plans.json.  snap:
      parent_open  bool   — Kauforder noch offen (auch Teilausführung)
      filled       float  — gekaufte Stück laut Ausführungen (0, wenn TWS sie nicht mehr kennt)
      child        dict|None — angehängter Stopp {qty, aux} oder None, wenn nicht mehr offen
      position     float  — Stück im Depot (dieser Titel)
      last         float|None — aktueller Kurs
    Rückgabe: ("wait", grund) | ("close", status, grund) | ("split", aktionen)."""
    blocks = sorted([(float(p), int(q)) for p, q in plan["blocks"]], key=lambda x: x[0])
    shares = int(plan["shares"])
    child = snap.get("child")
    filled = int(round(snap.get("filled") or 0))
    pos = int(round(snap.get("position") or 0))

    if snap.get("parent_open"):
        return ("wait", f"Kauf offen ({filled}/{shares} ausgeführt)" if filled else "Kauf noch nicht ausgeführt")
    if child is None:
        if filled == 0 and pos == 0:
            return ("close", VERFALLEN, "Kauf nicht ausgeführt / storniert, kein Stopp offen")
        return ("close", ABGEBROCHEN, "angehängter Stopp nicht mehr offen (ausgelöst oder von Hand geändert) — nichts angefasst")
    # Kauf ist zu, Stopp lebt → es wurde gekauft. Kennt TWS die Ausführung nicht mehr
    # (z. B. Laptop über Nacht aus), gilt die Stückzahl des Stopps.
    n = filled if filled > 0 else int(round(child["qty"]))
    if n <= 0:
        return ("close", FEHLER, "Stückzahl unklar — nichts angefasst")
    if n > shares:
        return ("close", FEHLER, f"{n} Stück ausgeführt, geplant {shares} — nichts angefasst")
    if pos < n:   # Depotstand kommt evtl. Sekunden nach der Ausführung — Splitter bricht erst nach POS_GRACE ab
        return ("wait", f"Depot {pos} < gekauft {n} — warte auf Depotstand", "depot")
    if abs(float(child["aux"]) - float(plan["hard_stop"])) > 0.011:
        return ("close", ABGEBROCHEN, f"Stopp steht auf {child['aux']} statt {plan['hard_stop']} — von Hand geändert, nichts angefasst")
    if len(blocks) <= 1:
        return ("close", AUFGETEILT, "nur ein Block — nichts aufzuteilen")

    qtys = [q for _, q in blocks] if n == shares else split_qty(n, len(blocks))
    last = snap.get("last")
    if last is None or not (last > 0) or math.isnan(last):
        return ("wait", "kein aktueller Kurs — Aufteilung wartet")
    hard_qty, new, skipped = qtys[0], [], []
    for (price, _), q in zip(blocks[1:], qtys[1:]):
        if q <= 0:
            continue
        if price < last * (1 - PRICE_MARGIN):
            new.append((price, q))
        else:
            hard_qty += q                       # Kurs schon darunter: nicht sofort verkaufen
            skipped.append((price, q))
    return ("split", {"n": n, "hard_qty": hard_qty, "new": new, "skipped": skipped,
                      "child_qty_now": int(round(child["qty"]))})


class Plans:
    """plans.json — übersteht Neustarts der Brücke."""
    def __init__(self, path=PLAN_FILE):
        self.path = path
        try:
            with open(path) as f:
                self.items = json.load(f)
        except FileNotFoundError:
            self.items = []

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.items, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    def add(self, plan):
        self.items.append(plan)
        self.save()

    def waiting(self):
        return [p for p in self.items if p["status"] == WARTEN]

    def set(self, plan, status, note):
        plan["status"] = status
        plan.setdefault("log", []).append(f"{now_txt()} {status}: {note}")
        self.save()


class Splitter:
    """Führt decide() gegen TWS aus. ib = ib_insync.IB (oder ein Test-Double).
    reader() liefert den Orderstand, wie TWS ihn WIRKLICH führt (eigene Nur-Lese-Verbindung):
    ib_insync aktualisiert im eigenen Order-Objekt nur Stückzahl/Preise — eine von TWS selbst
    gesetzte OCA-Gruppe (AZTA 9.12.) wäre dort unsichtbar. Liste von dicts:
    orderId, clientId, qty, aux, oca, status."""
    def __init__(self, ib, plans, client_id, log=print, Order=None, Stock=None, clock=None, reader=None):
        import time as _t
        self.ib, self.plans, self.client_id, self.log = ib, plans, client_id, log
        self.reader = reader
        self.clock = clock or _t.monotonic
        self.Order, self.Stock = Order, Stock
        self.last_reason = {}
        self.depot_since = {}

    # ---------- Lesen ----------
    def _open_trades(self):
        self.ib.reqAllOpenOrders()
        self.ib.sleep(1.0)
        return [t for t in self.ib.openTrades() if t.order.clientId == self.client_id]

    def _snapshot(self, plan, trades):
        tid = {t.order.orderId: t for t in trades}
        parent = tid.get(plan["parent_id"])
        child = tid.get(plan["child_id"])
        filled = 0.0
        for f in self.ib.reqExecutions():
            e = f.execution
            if e.orderId == plan["parent_id"] and e.clientId == self.client_id and e.side == "BOT":
                filled += e.shares
        pos = sum(p.position for p in self.ib.positions() if p.contract.symbol == plan["ticker"])
        return {
            # Jede noch offene Order zählt — auch eine noch nicht übermittelte (Status Inactive/PendingSubmit).
            "parent_open": parent is not None and parent.orderStatus.status not in ("Cancelled", "ApiCancelled", "Filled"),
            "filled": filled,
            "child": {"qty": child.order.totalQuantity, "aux": child.order.auxPrice, "trade": child} if child else None,
            "position": pos,
        }

    def _last(self, contract):
        """Echtzeit-Kurs; ohne Kurs (kein Abo, außerhalb der Handelszeit) → None = Aufteilung wartet.
        Bewusst kein reqTickers: das wartet ohne Daten unbegrenzt."""
        self.ib.reqMarketDataType(1)
        tk = self.ib.reqMktData(contract, "", False, False)
        try:
            self.ib.sleep(2.0)
            p = tk.marketPrice()
            if p is None or math.isnan(p) or p <= 0:
                p = tk.last
            return p if p and not math.isnan(p) and p > 0 else None
        finally:
            self.ib.cancelMktData(contract)

    # ---------- Ablauf ----------
    def tick(self):
        plans = self.plans.waiting()
        if not plans:
            return
        trades = self._open_trades()
        for plan in plans:
            try:
                self._handle(plan, trades)
            except Exception as e:
                self.log(f"AUFTEILUNG FEHLER {plan['ticker']}: {e}")

    def _handle(self, plan, trades):
        snap = self._snapshot(plan, trades)
        need_price = not snap["parent_open"] and snap["child"] is not None
        contract = snap["child"]["trade"].contract if snap["child"] else None
        snap["last"] = self._last(contract) if need_price else None
        act = decide(plan, snap)
        pid = plan["parent_id"]
        if act[0] == "wait" and len(act) > 2 and act[2] == "depot":
            first = self.depot_since.setdefault(pid, self.clock())
            if self.clock() - first > POS_GRACE:
                act = ("close", ABGEBROCHEN, act[1].replace("warte auf Depotstand", "schon etwas verkauft, nichts angefasst"))
        else:
            self.depot_since.pop(pid, None)
        if act[0] == "wait":
            if self.last_reason.get(plan["parent_id"]) != act[1]:      # nur Änderungen loggen
                self.last_reason[plan["parent_id"]] = act[1]
                self.log(f"AUFTEILUNG {plan['ticker']} wartet: {act[1]}")
            return
        if act[0] == "close":
            self.plans.set(plan, act[1], act[2])
            self.log(f"AUFTEILUNG {plan['ticker']} {act[1]}: {act[2]}")
            return
        self._split(plan, snap, act[1])

    def _split(self, plan, snap, a):
        ib, t = self.ib, plan["ticker"]
        child_tr = snap["child"]["trade"]
        contract, n = child_tr.contract, a["n"]
        new_trades = []
        try:
            # 1. angehängten Stopp verkleinern (nie mehr Stück im Stopp als im Depot)
            if a["hard_qty"] != a["child_qty_now"]:
                self._set_qty(child_tr, a["hard_qty"])
            # 2. weitere Blöcke als eigenständige Stopps übermitteln
            for price, q in a["new"]:
                o = self.Order(action="SELL", orderType="STP", auxPrice=price, totalQuantity=q,
                               tif="GTC", outsideRth=False, transmit=True,
                               orderRef=f"bruecke-block {plan['parent_id']}")
                new_trades.append(ib.placeOrder(contract, o))
            ib.sleep(2.0)
            # 3. zurücklesen
            ok, why = self._verify(plan, child_tr, new_trades, a)
            if not ok:
                raise RuntimeError(why)
        except Exception as e:
            self._rollback(child_tr, new_trades, n)
            self.plans.set(plan, FEHLER, f"{e} — Rückbau auf {n}× STP {plan['hard_stop']}")
            self.log(f"AUFTEILUNG {t} FEHLER: {e} — Rückbau auf einen Stopp über {n} Stück")
            return
        parts = [f"{a['hard_qty']}× {plan['hard_stop']}"] + [f"{q}× {p}" for p, q in a["new"]]
        note = " / ".join(parts) + (f" · über dem Kurs, beim −1R-Stopp gelassen: " + ", ".join(f"{q}× {p}" for p, q in a["skipped"]) if a["skipped"] else "")
        plan["new_ids"] = [tr.order.orderId for tr in new_trades]
        self.plans.set(plan, AUFGETEILT, note)
        self.log(f"AUFTEILUNG {t} erledigt (übermittelt): {note}")

    def _tws(self, order_id):
        for o in self.reader():
            if o["orderId"] == order_id and o["clientId"] == self.client_id:
                return o
        return None

    def _place_qty(self, trade, qty):
        o = copy.copy(trade.order)          # eigenes Objekt NICHT vorab ändern — sonst prüft man sich selbst
        o.totalQuantity = qty
        o.transmit = True
        self.ib.placeOrder(trade.contract, o)

    def _set_qty(self, trade, qty):
        self._place_qty(trade, qty)
        x = None
        for _ in range(5):
            self.ib.sleep(1.0)
            x = self._tws(trade.order.orderId)
            if x and x["qty"] == qty and x["status"] in ("PreSubmitted", "Submitted"):
                return
        raise RuntimeError(f"Stückzahl des −1R-Stopps von TWS nicht bestätigt ({x})")

    def _verify(self, plan, child_tr, new_trades, a):
        tws = {o["orderId"]: o for o in self.reader() if o["clientId"] == self.client_id}
        c = tws.get(child_tr.order.orderId)
        if not c or c["qty"] != a["hard_qty"]:
            return False, "−1R-Stopp nach dem Ändern nicht wie erwartet"
        total = a["hard_qty"]
        for tr in new_trades:
            x = tws.get(tr.order.orderId)
            if not x or x["status"] not in ("PreSubmitted", "Submitted"):
                return False, f"Block-Stopp {tr.order.auxPrice} nicht aktiv"
            if x["oca"]:
                return False, f"Block-Stopp {tr.order.auxPrice} liegt in einer OCA-Gruppe ({x['oca']})"
            if c["oca"] and x["oca"] == c["oca"]:
                return False, "Block-Stopp in derselben OCA-Gruppe wie der −1R-Stopp"
            total += x["qty"]
        if total != a["n"]:
            return False, f"Stopps decken {total} statt {a['n']} Stück"
        return True, ""

    def _rollback(self, child_tr, new_trades, n):
        for tr in new_trades:
            try:
                self.ib.cancelOrder(tr.order)
            except Exception:
                pass
        try:
            self.ib.sleep(1.0)
            self._place_qty(child_tr, n)
            self.ib.sleep(2.0)
            x = self._tws(child_tr.order.orderId)
            if not x or x["qty"] != n:
                raise RuntimeError(f"−1R-Stopp steht nach dem Rückbau auf {x}")
            self.log(f"Rückbau ok: {n}× STP {child_tr.order.auxPrice}")
        except Exception as e:
            self.log(f"⛔ RÜCKBAU FEHLGESCHLAGEN — Stopps in TWS sofort prüfen: {e}")
