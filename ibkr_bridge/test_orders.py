"""Tests für den Order-Aufbau (Variante 1: getrennte Käufe) — ohne TWS.
Start:  .venv/bin/python -m unittest test_orders -v
"""
import itertools
import unittest
from types import SimpleNamespace as NS

from ib_insync import Order
from orders import PlaceError, build_brackets, order_text, place_brackets

SPCX = {"ticker": "SPCX", "shares": 2, "trigger": 152.6, "limit": 153.36, "stop": 148.11, "stop_limit": None,
        "stops": [(148.11, 1), (149.9, 1)], "good_after": "20261223 09:40:00 US/Eastern", "good_after_txt": "gültig ab 09:40 ET"}


def build(o, **kw):
    c = itertools.count(100)
    return build_brackets(o, Order, lambda: next(c), **kw)


class Event:
    """Wie eventkit: += und -= zum An- und Abmelden."""
    def __init__(self):
        self.handlers = []

    def __iadd__(self, h):
        self.handlers.append(h)
        return self

    def __isub__(self, h):
        self.handlers.remove(h)
        return self

    def emit(self, *a):
        for h in list(self.handlers):
            h(*a)


class FakeIB:
    """cancel_codes: Antwort von TWS je Order auf den Löschwunsch, Standard 202 (storniert), None = keine Antwort.
    Wie bei ib_insync kommt sie erst später, während sleep()."""
    def __init__(self, fail_at=None, reject=None, cancel_codes=None):
        self.placed, self.cancelled, self.fail_at, self.reject = [], [], fail_at, reject
        self.cancel_codes, self.errorEvent, self.pending = cancel_codes or {}, Event(), []

    def placeOrder(self, c, o):
        if len(self.placed) == self.fail_at:
            raise RuntimeError("Verbindung weg")
        st = "Cancelled" if len(self.placed) == self.reject else "PreSubmitted"
        o.orderId = o.orderId or 900 + len(self.placed)
        self.placed.append(o)
        return NS(order=o, orderStatus=NS(status=st))

    def cancelOrder(self, o):
        self.cancelled.append(o.orderId)
        code = self.cancel_codes.get(o.orderId, 202)
        if code:
            self.pending.append((o.orderId, code, "", None))

    def sleep(self, s):
        for e in self.pending:
            self.errorEvent.emit(*e)
        self.pending = []


class Build(unittest.TestCase):
    def test_je_block_ein_kauf_mit_einem_stopp(self):
        ps = build(SPCX)
        self.assertEqual([(b.totalQuantity, s.totalQuantity, s.auxPrice) for b, s in ps], [(1, 1, 148.11), (1, 1, 149.9)])
        self.assertEqual(len({b.orderId for b, _ in ps}), 2)
        for b, s in ps:
            self.assertEqual(s.parentId, b.orderId)
            self.assertEqual((b.action, b.orderType, b.tif, b.auxPrice, b.lmtPrice), ("BUY", "STP LMT", "DAY", 152.6, 153.36))
            self.assertEqual((s.action, s.orderType, s.tif), ("SELL", "STP", "GTC"))
            self.assertEqual(b.goodAfterTime, SPCX["good_after"])
            self.assertEqual((b.ocaGroup, s.ocaGroup), ("", ""))

    def test_nie_uebermittelt(self):
        self.assertFalse(any(x.transmit for p in build(SPCX) for x in p))

    def test_fuenf_stueck(self):
        ps = build({**SPCX, "shares": 5, "stops": [(148.11, 2), (149.9, 2), (151.6, 1)]})
        self.assertEqual([b.totalQuantity for b, _ in ps], [2, 2, 1])

    def test_ohne_bloecke_ein_kauf(self):
        (b, s), = build({**SPCX, "stops": None})
        self.assertEqual((b.totalQuantity, s.totalQuantity, s.auxPrice), (2, 2, 148.11))

    def test_alte_variante(self):
        (b, s), = build(SPCX, split_buys=False)
        self.assertEqual((b.totalQuantity, s.totalQuantity, s.auxPrice), (2, 2, 148.11))

    def test_stopp_limit(self):
        (_, s), = build({**SPCX, "stops": None, "stop_limit": 147.5})
        self.assertEqual((s.orderType, s.auxPrice, s.lmtPrice), ("STP LMT", 148.11, 147.5))

    def test_falsche_summe(self):
        with self.assertRaises(ValueError):
            build({**SPCX, "shares": 3})


