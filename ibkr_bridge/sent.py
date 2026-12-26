"""Merkt sich gesendete Käufe (sent.json) und sperrt den zweiten für denselben Titel.

Der Eintrag entsteht VOR dem Anlegen. So greift die Sperre auch, wenn das Tool keine Antwort bekam
oder die Brücke mittendrin abstürzte. Aufgehoben wird sie nur durch eine ausdrückliche Bestätigung.
"""
import json
import os

SENT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sent.json")
SENDET, ANGELEGT, UNKLAR = "sendet", "angelegt", "unklar"


class Duplicate(RuntimeError):
    pass


class Sent:
    def __init__(self, path=SENT_FILE):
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

    def blocking(self, ticker, mode, day):
        """Angelegte Käufe sperren bis zum Ende ihres Handelstags (DAY-Order).
        Unklare bleiben gesperrt, bis jemand in TWS nachgesehen hat."""
        return [e for e in self.items if e["ticker"] == ticker and e["mode"] == mode
                and (e["status"] != ANGELEGT or e["day"] >= day)]

    def begin(self, ticker, mode, day, shares, created, confirmed=False):
        old = self.blocking(ticker, mode, day)
        if old and not confirmed:
            raise Duplicate(self.text(old))
        self.items = [e for e in self.items if e not in old and (e["status"] != ANGELEGT or e["day"] >= day)]
        entry = {"ticker": ticker, "mode": mode, "day": day, "shares": shares, "created": created,
                 "status": SENDET, "ids": []}
        self.items.append(entry)
        self.save()
        return entry

    def finish(self, entry, status, ids):
        entry["status"], entry["ids"] = status, list(ids)
        self.save()

    def drop(self, entry):
        self.items = [e for e in self.items if e is not entry]
        self.save()

    @staticmethod
    def text(entries):
        def one(e):
            ids = f" (Order {', '.join(map(str, e['ids']))})" if e["ids"] else ""
            was = {ANGELEGT: "angelegt", UNKLAR: "abgebrochen, Reste in TWS möglich",
                   SENDET: "begonnen, Ausgang unbekannt"}[e["status"]]
            return f"{e['created']}: {e['shares']} Stk. {was}{ids}"
        return f"Für {entries[0]['ticker']} gibt es schon einen Kauf. " + " · ".join(map(one, entries))
