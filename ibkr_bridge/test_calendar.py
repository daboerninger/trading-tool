"""Tests für die US-Handelstage. Soll-Daten: NYSE-Kalender 2026 bis 2028.
Start:  .venv/bin/python -m unittest test_calendar -v
"""
import unittest
from datetime import date, datetime, time, timedelta

from us_calendar import EARLY_CLOSE, close_time, holidays, is_trading_day, session_day

NYSE = {
    2026: "01-01 01-19 02-16 04-03 05-25 06-19 07-03 09-07 11-26 12-25",
    2027: "01-01 01-18 02-15 03-26 05-31 06-18 07-05 09-06 11-25 12-24",
    2028: "01-17 02-21 04-14 05-29 06-19 07-04 09-04 11-23 12-25",
}
EARLY = {2026: "11-27 12-24", 2027: "11-26", 2028: "07-03 11-24"}


class Kalender(unittest.TestCase):
    def test_feiertage(self):
        for y, soll in NYSE.items():
            self.assertEqual(sorted(f"{d:%m-%d}" for d in holidays(y)), soll.split(), y)

    def test_verkuerzte_tage(self):
        for y, soll in EARLY.items():
            tage = [date(y, 1, 1) + timedelta(days=i) for i in range(366)]
            ist = [f"{d:%m-%d}" for d in tage if d.year == y and is_trading_day(d) and close_time(d) == EARLY_CLOSE]
            self.assertEqual(ist, soll.split(), y)

    def test_handelstag_der_order(self):
        for jetzt, soll in [
            ("2026-12-24 12:59", "2026-12-24"), ("2026-12-24 13:00", "2026-12-28"),
            ("2026-12-25 13:05", "2026-12-28"), ("2026-12-28 08:00", "2026-12-28"),
            ("2026-12-28 15:59", "2026-12-28"), ("2026-12-28 16:00", "2026-12-29"),
            ("2026-12-31 17:00", "2027-01-04"), ("2027-01-15 17:00", "2027-01-19"),
            ("2027-03-25 17:00", "2027-03-29"), ("2027-12-31 17:00", "2028-01-03"),
        ]:
            self.assertEqual(session_day(datetime.fromisoformat(jetzt)).isoformat(), soll, jetzt)


if __name__ == "__main__":
    unittest.main()
