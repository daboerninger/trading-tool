"""Trading Tool · Reiter Themes — Sub-Theme-Koerbe unterhalb der ETF-Ebene.

Aufruf:  ./run.sh   (rechnet und laedt nach Firestore users/{uid}/themes/latest)
         python3 basket_calc.py --json ZIELDATEI   (nur rechnen)
Quelle:  Yahoo-Tagesbars (1 Jahr), alles selbst aus OHLCV gerechnet.
Koerbe:  baskets.json (Messobjekte, KEINE Kandidaten) · Katalysatoren: news.json

Je Korb (und je Theme = alle eindeutigen Mitglieder):
  * MEDIAN der Mitglieder: 1W / 1M / 3M relativ zum QQQ (5/21/63 Handelstage, pp)
    — Median, nicht Mittel: in 4–11-Titel-Koerben traegt sonst ein Squeeze den Korb
  * Breite: Anteil > 21 EMA, Anteil > 50 SMA, Anteil 1M rel. > 0
  * Wochen>QQQ: Median-1W-rel. > 0 in 4 nicht ueberlappenden Wochen (0/5/10/15 Bars zurueck)
  * Traeger: bester Titel und sein 1M-Abstand zum Median (Einzeltitel-Abhaengigkeit)
  * Faktor-Cluster: Korb-Tagesrenditen der letzten 60 Bars mit Korrelation >= 0,85 → gleicher Faktor
Filter: Ø-Dollarvolumen 20T < 5 Mio. $ → raus. Deal-Verdacht (ADR20 < 1 % UND 20T-Spanne < 3 %) → raus.
Rueckschau: Werte vor dem 'seit'-Datum eines Korbs sind rueckschauverzerrt und werden markiert.
"""
import json
import os
import statistics as st
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
MIN_DVOL = 5e6
WEEKS = 26            # Zeitreise im Scatter: so viele Wochen zurueck
CORR_MIN = 0.85


