"""Tests für die Sperre gegen doppeltes Senden.
Start:  .venv/bin/python -m unittest test_sent -v
"""
import os
import tempfile
import unittest

from sent import ANGELEGT, UNKLAR, Duplicate, Sent


class Sperre(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = os.path.join(d.name, "sent.json")
        self.s = Sent(self.path)

    def begin(self, ticker="ADPT", mode="LIVE", day="2026-12-28", **kw):
        return self.s.begin(ticker, mode, day, 6, "jetzt", **kw)

    def test_zweiter_kauf_gesperrt_auch_nach_neustart(self):
        self.s.finish(self.begin(), ANGELEGT, [1, 2])
        self.s = Sent(self.path)
        with self.assertRaisesRegex(Duplicate, "ADPT.*angelegt.*1, 2"):
            self.begin()

    def test_absturz_mittendrin_sperrt(self):
        self.begin()
        self.s = Sent(self.path)
        with self.assertRaisesRegex(Duplicate, "Ausgang unbekannt"):
            self.begin(day="2026-12-29")

    def test_bestaetigt(self):
        self.s.finish(self.begin(), ANGELEGT, [1])
        self.s.finish(self.begin(confirmed=True), ANGELEGT, [3])
        self.assertEqual([e["ids"] for e in self.s.items], [[3]])

    def test_anderer_titel_modus_oder_tag_frei(self):
        self.s.finish(self.begin(), ANGELEGT, [1])
        self.begin(ticker="FIGS")
        self.begin(mode="PAPER")
        self.begin(day="2026-12-29")

    def test_unklar_sperrt_ueber_den_tag_hinaus(self):
        self.s.finish(self.begin(), UNKLAR, [99, 102])
        self.begin(ticker="FIGS", day="2027-02-01")
        with self.assertRaisesRegex(Duplicate, "Reste in TWS möglich.*99, 102"):
            self.begin(day="2027-02-01")

    def test_sauber_abgebrochen_gibt_frei(self):
        self.s.drop(self.begin())
        self.begin()


if __name__ == "__main__":
    unittest.main()