class Place(unittest.TestCase):
    def test_reihenfolge(self):
        ib = FakeIB()
        self.assertEqual(len(place_brackets(ib, None, build(SPCX))), 4)
        self.assertEqual([o.action for o in ib.placed], ["BUY", "SELL", "BUY", "SELL"])
        self.assertEqual(ib.cancelled, [])

    def test_ordernummern_steigen_in_sendereihenfolge(self):
        """TWS lehnt eine Nummer unter der zuletzt gesendeten ab (Fehler 103, ADPT 24.12.2026)."""
        c = itertools.count(99)
        ib = FakeIB()
        ib_place = ib.placeOrder

        def place(contract, o):          # wie ib_insync: fehlende Nummer beim Senden ziehen
            o.orderId = o.orderId or next(c)
            return ib_place(contract, o)
        ib.placeOrder = place
        o = {**SPCX, "shares": 6, "stops": [(148.11, 2), (149.9, 2), (151.6, 2)]}
        ids = place_brackets(ib, None, build_brackets(o, Order, lambda: next(c)))
        self.assertEqual(ids, [99, 100, 101, 102, 103, 104])
        self.assertEqual([x.parentId for x in ib.placed if x.action == "SELL"], [99, 101, 103])

    def test_abbruch_storniert_angelegte(self):
        ib = FakeIB(fail_at=2)
        with self.assertRaisesRegex(RuntimeError, "Verbindung weg.*storniert"):
            place_brackets(ib, None, build(SPCX))
        self.assertEqual(len(ib.cancelled), 2)

    def test_ablehnung_storniert_alle(self):
        ib = FakeIB(reject=3)
        with self.assertRaisesRegex(RuntimeError, "abgelehnt"):
            place_brackets(ib, None, build(SPCX))
        self.assertEqual(len(ib.cancelled), 4)


class Abbruch(unittest.TestCase):
    def fail(self, reader=None, **kw):
        self.ib = FakeIB(reject=2, **kw)
        with self.assertRaises(PlaceError) as cm:
            place_brackets(self.ib, None, build(SPCX), reader=reader)
        return cm.exception

    def test_alles_bestaetigt(self):
        e = self.fail(cancel_codes={102: 10147, 103: 10147})
        self.assertEqual(e.leftover, [])
        self.assertIn("von TWS bestätigt", str(e))

    def test_adpt_24_12_loeschen_abgelehnt(self):
        """Fehler 161 für das erste Paar: die Meldung darf nicht „storniert“ behaupten."""
        e = self.fail(cancel_codes={100: 161, 101: 161, 102: 10147, 103: 10147})
        self.assertEqual(e.leftover, [100, 101])
        self.assertIn("[100, 101] NICHT bestätigt gelöscht", str(e))
        self.assertNotIn("storniert", str(e))

    def test_keine_antwort_gilt_nicht_als_geloescht(self):
        self.assertEqual(self.fail(cancel_codes={101: None}).leftover, [101])

    def test_ruecklesen_findet_rest(self):
        self.assertEqual(self.fail(reader=lambda: [{"orderId": 101, "clientId": 0}, {"orderId": 100, "clientId": 5}]).leftover, [101])

    def test_ruecklesen_scheitert(self):
        def kaputt():
            raise RuntimeError("weg")
        self.assertEqual(self.fail(reader=kaputt).leftover, [])

    def test_meldet_sich_ab(self):
        self.fail()
        self.assertEqual(self.ib.errorEvent.handlers, [])


class Text(unittest.TestCase):
    def test_texte(self):
        self.assertIn("2 GETRENNTE KÄUFE (zusammen 2)", order_text(SPCX, True, False))
        self.assertIn("nach dem Kauf Aufteilung 1× 148.11 / 1× 149.9", order_text(SPCX, False, True))
        self.assertIn("KAUF 2 STP LMT", order_text({**SPCX, "stops": None}, True, False))


if __name__ == "__main__":
    unittest.main()