def bars(sym):
    url = f"https://query2.finance.yahoo.com/v8/finance/chart/{sym}?interval=1d&range=1y"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    r = json.load(urllib.request.urlopen(req, timeout=25))["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    m = r["meta"]
    # Yahoo liefert die juengste Bar gelegentlich mit Close = null (TEAM 3.12.2026) → aus dem Meta-Block fuellen
    if q["close"] and q["close"][-1] is None and m.get("regularMarketPrice"):
        q["close"][-1] = m["regularMarketPrice"]
        q["high"][-1] = q["high"][-1] or m.get("regularMarketDayHigh") or m["regularMarketPrice"]
        q["low"][-1] = q["low"][-1] or m.get("regularMarketDayLow") or m["regularMarketPrice"]
    out = {}
    for t, c, h, lo, v in zip(r["timestamp"], q["close"], q["high"], q["low"], q["volume"]):
        if c is None or h is None or lo is None:
            continue
        out[datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")] = (c, h, lo, v or 0)
    return sym, out, (r["meta"].get("shortName") or r["meta"].get("longName") or "")[:40]


def ema_series(v, n):
    k, out, e = 2 / (n + 1), [], None
    for i, x in enumerate(v):
        if x is None:
            out.append(e)
            continue
        e = x if e is None else x * k + e * (1 - k)
        out.append(e if i >= n - 1 else None)
    return out


def med(xs):
    xs = [x for x in xs if x is not None]
    return round(st.median(xs), 2) if xs else None


def share(flags):
    flags = [f for f in flags if f is not None]
    return round(100 * sum(flags) / len(flags)) if flags else None


def corr(a, b):
    pairs = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    if len(pairs) < 30:
        return None
    xs, ys = zip(*pairs)
    mx, my = st.mean(xs), st.mean(ys)
    sx = sum((x - mx) ** 2 for x in xs) ** .5
    sy = sum((y - my) ** 2 for y in ys) ** .5
    return sum((x - mx) * (y - my) for x, y in pairs) / (sx * sy) if sx and sy else None


def main():
    args = sys.argv[1:]
    out_json = args[args.index("--json") + 1] if "--json" in args else None
    cfg = json.load(open(os.path.join(HERE, "baskets.json")))
    themes = cfg["themes"]
    tickers = sorted({t for th in themes.values() for b in th.values() for t in b["t"]})

    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(lambda s: _safe(bars, s), ["QQQ"] + tickers))
    data, names, errors = {}, {}, []
    for r in res:
        if isinstance(r, str):
            errors.append(r)
        else:
            data[r[0]], names[r[0]] = r[1], r[2]
    dates = sorted(data["QQQ"])
    N = len(dates)
    qc = [data["QQQ"][d][0] for d in dates]

    # --- je Ticker: Serien auf QQQ-Kalender ---
    T = {}
    for s in tickers:
        if s not in data:
            continue
        row = [data[s].get(d) for d in dates]
        c = [x[0] if x else None for x in row]
        if c[-1] is None or sum(x is not None for x in c) < 30:   # junge Listings (WQEY seit 5.10.) zaehlen, 3M bleibt dann leer
            errors.append(f"{s}: zu wenig Bars / letzte Bar fehlt")
            continue
        e21, s50 = ema_series(c, 21), [None] * N
        for i in range(49, N):
            w = c[i - 49:i + 1]
            if None not in w:
                s50[i] = sum(w) / 50
        tr = [((x[1] - x[2]) / x[0] * 100) if x else None for x in row]
        dv = [x[0] * x[3] if x else None for x in row]
        T[s] = dict(c=c, e21=e21, s50=s50, tr=tr, dv=dv, row=row)

    def rel(s, i, n):
        c = T[s]["c"]
        if i - n < 0 or c[i] is None or c[i - n] is None:
            return None
        return (c[i] / c[i - n] - 1) * 100 - (qc[i] / qc[i - n] - 1) * 100

    # --- Filter am letzten Bar ---
    last = N - 1
    excluded = {}
    for s in list(T):
        dvs = [x for x in T[s]["dv"][-20:] if x is not None]
        trs = [x for x in T[s]["tr"][-20:] if x is not None]
        cs = [x for x in T[s]["c"][-20:] if x is not None]
        adr = st.mean(trs) if trs else 0
        span = (max(cs) / min(cs) - 1) * 100 if cs else 0
        if dvs and st.mean(dvs) < MIN_DVOL:
            excluded[s] = f"Ø $-Vol 20T {st.mean(dvs) / 1e6:.1f} Mio."
        elif adr < 1.0 and span < 3.0:
            excluded[s] = f"Deal-Verdacht (ADR {adr:.2f} %, Spanne {span:.1f} %)"
    live = [s for s in T if s not in excluded]

    def member_stats(s, i):
        t = T[s]
        c = t["c"][i]
        return {
            "w": rel(s, i, 5), "m": rel(s, i, 21), "q": rel(s, i, 63),
            "a21": (c > t["e21"][i]) if c and t["e21"][i] else None,
            "a50": (c > t["s50"][i]) if c and t["s50"][i] else None,
        }

    def agg(members, i):
        ms = [member_stats(s, i) for s in members]
        return {
            "w": med(m["w"] for m in ms), "m": med(m["m"] for m in ms), "q": med(m["q"] for m in ms),
            "b21": share(m["a21"] for m in ms), "b50": share(m["a50"] for m in ms),
            "pos": share((m["m"] > 0) if m["m"] is not None else None for m in ms),
        }

    idx = [last - 5 * k for k in range(WEEKS, -1, -1) if last - 5 * k >= 63]
    groups = []   # (theme, sub|None, members, seit)
    for th, subs in themes.items():
        allm = sorted({t for b in subs.values() for t in b["t"] if t in live})
        groups.append((th, None, allm, min(b["seit"] for b in subs.values())))
        for sub, b in subs.items():
            groups.append((th, sub, [t for t in b["t"] if t in live], b["seit"]))

    out = []
    for th, sub, mem, seit in groups:
        if len(mem) < 3:
            out.append(dict(theme=th, sub=sub, n=len(mem), zuwenig=True, members=mem))
            continue
        hist = [dict(d=dates[i], **agg(mem, i)) for i in idx]
        now = hist[-1]
        weeks = sum(1 for k in (0, 5, 10, 15) if (agg(mem, last - k)["w"] or 0) > 0)
        mrows = []
        for s in mem:
            m = member_stats(s, last)
            mrows.append(dict(s=s, name=names.get(s, ""), w=_r(m["w"]), m=_r(m["m"]), q=_r(m["q"]),
                              a21=m["a21"], a50=m["a50"]))
        mrows.sort(key=lambda r: -(r["m"] if r["m"] is not None else -999))
        top = mrows[0]
        daily = [med(((T[s]["c"][i] / T[s]["c"][i - 1] - 1) * 100) if T[s]["c"][i] and T[s]["c"][i - 1] else None
                     for s in mem) for i in range(N - 60, N)]
        out.append(dict(theme=th, sub=sub, n=len(mem), seit=seit, now=now, hist=hist, weeks=weeks,
                        traeger=dict(s=top["s"], gap=_r((top["m"] or 0) - (now["m"] or 0))),
                        members=mrows, _daily=daily))

    # --- News-Abgleich: lief der Preis VOR der Nachricht? ---
    npath = os.path.join(HERE, "news.json")
    news = json.load(open(npath)) if os.path.exists(npath) else {}
    for g in out:
        if g.get("zuwenig") or g["sub"] not in news:
            continue
        g["news"] = []
        for n in news[g["sub"]]:
            pre = max((i for i, d in enumerate(dates) if d < n["d"]), default=None)
            if pre is None:
                continue
            mem = [m["s"] for m in g["members"]]
            a = agg(mem, pre)
            seit = med(((T[s]["c"][last] / T[s]["c"][pre] - 1) * 100) - (qc[last] / qc[pre] - 1) * 100 for s in mem)
            g["news"].append(dict(n, vor=dates[pre], w_vor=a["w"], m_vor=a["m"], danach=seit))

    subs_ok = [g for g in out if g["sub"] and not g.get("zuwenig")]
    for g in subs_ok:
        g["faktor"] = sorted(h["sub"] for h in subs_ok if h is not g and (corr(g["_daily"], h["_daily"]) or 0) >= CORR_MIN)
    for g in out:
        g.pop("_daily", None)

    payload = dict(stand=dates[-1], erzeugt=datetime.now().strftime("%Y-%m-%d %H:%M"), dates=[dates[i] for i in idx],
                   groups=out, excluded=excluded, errors=errors, n_tickers=len(live))
    _print(payload)
    if out_json:
        json.dump(payload, open(out_json, "w"), ensure_ascii=False)



def _safe(fn, s):
    err = None
    for _ in range(2):          # ein zweiter Versuch: Yahoo liefert sporadisch 502/leere Antworten
        try:
            return fn(s)
        except Exception as e:
            err = e
    return f"{s}: Ladefehler {err}"


def _r(x):
    return None if x is None else round(x, 2)


def f(v):
    return "—" if v is None else f"{v:+.2f}".replace(".", ",").replace("-", "−")


def _print(p):
    print(f"Stand Close {p['stand']} · {p['n_tickers']} Titel im Messbestand")
    print("| Theme | Sub-Theme | n | 1W rel. | 1M rel. | 3M rel. | Wochen>QQQ | >21EMA | >50SMA | 1M>0 | Traeger (+pp ueber Median) | gleicher Faktor |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    rows = [g for g in p["groups"] if not g.get("zuwenig")]
    rows.sort(key=lambda g: (g["sub"] is None, -(g["now"]["m"] or -999)))
    for g in rows:
        n = g["now"]
        print(f"| {g['theme']} | {g['sub'] or '**(Theme gesamt)**'} | {g['n']} | {f(n['w'])} | {f(n['m'])} | {f(n['q'])} | "
              f"{g['weeks']}/4 | {n['b21']} % | {n['b50']} % | {n['pos']} % | {g['traeger']['s']} ({f(g['traeger']['gap'])}) | "
              f"{', '.join(g.get('faktor', [])) or '—'} |")
    for g in p["groups"]:
        for n in g.get("news", []):
            print(f"📰 {g['sub']} · {n['d']}: {n['t'][:90]}… — Vorlauf bis {n['vor']}: 1W {f(n['w_vor'])} / 1M {f(n['m_vor'])} pp; "
                  f"seitdem {f(n['danach'])} pp gg. QQQ")
    for g in p["groups"]:
        if g.get("zuwenig"):
            print(f"⚠️ {g['theme']} / {g['sub']}: nur {g['n']} Titel nach Filter — nicht gerechnet")
    if p["excluded"]:
        print("Ausgeschlossen: " + " · ".join(f"{k} ({v})" for k, v in sorted(p["excluded"].items())))
    if p["errors"]:
        print("Ladefehler: " + " · ".join(p["errors"]))


if __name__ == "__main__":
    main()
