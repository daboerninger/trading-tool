"""US-Handelstage der NYSE: Feiertage und verkürzte Tage (Schluss 13:00 ET), nach Regel berechnet.
Außerplanmäßige Schließungen (z. B. Staatstrauer) kennt die Datei nicht.
Abgeglichen mit dem NYSE-Kalender 2026 bis 2028 (test_calendar.py).
"""
from datetime import date, time, timedelta

CLOSE, EARLY_CLOSE = time(16, 0), time(13, 0)


def _nth(year, month, weekday, n):
    """n-ter Wochentag eines Monats (Montag = 0); n = -1 für den letzten."""
    if n > 0:
        d = date(year, month, 1)
        return d + timedelta(days=(weekday - d.weekday()) % 7 + 7 * (n - 1))
    d = date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _easter(y):
    """Ostersonntag (gregorianisch, Algorithmus von Meeus/Butcher)."""
    a, b, c = y % 19, y // 100, y % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * k) // 451
    x = h + k - 7 * m + 114
    return date(y, x // 31, x % 31 + 1)


def _observed(d):
    """Samstag wird am Freitag nachgeholt, Sonntag am Montag."""
    return d + timedelta(days={5: -1, 6: 1}.get(d.weekday(), 0))


def holidays(y):
    new_year = date(y, 1, 1)
    out = {
        _nth(y, 1, 0, 3), _nth(y, 2, 0, 3), _easter(y) - timedelta(days=2), _nth(y, 5, 0, -1),
        _observed(date(y, 6, 19)), _observed(date(y, 7, 4)), _nth(y, 9, 0, 1), _nth(y, 11, 3, 4),
        _observed(date(y, 12, 25)),
    }
    if new_year.weekday() != 5:      # Neujahr am Samstag: der Freitag davor bleibt Handelstag
        out.add(_observed(new_year))
    return out


def is_trading_day(d):
    return d.weekday() < 5 and d not in holidays(d.year)


def close_time(d):
    """Börsenschluss (ET) an einem Handelstag."""
    early = d == _nth(d.year, 11, 3, 4) + timedelta(days=1) or (d.month, d.day) in ((7, 3), (12, 24))
    return EARLY_CLOSE if early else CLOSE


def session_day(now):
    """Handelstag, für den eine jetzt (US-Ostküstenzeit) angelegte Order gilt: heute bis Börsenschluss, sonst der nächste."""
    d = now.date()
    if is_trading_day(d) and now.time() < close_time(d):
        return d
    d += timedelta(days=1)
    while not is_trading_day(d):
        d += timedelta(days=1)
    return d
