"""Korb-Vorschlag für einen Ticker, der in keinem Korb steckt (Knopf „Korb vorschlagen“ im Reiter Themes).

Aufruf:  python3 classify.py TICKER        → JSON auf stdout
Ablauf:  Mac-Dienst (firestore.js watch) startet das Skript auf Anfrage aus dem Tool.

Zwei Signale, die sich gegenseitig prüfen:
  1. Kursverlauf (Hauptsignal): Korrelation der Tagesrenditen RELATIV ZUM QQQ (Marktfaktor heraus) über
     die letzten 60 Bars gegen den Median jedes Korbs. Ein Titel gehört dorthin, wo er mitläuft.
  2. Branche (Gegenprobe): Yahoo-Branche des Tickers gegen die Branchen der Korb-Mitglieder.
Referenz: themes/classify_ref.json, schreibt jeder Lauf von basket_calc.py.
"""
import json
import os
import statistics as st
import sys

from basket_calc import bars, industry, corr, _safe

HERE = os.path.dirname(os.path.abspath(__file__))
# Kalibriert 5.12.2026 an SEZL, MRNA, PRCH, RNG, MANH, KSS, ANF, NVDA, SOFI: Die Korrelation allein greift auch
# Stil-Faktoren auf (KSS → GLP-1 0,53, MANH → Defense Primes 0,64, SOFI → Seltene Erden 0,61, alle ohne Branchenbezug).
# Die richtigen Treffer hatten immer beides (SEZL Fintech 0,45 + 3/6, MANH Workflow-SaaS 0,71 + 4/7, RNG 0,63 + 4/7).
# SOFI und NVDA sind selbst Mitglieder ihrer Körbe; diese Körbe werden seit 5.12. übersprungen (zirkulär).
STARK_CORR, STARK_IND = 0.30, 1 / 3   # Vorschlag: Korrelation UND mindestens ein Drittel der Mitglieder gleiche Branche
KURS_CORR = 0.65                      # nur Kurs: ab hier trotz anderer Branche zeigen, gekennzeichnet
BRANCHE_IND = 0.5                     # nur Branche: ohne Kursvergleich (junges Listing) ab der Hälfte
TOP = 3


def main(sym):
    sym = sym.strip().upper()
    try:
        ref = json.load(open(os.path.join(HERE, "classify_ref.json")))
    except Exception:
        return dict(ticker=sym, fehler="Keine Referenz — einmal „Jetzt rechnen“ ausführen")

    b = _safe(bars, sym)
    ind = _safe(industry, sym)
    info = ind[1] if not isinstance(ind, str) else {}
    if isinstance(b, str):
        return dict(ticker=sym, fehler=f"Kursdaten nicht ladbar ({sym} bei Yahoo unbekannt?)", **info)
    _, data, name = b

    dates = ref["dates"]
    c = [data.get(d, (None,))[0] for d in dates]
    # Rendite des Vortags: erster Referenztag braucht den Close davor
    prev = [d for d in sorted(data) if d < dates[0]]
    c0 = data[prev[-1]][0] if prev else None
    closes = [c0] + c
    ret = [((closes[i] / closes[i - 1] - 1) * 100) if closes[i] and closes[i - 1] else None for i in range(1, len(closes))]
    rel = [None if r is None else r - q for r, q in zip(ret, ref["qqq"])]
    n_bars = sum(r is not None for r in rel)

    hinweise = []
    # Deal-Verdacht wie in basket_calc: kaum Bewegung → korreliert mit nichts
    rows = [data[d] for d in sorted(data)[-20:]]
    if rows:
        adr = st.mean((h - lo) / cl * 100 for cl, h, lo, _ in rows)
        cs = [x[0] for x in rows]
        if adr < 1.0 and (max(cs) / min(cs) - 1) * 100 < 3.0:
            hinweise.append("Deal-Verdacht: kaum Kursbewegung (laufende Übernahme?). Korrelation ist hier aussagelos.")
    if n_bars < 30:
        hinweise.append(f"Nur {n_bars} Handelstage im Vergleichsfenster (junges Listing): Vorschlag nur nach Branche.")

    my_ind = info.get("industry")
    res, drin = [], []
    for bk in ref["baskets"]:
        key = f"{bk['theme']}/{bk['sub']}"
        # schon Mitglied: der Korb-Median enthält den Ticker selbst, der Vergleich wäre zirkulär
        if any(t == sym for t, _ in ref["members"].get(key, [])):
            drin.append(bk["sub"])
            continue
        brel = [None if x is None else x - q for x, q in zip(bk["daily"], ref["qqq"])]
        k = corr(rel, brel) if n_bars >= 30 else None
        mem = ref["members"].get(key, [])
        inds = [i for _, i in mem if i]
        hit = sum(1 for i in inds if my_ind and i == my_ind)
        share = hit / len(inds) if inds else 0
        art = ("stark" if k is not None and k >= STARK_CORR and share >= STARK_IND
               else "kurs" if k is not None and k >= KURS_CORR
               else "branche" if k is None and share >= BRANCHE_IND else None)
        score = (k if k is not None else 0) + .15 * share + (.5 if art == "stark" else 0)
        res.append(dict(theme=bk["theme"], sub=bk["sub"], corr=None if k is None else round(k, 2),
                        ind_hit=hit, ind_n=len(inds), fit=art is not None, art=art, score=round(score, 3)))
    res.sort(key=lambda r: -r["score"])
    top = [r for r in res if r["fit"]][:TOP]
    if not top:
        hinweise.append("Kein weiterer Korb passt: Keiner läuft mit und hat zugleich Titel derselben Branche." if drin else
                        "Kein Korb passt: Kein Korb läuft mit und hat zugleich Titel derselben Branche. Eher ein neues Sub-Theme.")
    return dict(ticker=sym, name=info.get("name") or name, industry=my_ind, sector=info.get("sector"),
                n_bars=n_bars, stand=ref["stand"], vorschlaege=top, naechste=[r for r in res if not r["fit"]][:2],
                hinweise=hinweise, drin=drin)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Aufruf: python3 classify.py TICKER")
    print(json.dumps(main(sys.argv[1]), ensure_ascii=False))
