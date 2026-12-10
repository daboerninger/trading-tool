"""Tests für die Aufteilung nach dem Fill (Variante B) — ohne TWS, mit simulierter TWS.
Start:  .venv/bin/python -m unittest test_splitter -v
"""
import os
import tempfile
import unittest
from types import SimpleNamespace as NS

from splitter import (ABGEBROCHEN, AUFGETEILT, FEHLER, VERFALLEN, WARTEN, Plans, Splitter,
                      decide, split_qty)

PLAN = {"ticker": "AZTA", "parent_id": 45, "child_id": 46, "shares": 3, "hard_stop": 48.0,
        "blocks": [[48.0, 1], [48.54, 1], [49.07, 1]], "status": WARTEN, "log": []}


def snap(**kw):
    s = {"parent_open": False, "filled": 3, "child": {"qty": 3, "aux": 48.0}, "position": 3, "last": 49.8}
    s.update(kw)
    return s


class Decide(unittest.TestCase):
    def test_split_qty_wie_tool(self):
        self.assertEqual(split_qty(5, 3), [2, 2, 1])
        self.assertEqual(split_qty(4, 3), [2, 1, 1])
        self.assertEqual(split_qty(2, 3), [1, 1, 0])
        self.assertEqual(split_qty(1, 3), [1, 0, 0])

    def test_kauf_offen_wartet(self):
        self.assertEqual(decide(PLAN, snap(parent_open=True, filled=1))[0], "wait")

    def test_verfallen(self):
        a = decide(PLAN, snap(child=None, filled=0, position=0))
        self.assertEqual(a[:2], ("close", VERFALLEN))

    def test_voller_fill(self):
        kind, a = decide(PLAN, snap())
        self.assertEqual(kind, "split")
        self.assertEqual(a["hard_qty"], 1)
        self.assertEqual(a["new"], [(48.54, 1), (49.07, 1)])

    def test_teilausfuehrung(self):
        kind, a = decide(PLAN, snap(filled=2, child={"qty": 2, "aux": 48.0}, position=2))
        self.assertEqual((a["n"], a["hard_qty"], a["new"]), (2, 1, [(48.54, 1)]))

    def test_kurs_schon_unter_block(self):
        kind, a = decide(PLAN, snap(last=49.0))
        self.assertEqual(a["new"], [(48.54, 1)])
        self.assertEqual(a["hard_qty"], 2)
        self.assertEqual(a["skipped"], [(49.07, 1)])

    def test_kein_kurs_wartet(self):
        self.assertEqual(decide(PLAN, snap(last=None))[0], "wait")
        self.assertEqual(decide(PLAN, snap(last=float("nan")))[0], "wait")

    def test_depot_kleiner_wartet(self):
        a = decide(PLAN, snap(position=2))
        self.assertEqual((a[0], a[2]), ("wait", "depot"))

    def test_stopp_von_hand_geaendert(self):
        self.assertEqual(decide(PLAN, snap(child={"qty": 3, "aux": 47.5}))[:2], ("close", ABGEBROCHEN))

    def test_ausfuehrung_unbekannt_nimmt_stopp_stueck(self):
        kind, a = decide(PLAN, snap(filled=0))   # z. B. Laptop über Nacht aus
        self.assertEqual((kind, a["n"]), ("split", 3))

    def test_mehr_gekauft_als_geplant(self):
        self.assertEqual(decide(PLAN, snap(filled=4, position=4))[:2], ("close", FEHLER))

    def test_stopp_ausgeloest(self):
        self.assertEqual(decide(PLAN, snap(child=None, position=0))[:2], ("close", ABGEBROCHEN))


