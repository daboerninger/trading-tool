"""Tests für bridge.py über HTTP — ohne TWS, mit simulierter Verbindung.
Start:  .venv/bin/python -m unittest test_bridge -v
"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from http.server import HTTPServer
from types import SimpleNamespace as NS
from unittest import mock

from test_orders import FakeIB

TMP = tempfile.TemporaryDirectory()
with mock.patch.object(sys, "argv", ["bridge.py", "--plans", os.path.join(TMP.name, "p.json"),
                                     "--sent", os.path.join(TMP.name, "s.json")]):
    import bridge

ORDER = {"ticker": "ADPT", "shares": 6, "trigger": 32.17, "limit": 32.25, "stop": 31.47, "max_notional": 450,
         "start_et": "09:40", "expect_mode": "LIVE",
         "stops": [{"price": 31.47, "qty": 2}, {"price": 31.74, "qty": 2}, {"price": 31.99, "qty": 2}]}


class FakeTWS(FakeIB):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.n = 98
        self.client = NS(port=7496, getReqId=self.next_id)

    def next_id(self):
        self.n += 1
        return self.n

    def isConnected(self):
        return True

    def managedAccounts(self):
        return ["U1"]

    def qualifyContracts(self, c):
        return [c]


class Bruecke(unittest.TestCase):
    def setUp(self):
        self.addCleanup(mock.patch.stopall)
        mock.patch("builtins.print").start()
        mock.patch.object(bridge, "tws_orders", lambda: []).start()
        bridge.sent.items = []
        self.jetzt("2026-12-28 08:00")
        self.tws()
        srv = HTTPServer(("127.0.0.1", 0), bridge.H)
        threading.Thread(target=srv.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.url = f"http://127.0.0.1:{srv.server_port}"

    def tws(self, **kw):
        self.ib = FakeTWS(**kw)
        mock.patch.object(bridge, "ib", self.ib).start()

    def jetzt(self, txt):
        mock.patch.object(bridge, "datetime", NS(now=lambda tz: datetime.fromisoformat(txt).replace(tzinfo=tz))).start()

    def post(self, **kw):
        req = urllib.request.Request(self.url + "/order", json.dumps({**ORDER, **kw}).encode(),
                                     {"Origin": "http://localhost:8080"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.load(e)

    def test_zweimal_senden_legt_nur_einmal_an(self):
        self.assertEqual(self.post()[0], 200)
        code, j = self.post()
        self.assertEqual((code, j["duplicate"]), (409, True))
        self.assertEqual(sum(o.totalQuantity for o in self.ib.placed if o.action == "BUY"), 6)

    def test_bestaetigt_legt_an(self):
        self.post()
        self.assertEqual(self.post(confirm_duplicate=True)[0], 200)
        self.assertEqual(self.post(confirm_duplicate="ja")[0], 409)

    def test_abbruch_mit_rest_sperrt_den_naechsten_versuch(self):
        """ADPT 24.12.: erstes Paar nicht löschbar, danach nochmals gesendet."""
        self.tws(reject=2, cancel_codes={99: 161, 100: 161})
        code, j = self.post()
        self.assertEqual(code, 502)
        self.assertIn("[99, 100] NICHT bestätigt gelöscht", j["error"])
        self.tws()
        self.assertEqual(self.post()[0], 409)
        self.assertEqual(self.ib.placed, [])

    def test_sauberer_abbruch_erlaubt_neuen_versuch(self):
        self.tws(reject=2)
        self.assertEqual(self.post()[0], 502)
        self.tws()
        self.assertEqual(self.post()[0], 200)

    def test_startdatum_ueberspringt_feiertag(self):
        self.jetzt("2026-12-31 17:00")
        self.assertEqual(self.post()[0], 200)
        self.assertEqual({o.goodAfterTime for o in self.ib.placed if o.action == "BUY"}, {"20270104 09:40:00 US/Eastern"})
        with urllib.request.urlopen(self.url + "/status", timeout=5) as r:
            self.assertEqual(json.load(r)["session_day"], "2027-01-04")

    def test_startzeit_nach_verkuerztem_schluss(self):
        self.jetzt("2026-11-27 08:00")
        code, j = self.post(start_et="13:00")
        self.assertEqual(code, 422)
        self.assertIn("13:00", j["error"])
        self.assertEqual(self.post(start_et="12:59")[0], 200)

    def test_falscher_modus(self):
        self.assertEqual(self.post(expect_mode="PAPER")[0], 409)
        self.assertEqual(self.ib.placed, [])


if __name__ == "__main__":
    unittest.main()
