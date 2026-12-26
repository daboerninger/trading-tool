"""Baut die Orders für TWS — ohne Verbindung, damit testbar (test_orders.py).

⭐ Variante 1 (23.12.2026, Standard beim 3-Stopp-Modell): je Block ein EIGENER Kauf mit genau EINEM
angehängten Stopp. TWS gibt einem angehängten Stopp immer die Stückzahl seines Kaufs — hier passt sie
deshalb von selbst, und nach dem Übermitteln liegt alles bei IBKR (kein laufender Mac nötig).
"""


def build_brackets(o, Order, next_id, split_buys=True):
    """Liefert [(Kauf, Stopp), ...]: ein Paar je Block, ohne Blöcke (oder split_buys=False) ein Paar über alles.
    Alles transmit=False."""
    if o.get("stops") and split_buys:
        blocks = list(o["stops"])
    else:
        blocks = [(o["stop"], o["shares"])]
    if sum(q for _, q in blocks) != o["shares"]:
        raise ValueError("Blöcke ergeben nicht die Stückzahl")
    pairs = []
    for price, qty in blocks:
        buy = Order(action="BUY", orderType="STP LMT", totalQuantity=qty, auxPrice=o["trigger"],
                    lmtPrice=o["limit"], tif="DAY", outsideRth=False, transmit=False)
        if o.get("good_after"):
            # Kauf erst ab dieser Uhrzeit aktiv (TWS: „Good After Time“). Der Stopp hängt am Kauf
            # und wird ohnehin erst nach dessen Ausführung scharf.
            buy.goodAfterTime = o["good_after"]
        buy.orderId = next_id()
        stop = Order(action="SELL", orderType="STP", totalQuantity=qty, auxPrice=price, tif="GTC", transmit=False)
        if o.get("stop_limit"):
            stop.orderType, stop.lmtPrice = "STP LMT", o["stop_limit"]
        stop.parentId = buy.orderId
        # Nummer sofort nach der des Kaufs ziehen: TWS verlangt steigende Nummern in Sendereihenfolge
        # (sonst Fehler 103 „Doppelt vorhandene Order-ID“ ab dem zweiten Paar).
        stop.orderId = next_id()
        pairs.append((buy, stop))
    return pairs


# Antworten von TWS auf einen Löschwunsch, nach denen die Order sicher weg ist:
# 202 storniert, 135/10147 gibt es dort nicht. Alles andere (z. B. 161) heißt: sie kann noch da sein.
GONE_CODES = {135, 202, 10147}
CANCEL_WAIT = 3.0


class PlaceError(RuntimeError):
    """leftover: Ordernummern, deren Löschung TWS nicht bestätigt hat."""
    def __init__(self, msg, leftover=()):
        super().__init__(msg)
        self.leftover = list(leftover)


def cancel_all(ib, trades, reader=None):
    """Löscht die Orders und liefert die Nummern, die danach noch in TWS stehen können.
    Den lokalen Status nicht verwenden: ib_insync setzt ihn schon beim Löschwunsch auf Cancelled."""
    ids, codes = [t.order.orderId for t in trades], {}

    def on_error(req_id, code, msg="", contract=None):
        if req_id in ids:
            codes.setdefault(req_id, set()).add(code)

    ib.errorEvent += on_error
    try:
        for t in trades:
            try:
                ib.cancelOrder(t.order)
            except Exception:
                pass                      # keine Antwort = nicht bestätigt
        waited = 0.0
        while waited < CANCEL_WAIT and any(i not in codes for i in ids):
            try:
                ib.sleep(0.25)
            except Exception:
                break
            waited += 0.25
    finally:
        ib.errorEvent -= on_error
    still_open = set()
    if reader:
        try:
            still_open = {o["orderId"] for o in reader() if o["clientId"] == trades[0].order.clientId}
        except Exception:
            pass                          # Rücklesen kann nur Reste finden, nie eine Löschung beweisen
    return [i for i in ids if not codes.get(i) or codes[i] - GONE_CODES or i in still_open]


def place_brackets(ib, contract, pairs, reader=None):
    """Legt alle Paare an. Scheitert eines mittendrin, werden die schon angelegten storniert —
    es soll nie eine halbe Aufteilung zum Übermitteln bereitliegen. Was TWS nicht bestätigt löscht,
    steht mit Nummer in der Meldung."""
    trades = []
    try:
        for buy, stop in pairs:
            trades.append(ib.placeOrder(contract, buy))
            trades.append(ib.placeOrder(contract, stop))
        ib.sleep(1.0)
        bad = [t.order.orderId for t in trades if t.orderStatus.status in ("Cancelled", "ApiCancelled")]
        if bad:
            raise RuntimeError(f"TWS hat Order {bad} abgelehnt")
    except Exception as e:
        if not trades:
            raise PlaceError(str(e)) from e
        left = cancel_all(ib, trades, reader)
        hint = (f"⛔ Order {left} NICHT bestätigt gelöscht: in TWS von Hand löschen, nicht übermitteln" if left
                else "angelegte Orders storniert, von TWS bestätigt")
        raise PlaceError(f"{e} — {hint}", left) from e
    return [t.order.orderId for t in trades]


def order_text(o, split_buys, after_fill):
    """Klartext für Tool und Log."""
    kopf, stops = f"STP LMT {o['trigger']}/{o['limit']} DAY", o.get("stops")
    if stops and len(stops) > 1 and split_buys:
        s = (f"{o['ticker']}: {len(stops)} GETRENNTE KÄUFE (zusammen {o['shares']}) {kopf} · "
             + " / ".join(f"{q} Stk. mit STOPP {p}" for p, q in stops) + f" GTC · alle {len(stops)} Käufe übermitteln")
    else:
        if stops and len(stops) > 1:
            stop = f"STP {o['stop']} GTC über {o['shares']} · " + (
                "nach dem Kauf Aufteilung " + " / ".join(f"{q}× {p}" for p, q in stops) if after_fill
                else "Aufteilung aus — selbst in TWS")
        else:
            p = stops[0][0] if stops and split_buys else o["stop"]
            stop = f"STP LMT {p}/{o['stop_limit']} GTC" if o.get("stop_limit") else f"STP {p} GTC"
        s = f"{o['ticker']}: KAUF {o['shares']} {kopf} · STOPP {stop}"
    return s + (f" · {o['good_after_txt']}" if o.get("good_after_txt") else "")