# ---------- simulierte TWS ----------
class FakeIB:
    """Trennt bewusst zwei Sichten: self.trades = was die Brücke in ihren Objekten hat,
    self.tws = was TWS wirklich führt (nur über reader() sichtbar, wie im Original)."""
    def __init__(self, oca_on_new=False, refuse_modify=False):
        self.trades, self.tws, self.next_id = {}, {}, 100
        self.oca_on_new, self.refuse_modify = oca_on_new, refuse_modify
        self.execs, self.pos, self.price = [], 3, 49.8
        c = NS(symbol="AZTA")
        self.contract = c
        self._add(46, NS(orderId=46, clientId=17, action="SELL", orderType="STP", auxPrice=48.0,
                         totalQuantity=3, ocaGroup="86503741", transmit=True), oca="86503741")
        self.execs.append(NS(execution=NS(orderId=45, clientId=17, side="BOT", shares=3)))

    def _add(self, oid, order, oca=""):
        self.trades[oid] = NS(order=order, contract=self.contract, orderStatus=NS(status="PreSubmitted"))
        self.tws[oid] = dict(orderId=oid, clientId=17, qty=order.totalQuantity, aux=order.auxPrice,
                             oca=oca, status="PreSubmitted")
        return self.trades[oid]

    def reader(self):
        return [dict(v) for v in self.tws.values()]

    def reqAllOpenOrders(self): pass
    def openTrades(self): return list(self.trades.values())
    def sleep(self, s=0): pass
    def reqExecutions(self): return self.execs
    def positions(self): return [NS(contract=self.contract, position=self.pos)]
    def reqMarketDataType(self, t): pass
    def cancelMktData(self, c): pass

    def reqMktData(self, c, *a):
        p = self.price
        return NS(marketPrice=lambda: p, last=p)

    def placeOrder(self, contract, order):
        if getattr(order, "orderId", 0) in self.trades:           # Änderung
            if not self.refuse_modify:                              # TWS übernimmt → meldet zurück
                self.tws[order.orderId]["qty"] = order.totalQuantity
                self.trades[order.orderId].order.totalQuantity = order.totalQuantity
            return self.trades[order.orderId]
        self.next_id += 1
        order.orderId, order.clientId = self.next_id, 17
        order.ocaGroup = ""                                         # die Brücke setzt nie eine OCA …
        return self._add(self.next_id, order, oca="999" if self.oca_on_new else "")  # … TWS evtl. schon

    def cancelOrder(self, order):
        self.trades.pop(order.orderId, None)
        self.tws.pop(order.orderId, None)

    def stops_total(self):
        return sum(v["qty"] for v in self.tws.values())


def FakeOrder(**kw):
    kw.setdefault("orderId", 0)
    return NS(**kw)


class SplitterRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.plans = Plans(os.path.join(self.tmp, "plans.json"))
        self.plans.add(dict(PLAN, log=[]))
        self.t = 0.0

    def run_tick(self, ib):
        s = Splitter(ib, self.plans, 17, log=lambda m: None, Order=FakeOrder, clock=lambda: self.t, reader=ib.reader)
        s.tick()
        return s

    def test_erfolg(self):
        ib = FakeIB()
        self.run_tick(ib)
        self.assertEqual(self.plans.items[0]["status"], AUFGETEILT)
        self.assertEqual(ib.tws[46]["qty"], 1)
        neu = sorted((v["aux"], v["qty"], v["oca"]) for i, v in ib.tws.items() if i != 46)
        self.assertEqual(neu, [(48.54, 1, ""), (49.07, 1, "")])
        self.assertEqual(ib.stops_total(), 3)                     # nie mehr als im Depot
        # zweiter Lauf fasst nichts mehr an
        self.run_tick(ib)
        self.assertEqual(len(ib.trades), 3)

    def test_oca_auf_neuen_orders_fuehrt_zu_rueckbau(self):
        ib = FakeIB(oca_on_new=True)
        self.run_tick(ib)
        self.assertEqual(self.plans.items[0]["status"], FEHLER)
        self.assertEqual(list(ib.tws), [46])
        self.assertEqual(ib.tws[46]["qty"], 3)                    # wieder ein Stopp über alles

    def test_aenderung_nicht_bestaetigt_fuehrt_zu_rueckbau(self):
        ib = FakeIB(refuse_modify=True)
        self.run_tick(ib)
        self.assertEqual(self.plans.items[0]["status"], FEHLER)
        self.assertEqual(ib.stops_total(), 3)

    def test_depot_verzoegert_dann_abbruch(self):
        ib = FakeIB()
        ib.pos = 2
        s = Splitter(ib, self.plans, 17, log=lambda m: None, Order=FakeOrder, clock=lambda: self.t, reader=ib.reader)
        s.tick()
        self.assertEqual(self.plans.items[0]["status"], WARTEN)
        self.t = 301
        s.tick()
        self.assertEqual(self.plans.items[0]["status"], ABGEBROCHEN)
        self.assertEqual(ib.tws[46]["qty"], 3)                    # nichts angefasst

    def test_eigenes_objekt_wird_nicht_vorab_geaendert(self):
        # TWS lehnt die Änderung ab: das Objekt der Brücke darf dann NICHT 1 zeigen
        ib = FakeIB(refuse_modify=True)
        self.run_tick(ib)
        self.assertEqual(ib.trades[46].order.totalQuantity, 3)

    def test_plan_ueberlebt_neustart(self):
        p2 = Plans(self.plans.path)
        self.assertEqual(len(p2.waiting()), 1)


if __name__ == "__main__":
    unittest.main()
