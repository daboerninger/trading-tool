"""Branchen-Körbe unabhängig von Daniels Trades (Weg 2, 6.12.2026).

Aufruf:  python3 industry_scan.py            → themes/industry_scan.json + Tabelle auf stdout
         python3 industry_scan.py --midcap   → Börsenwert 1–30 Mrd. $ → themes/industry_scan_midcap.json

Regel (festgelegt VOR dem ersten Blick auf die Ergebnisse):
  1. Universum: Nasdaq-Screener, alle US-gelisteten Aktien (NASDAQ/NYSE/AMEX), ohne Warrants, Units,
     Rights, Vorzugsaktien und Notes.
  2. Grobfilter: Kurs > 10 $, Börsenwert > 1 Mrd. $ (--midcap: 1–30 Mrd. $, gesetzt 6.12. nach Sicht der Megacap-Liste), heutiger Dollar-Umsatz > 10 Mio. $.
  3. Handelbar wie im Reiter Themes: Close > 10 $ und Ø-Dollar-Umsatz der letzten 20 Bars > 50 Mio. $ (Yahoo).
  4. Branche: Yahoo-Branche (dieselbe Quelle wie der Korb-Vorschlag).
  5. Korb je Branche: die bis zu 8 umsatzstärksten handelbaren Titel; die Branche zählt ab 5 handelbaren Titeln.
  6. Deal-Verdacht (Ø-Tagesspanne < 1 % und 20-Tage-Spanne < 3 %) fliegt raus und wird gelistet.
Keine Auswahl nach Ermessen. Welche Branchen Körbe werden, entscheidet Daniel.
"""
import json
import os
import statistics as st
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from basket_calc import bars, load_industries, _safe

HERE = os.path.dirname(os.path.abspath(__file__))
MIN_N, TOP, MIN_DVOL = 5, 8, 50e6
MIDCAP = "--midcap" in sys.argv
CAP_MAX = 30e9 if MIDCAP else float("inf")
SKIP = ("warrant", "unit", "right", "preferred", "notes due", "depositary shares, each representing")


def universe():
    req = urllib.request.Request("https://api.nasdaq.com/api/screener/stocks?tableonly=true&download=true",
                                 headers={"User-Agent": "Mozilla/5.0"})
    rows = json.load(urllib.request.urlopen(req, timeout=60))["data"]["rows"]
    out = []
    for r in rows:
        s, name = r["symbol"].strip(), r["name"].lower()
        if not s or any(c in s for c in "^/ ") or any(k in name for k in SKIP):
            continue
        try:
            px = float(r["lastsale"].replace("$", "").replace(",", ""))
            cap = float(r["marketCap"] or 0)
            vol = float(r["volume"] or 0)
        except ValueError:
            continue
        if px > 10 and 1e9 < cap <= CAP_MAX and px * vol > 10e6:
            out.append(dict(s=s.replace(".", "-"), name=r["name"], cap=cap))
    return out


def stats(sym):
    b = _safe(bars, sym)
    if isinstance(b, str):
        return sym, None
    _, data, _ = b
    rows = [data[d] for d in sorted(data)[-20:]]
    if len(rows) < 20:
        return sym, dict(dvol=0, close=rows[-1][0] if rows else 0, deal=False, kurz=True)
    dvol = st.mean(c * v for c, _, _, v in rows)
    adr = st.mean((h - lo) / c * 100 for c, h, lo, _ in rows)
    cs = [r[0] for r in rows]
    deal = adr < 1.0 and (max(cs) / min(cs) - 1) * 100 < 3.0
    return sym, dict(dvol=dvol, close=cs[-1], deal=deal, kurz=False)


def main():
    U = universe()
    print(f"Universum nach Grobfilter: {len(U)}", file=sys.stderr)
    with ThreadPoolExecutor(8) as ex:
        S = dict(ex.map(stats, [u["s"] for u in U]))
    ok = [u for u in U if S.get(u["s"]) and S[u["s"]]["close"] > 10 and S[u["s"]]["dvol"] > MIN_DVOL]
    deals = [u["s"] for u in ok if S[u["s"]]["deal"]]
    ok = [u for u in ok if not S[u["s"]]["deal"]]
    print(f"handelbar: {len(ok)} (Deal-Verdacht raus: {len(deals)})", file=sys.stderr)
    ind = load_industries([u["s"] for u in ok])
    cache = json.load(open(os.path.join(HERE, "industry_cache.json")))

    # bestehende Körbe: welche Branche dominiert wo (Anteil der Mitglieder)
    ref = json.load(open(os.path.join(HERE, "classify_ref.json")))
    in_korb = {t: k for k, m in ref["members"].items() for t, _ in m}

    by = {}
    for u in ok:
        i = ind.get(u["s"])
        if not i:
            continue
        by.setdefault(i, []).append(dict(s=u["s"], name=u["name"], dvol=round(S[u["s"]]["dvol"] / 1e6),
                                         korb=in_korb.get(u["s"])))
    res = []
    for i, xs in by.items():
        if len(xs) < MIN_N:
            continue
        xs.sort(key=lambda x: -x["dvol"])
        top = xs[:TOP]
        sector = next((cache.get(x["s"], {}).get("sector") for x in top if cache.get(x["s"], {}).get("sector")), None)
        res.append(dict(industry=i, sector=sector, n_handelbar=len(xs), korb=top,
                        schon_im_korb=sum(1 for x in top if x["korb"])))
    res.sort(key=lambda r: (r["sector"] or "", -r["n_handelbar"]))
    out = dict(regel=__doc__.split("Regel")[1].strip(), universum=len(U), handelbar=len(ok), deal_verdacht=deals,
               branchen=res)
    json.dump(out, open(os.path.join(HERE, "industry_scan_midcap.json" if MIDCAP else "industry_scan.json"), "w"), ensure_ascii=False, indent=1)
    for r in res:
        print(f"{r['sector']} / {r['industry']} ({r['n_handelbar']} handelbar, {r['schon_im_korb']}/{len(r['korb'])} schon im Korb): "
              + " ".join(x["s"] + ("°" if x["korb"] else "") for x in r["korb"]))


if __name__ == "__main__":
    main()
