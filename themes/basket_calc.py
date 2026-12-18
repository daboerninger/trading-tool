"""Trading Tool · Reiter Themes — Sub-Theme-Koerbe unterhalb der ETF-Ebene.

Aufruf:  ./run.sh   (Export aus Firestore → rechnen → Upload; taeglich Mo–Sa 8:00 per LaunchAgent)
         python3 basket_calc.py --cfg CFG.json --json OUT.json [--force]
         Exit-Code 3 = kein neuer Handelstag seit dem letzten Lauf (nichts hochzuladen).
Quelle:  Yahoo-Tagesbars (1 Jahr), alles selbst aus OHLCV gerechnet. Nur ABGESCHLOSSENE Handelstage:
         eine Tageskerze von heute (US-Zeit) vor 16:15 ET wird verworfen (Vorboerse ab 10:00 MEZ).
Koerbe:  aus Firestore settings/themes_config (im Tool pflegbar) — Messobjekte, KEINE Kandidaten.

Je Korb (und je Theme = alle eindeutigen Mitglieder):
  * MEDIAN der Mitglieder: 1W / 1M / 3M relativ zum QQQ (5/21/63 Handelstage, pp)
  * Breite: Anteil > 21 EMA, > 50 SMA, 1M rel. > 0
  * Wochen>QQQ: Median-1W-rel. > 0 in 4 nicht ueberlappenden Wochen (0/5/10/15 Bars zurueck)
  * Traeger, Faktor-Cluster (Korrelation Korb-Tagesrenditen >= 0,85, 60 Bars)
  * News-Vorlauf: Korb vor dem Nachrichtendatum vs. seitdem
Signale (nur Sub-Themes, nur beim Ueberschreiten — kein taegliches Wiederholen), Schwellen aus rules:
  Sprung · Persistenz · Breite · Kippt.  Jedes Signal friert seine Mitglieder ein; der Rueckblick
  misst danach 5/10/20 Handelstage den Korb-Median relativ zum QQQ ab dem Signal-Close.
Schlagzeilen: Yahoo-News je Mitglied fuer Koerbe mit neuem Signal + Top 5 nach 1W; eine Meldung,
  die bei >= 2 Mitgliedern auftaucht, ist ein Katalysator-Kandidat.
Filter: Ø-Dollarvolumen 20T < 5 Mio. $ → raus (Messbestand). Handelbar = Kurs > handel_preis UND Ø-$-Vol > handel_dvol_mio
  (Default 10 $ / 50 Mio. $ wie Daniels Watchlist); Signal mit < 2 handelbaren Titeln = 'nur beobachten'.
  Deal-Verdacht (ADR20 < 1 % UND 20T-Spanne < 3 %) → raus.
"""
import json
import re
import statistics as st
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

MIN_DVOL = 5e6
WEEKS = 26
CORR_MIN = 0.85
ET = ZoneInfo("America/New_York")
UA = {"User-Agent": "Mozilla/5.0"}
NAEHERUNG = []          # Tages-Closes, die aus Stundenkerzen zusammengesetzt wurden


# ───────────────────────────── Daten ─────────────────────────────
def _get(url):
    return json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25))


def bars(sym):
    r = _get(f"https://query2.finance.yahoo.com/v8/finance/chart/{sym}?interval=1d&range=1y")["chart"]["result"][0]
    q, m = r["indicators"]["quote"][0], r["meta"]
    # Yahoo liefert die juengste Bar gelegentlich mit Close = null (TEAM 3.12.2026) → aus dem Meta-Block fuellen
    if q["close"] and q["close"][-1] is None and m.get("regularMarketPrice"):
        q["close"][-1] = m["regularMarketPrice"]
        q["high"][-1] = q["high"][-1] or m.get("regularMarketDayHigh") or m["regularMarketPrice"]
        q["low"][-1] = q["low"][-1] or m.get("regularMarketDayLow") or m["regularMarketPrice"]
    now_et = datetime.now(ET)
    open_day = now_et.strftime("%Y-%m-%d") if (now_et.hour, now_et.minute) < (16, 15) else None
    day = lambda t: datetime.fromtimestamp(t, timezone.utc).astimezone(ET).strftime("%Y-%m-%d")
    out, gaps = {}, []
    for t, c, h, lo, v in zip(r["timestamp"], q["close"], q["high"], q["low"], q["volume"]):
        d = day(t)
        if d == open_day:            # angefangener Handelstag → verwerfen
            continue
        if c is None or h is None or lo is None:
            gaps.append(d)
            continue
        out[d] = (c, h, lo, v or 0)
    # Luecke in den letzten Tagen (Yahoo: Tages-Close = null, TEAM 3.12.2026) → aus Stundenkerzen zusammensetzen
    recent = [d for d in gaps if d >= day(r["timestamp"][-8])]
    if recent:
        h1 = _get(f"https://query2.finance.yahoo.com/v8/finance/chart/{sym}?interval=60m&range=1mo")["chart"]["result"][0]
        hq = h1["indicators"]["quote"][0]
        for d in recent:
            rows = [(c, h, lo, v) for t, c, h, lo, v in zip(h1["timestamp"], hq["close"], hq["high"], hq["low"], hq["volume"])
                    if day(t) == d and c is not None]
            if rows:
                out[d] = (rows[-1][0], max(x[1] for x in rows), min(x[2] for x in rows), sum(x[3] or 0 for x in rows))
                NAEHERUNG.append(f"{sym} {d}")
    return sym, out, (m.get("shortName") or m.get("longName") or "")[:40]


def industry(sym):
    """Branche aus der Yahoo-Suche (kein Crumb nötig). Für den Korb-Vorschlag (classify.py)."""
    r = _get(f"https://query2.finance.yahoo.com/v1/finance/search?q={sym}&quotesCount=5&newsCount=0")
    q = next((x for x in r.get("quotes", []) if x.get("symbol") == sym), None) or {}
    return sym, dict(industry=q.get("industryDisp") or q.get("industry"), sector=q.get("sectorDisp") or q.get("sector"),
                     name=q.get("longname") or q.get("shortname"), typ=q.get("quoteType"))


def load_industries(tickers):
    """Branchen-Cache themes/industry_cache.json; Einträge älter als 30 Tage werden neu geholt."""
    import os, time
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "industry_cache.json")
    try:
        cache = json.load(open(path))
    except Exception:
        cache = {}
    now = time.time()
    todo = [t for t in tickers if t not in cache or now - cache[t].get("at", 0) > 30 * 86400 or not cache[t].get("industry")]
    if todo:
        with ThreadPoolExecutor(8) as ex:
            for r in ex.map(lambda t: _safe(industry, t), todo):
                if not isinstance(r, str):
                    cache[r[0]] = dict(r[1], at=now)
        tmp = path + ".tmp"
        json.dump(cache, open(tmp, "w"), ensure_ascii=False, indent=0)
        os.replace(tmp, path)
    return {t: cache.get(t, {}).get("industry") for t in tickers}


def news(sym):
    r = _get(f"https://query2.finance.yahoo.com/v1/finance/search?q={sym}&newsCount=10&quotesCount=0")
    return sym, r.get("news", [])


def _safe(fn, s):
    err = None
    for _ in range(2):          # zweiter Versuch: Yahoo liefert sporadisch 502/leere Antworten
        try:
            return fn(s)
        except Exception as e:
            err = e
    return f"{s}: Ladefehler {err}"


# ───────────────────────────── Rechnen ─────────────────────────────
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


# Deepvue Theme Tracker = Rendite dieser ETFs, Today auf ±0,01 gegen Yahoo verifiziert (10 Sessions, 9.–20.11.2026)
DEEPVUE_ETF = {"QTUM": "Quantum", "HACK": "Cybersecurity", "SMH": "Semiconductors", "AIQ": "AI", "IGV": "Software",
               "ITA": "Aerospace", "VHT": "HealthCare", "IBB": "Biotechnology", "ARKG": "Genomics", "BOTZ": "Robotics",
               "XLU": "Utilities", "TAN": "Solar", "WGMI": "Bitcoin Miners", "IBIT": "Bitcoin", "XLB": "Materials",
               "FFTY": "Growth Stocks", "OIH": "Oil & Gas", "XTL": "Telecom", "KWEB": "China Internet", "XLI": "Industrials",
               "IYT": "Transports", "XRT": "Retail", "XLRE": "Real Estate", "KBE": "Banks", "IHI": "Medical",
               "SLX": "Steel", "GDX": "Gold Miners", "SIL": "Silver Miners", "ITB": "Home Construction", "JETS": "Airlines",
               "SOCL": "Social Media"}


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40]


def main():
    a = sys.argv[1:]
    cfg = json.load(open(a[a.index("--cfg") + 1]))
    out_json = a[a.index("--json") + 1]
    force = "--force" in a
    themes, rules, newsmap = cfg["themes"], cfg["rules"], cfg.get("news", {})
    open_signals = cfg.get("signals", [])
    etf_map = {k: v.strip().upper() for k, v in (cfg.get("etf_map") or {}).items() if v and v.strip()}
    etfs = sorted(set(etf_map.values()))
    tickers = sorted({t for th in themes.values() for b in th.values() for t in b["t"]}
                     | {t for s in open_signals for t in s.get("members", [])})

    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(lambda s: _safe(bars, s), ["QQQ"] + tickers + [e for e in etfs if e not in tickers]))
    data, names, errors = {}, {}, []
    for r in res:
        (errors.append(r) if isinstance(r, str) else (data.__setitem__(r[0], r[1]), names.__setitem__(r[0], r[2])))
    if "QQQ" not in data:
        raise SystemExit("QQQ nicht ladbar — Yahoo nicht erreichbar?")
    dates = sorted(data["QQQ"])
    N, last = len(dates), len(dates) - 1
    stand = dates[-1]
    if not force and cfg.get("last_stand") and stand <= cfg["last_stand"]:
        print(f"Kein neuer Handelstag (Stand {stand} = letzter Lauf).")
        sys.exit(3)
    qc = [data["QQQ"][d][0] for d in dates]

    T = {}
    for s in tickers + [e for e in etfs if e not in tickers]:
        if s not in data:
            continue
        row = [data[s].get(d) for d in dates]
        c = [x[0] if x else None for x in row]
        if c[-1] is None or sum(x is not None for x in c) < 30:   # junge Listings zaehlen, 3M bleibt dann leer
            errors.append(f"{s}: zu wenig Bars / letzte Bar fehlt")
            continue
        s50 = [None] * N
        for i in range(49, N):
            w = c[i - 49:i + 1]
            if None not in w:
                s50[i] = sum(w) / 50
        T[s] = dict(c=c, e21=ema_series(c, 21), s50=s50,
                    tr=[((x[1] - x[2]) / x[0] * 100) if x else None for x in row],
                    dv=[x[0] * x[3] if x else None for x in row])

    def rel(s, i, n):
        c = T[s]["c"]
        if i - n < 0 or i > last or c[i] is None or c[i - n] is None:
            return None
        return (c[i] / c[i - n] - 1) * 100 - (qc[i] / qc[i - n] - 1) * 100

    excluded = {}
    for s in [x for x in T if x in tickers]:
        dvs = [x for x in T[s]["dv"][-20:] if x is not None]
        trs = [x for x in T[s]["tr"][-20:] if x is not None]
        cs = [x for x in T[s]["c"][-20:] if x is not None]
        adr = st.mean(trs) if trs else 0
        span = (max(cs) / min(cs) - 1) * 100 if cs else 0
        if dvs and st.mean(dvs) < MIN_DVOL:
            excluded[s] = f"Ø $-Vol 20T {st.mean(dvs) / 1e6:.1f} Mio."
        elif adr < 1.0 and span < 3.0:
            excluded[s] = f"Deal-Verdacht (ADR {adr:.2f} %, Spanne {span:.1f} %)"
    live = [s for s in T if s in tickers and s not in excluded]

    # Handelbar nach Daniels Watchlist-Kriterien (trading_rules.json screening): Kurs > 10 $, Ø-$-Vol 20T > 50 Mio.
    H_PX, H_DV = rules.get("handel_preis", 10), rules.get("handel_dvol_mio", 50)
    def liq(s):
        dvs = [x for x in T[s]["dv"][-20:] if x is not None]
        return T[s]["c"][last], (st.mean(dvs) / 1e6 if dvs else 0)
    HANDEL = {s: (liq(s)[0] > H_PX and liq(s)[1] > H_DV) for s in live}

    def mstat(s, i):
        t, c = T[s], T[s]["c"][i]
        return {"w": rel(s, i, 5), "m": rel(s, i, 21), "q": rel(s, i, 63),
                "a21": (c > t["e21"][i]) if c and t["e21"][i] else None,
                "a50": (c > t["s50"][i]) if c and t["s50"][i] else None}

    def agg(mem, i):
        ms = [mstat(s, i) for s in mem]
        return {"w": med(m["w"] for m in ms), "m": med(m["m"] for m in ms), "q": med(m["q"] for m in ms),
                "b21": share(m["a21"] for m in ms), "b50": share(m["a50"] for m in ms),
                "pos": share((m["m"] > 0) if m["m"] is not None else None for m in ms)}

    def weeks_at(mem, i):
        return sum(1 for k in (0, 5, 10, 15) if i - k >= 5 and (agg(mem, i - k)["w"] or 0) > 0)

    # Zeitleiste fuer den Regler im Tool: jeder Handelstag der letzten WEEKS Wochen (bis 18.12.2026: nur jeder 5.)
    idx = [i for i in range(max(63, last - 5 * WEEKS), last + 1)]
    groups = []
    for th, subs in themes.items():
        allm = sorted({t for b in subs.values() for t in b["t"] if t in live})
        groups.append((th, None, allm, min(b["seit"] for b in subs.values())))
        for sub, b in subs.items():
            groups.append((th, sub, [t for t in b["t"] if t in live], b["seit"]))

    out = []
    for th, sub, mem, seit in groups:
        if len(mem) < 3:
            out.append(dict(theme=th, sub=sub, n=len(mem), zuwenig=True, members=[{"s": s} for s in mem]))
            continue
        hist = [dict(d=dates[i], **agg(mem, i)) for i in idx]
        now = hist[-1]
        mrows = [dict(s=s, name=names.get(s, ""), px=round(liq(s)[0], 2), dv=round(liq(s)[1], 1), handel=HANDEL[s],
                      **{k: (None if v is None else round(v, 2)) if k in "wmq" else v
                         for k, v in mstat(s, last).items()}) for s in mem]
        hmem = [s for s in mem if HANDEL[s]]
        now_h = dict(n=len(hmem), **{k: v for k, v in agg(hmem, last).items() if k in ("w", "m", "q")}) if hmem else dict(n=0)
        # Spekulation traegt den Korb: Gesamt-Median liegt >= 15 pp ueber dem Median der handelbaren Titel
        spek = bool(hmem) and (now["m"] or 0) > 0 and (now["m"] or 0) - (now_h.get("m") or 0) >= 15
        mrows.sort(key=lambda r: -(r["m"] if r["m"] is not None else -999))
        daily = [med(((T[s]["c"][i] / T[s]["c"][i - 1] - 1) * 100) if T[s]["c"][i] and T[s]["c"][i - 1] else None
                     for s in mem) for i in range(N - 60, N)]
        out.append(dict(theme=th, sub=sub, n=len(mem), seit=seit, now=now, hist=hist, weeks=weeks_at(mem, last),
                        traeger=dict(s=mrows[0]["s"], gap=round((mrows[0]["m"] or 0) - (now["m"] or 0), 2)),
                        members=mrows, handel=now_h, spekulativ=spek, _mem=mem, _daily=daily))

    # Theme-Ebene: Deepvue-ETF des Themes (Sub-Eintrag "Theme/Sub" vor Theme-Eintrag)
    def lesart(sm, em):
        if sm is None or em is None:
            return None
        if sm > 0 >= em:
            return "Sub läuft vor dem Theme"
        if sm > 0 and em > 0:                    # beide vor dem QQQ: der Abstand entscheidet (±10 pp)
            return "Sub führt im Theme" if sm - em >= 10 else "Sub hinter dem Theme" if sm - em <= -10 else "Sub mit dem Theme"
        if em > 0 >= sm:
            return "Sub hinkt dem Theme"
        return "beide schwach"
    for g in out:
        if g.get("zuwenig"):
            continue
        key = f"{g['theme']}/{g['sub']}" if g["sub"] and f"{g['theme']}/{g['sub']}" in etf_map else g["theme"]
        e = etf_map.get(key)
        if not e:
            continue
        if e not in T:
            errors.append(f"{e}: Theme-ETF nicht ladbar")
            continue
        ev = {k: (None if v is None else round(v, 2)) for k, v in (("w", rel(e, last, 5)), ("m", rel(e, last, 21)), ("q", rel(e, last, 63)))}
        ewk = sum(1 for k in (0, 5, 10, 15) if (rel(e, last - k, 5) or 0) > 0)
        g["etf"] = dict(s=e, deepvue=DEEPVUE_ETF.get(e), verifiziert=e in DEEPVUE_ETF, eigen=key != g["theme"],
                        weeks=ewk, **ev)
        g["vs_etf"] = {k: (None if g["now"][k] is None or ev[k] is None else round(g["now"][k] - ev[k], 2)) for k in "wmq"}
        g["lesart"] = lesart(g["now"]["m"], ev["m"])

    # News-Vorlauf
    for g in out:
        if g.get("zuwenig") or g["sub"] not in newsmap:
            continue
        g["news"] = []
        for n in newsmap[g["sub"]]:
            pre = max((i for i, d in enumerate(dates) if d < n["d"]), default=None)
            if pre is None:
                continue
            a_ = agg(g["_mem"], pre)
            seit_n = med(((T[s]["c"][last] / T[s]["c"][pre] - 1) * 100) - (qc[last] / qc[pre] - 1) * 100 for s in g["_mem"])
            g["news"].append(dict(n, vor=dates[pre], w_vor=a_["w"], m_vor=a_["m"], danach=seit_n))

    subs_ok = [g for g in out if g["sub"] and not g.get("zuwenig")]
    for g in subs_ok:
        g["faktor"] = sorted(h["sub"] for h in subs_ok if h is not g and (corr(g["_daily"], h["_daily"]) or 0) >= CORR_MIN)

    # ── Signale (nur beim Ueberschreiten) ──
    sig_new = []
    R = rules
    for g in subs_ok:
        mem, now, prev = g["_mem"], g["now"], agg(g["_mem"], last - 1)
        b5 = agg(mem, last - 5)["b50"]
        wk_prev = weeks_at(mem, last - 1)
        cand = []
        if (now["w"] or -1e9) >= R["sprung_1w"] > (prev["w"] or -1e9):
            cand.append(("sprung", f"1W rel. QQQ springt auf {now['w']:+.1f} pp (Schwelle {R['sprung_1w']})"))
        if g["weeks"] >= R["wochen_min"] > wk_prev:
            cand.append(("persistenz", f"{g['weeks']} von 4 Wochen vor dem QQQ (vorher {wk_prev})"))
        if (now["b50"] or 0) >= R["breite_hoch"] and b5 is not None and b5 < R["breite_tief"]:
            cand.append(("breite", f"Anteil über 50 SMA {b5} % → {now['b50']} % in 5 Tagen"))
        if R.get("kippt") and wk_prev >= R["wochen_min"] and (now["m"] or 0) < 0 <= (prev["m"] or 0):
            cand.append(("kippt", f"1M rel. QQQ fällt unter 0 ({now['m']:+.1f} pp) nach {wk_prev}/4 Wochen Führung"))
        for rule, text in cand:
            sig_new.append(dict(id=f"{stand}_{slug(g['sub'])}_{rule}", d=stand, theme=g["theme"], sub=g["sub"], rule=rule,
                                text=text, members=mem, rueckschau=stand < g["seit"],
                                handelbar=[s for s in mem if HANDEL[s]], nur_beobachten=sum(HANDEL[s] for s in mem) < 2, werte=dict(w=now["w"], m=now["m"], q=now["q"], b50=now["b50"],
                                                                     weeks=g["weeks"]), forward={}))
        g["signale"] = [s["rule"] for s in sig_new if s["sub"] == g["sub"]]

    # ── Rueckblick offener Signale: Korb-Median rel. QQQ ab Signal-Close ──
    sig_upd = []
    for s in open_signals:
        if s["d"] not in dates:
            continue
        i0, fw = dates.index(s["d"]), dict(s.get("forward") or {})
        mem = [m for m in s.get("members", []) if m in T]
        changed = False
        for n in (5, 10, 20):
            if str(n) not in fw and i0 + n <= last and mem:
                fw[str(n)] = med(rel(m, i0 + n, n) for m in mem)
                changed = True
        if changed:
            sig_upd.append(dict(id=s["id"], forward=fw))

    # ── Schlagzeilen: Koerbe mit neuem Signal + Top 5 nach 1W ──
    head_for = {s["sub"] for s in sig_new} | {g["sub"] for g in sorted(subs_ok, key=lambda g: -(g["now"]["w"] or -1e9))[:5]}
    hg = [g for g in subs_ok if g["sub"] in head_for]
    syms = sorted({s for g in hg for s in g["_mem"]})
    with ThreadPoolExecutor(8) as ex:
        nres = {r[0]: r[1] for r in ex.map(lambda s: _safe(news, s), syms) if not isinstance(r, str)}
    cutoff = datetime.now(timezone.utc).timestamp() - 14 * 86400
    for g in hg:
        seen = {}
        for s in g["_mem"]:
            for n in nres.get(s, []):
                if n.get("providerPublishTime", 0) < cutoff:
                    continue
                k = n.get("uuid") or n.get("title")
                e = seen.setdefault(k, dict(t=n.get("title", ""), pub=n.get("publisher", ""), url=n.get("link", ""),
                                            d=datetime.fromtimestamp(n["providerPublishTime"], timezone.utc).astimezone(ET).strftime("%Y-%m-%d"),
                                            ts=n["providerPublishTime"], tickers=set()))
                e["tickers"].add(s)
                e["tickers"] |= set(n.get("relatedTickers") or []) & set(g["_mem"])
        items = sorted(seen.values(), key=lambda e: (-len(e["tickers"]), -e["ts"]))[:8]
        g["headlines"] = [dict(t=e["t"], pub=e["pub"], url=e["url"], d=e["d"], tickers=sorted(e["tickers"]),
                               gemeinsam=len(e["tickers"]) >= 2) for e in items]
    for s in sig_new:
        g = next(x for x in subs_ok if x["sub"] == s["sub"])
        s["headlines"] = [h for h in g.get("headlines", []) if h["gemeinsam"]][:5]

    # Referenz für den Korb-Vorschlag (classify.py): Korb-Tagesrenditen der letzten 60 Bars, QQQ,
    # Branchen der Mitglieder. Nur lokal (themes/classify_ref.json), nicht im Payload.
    try:
        import os
        ind = load_industries(sorted({t for th in themes.values() for b in th.values() for t in b["t"]}))
        qd = [((qc[i] / qc[i - 1] - 1) * 100) for i in range(N - 60, N)]
        ref = dict(stand=stand, dates=dates[N - 60:N], qqq=qd,
                   baskets=[dict(theme=g["theme"], sub=g["sub"], n=g["n"], daily=g["_daily"]) for g in subs_ok],
                   members={f"{th}/{sub}": [[t, ind.get(t)] for t in b["t"]] for th, subs in themes.items() for sub, b in subs.items()})
        rp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "classify_ref.json")
        json.dump(ref, open(rp + ".tmp", "w"), ensure_ascii=False)
        os.replace(rp + ".tmp", rp)
    except Exception as e:
        errors.append(f"Vorschlags-Referenz: {e}")

    for g in out:
        g.pop("_daily", None)
        g.pop("_mem", None)

    payload = dict(stand=stand, erzeugt=datetime.now().strftime("%Y-%m-%d %H:%M"), dates=[dates[i] for i in idx],
                   groups=out, etf_map=etf_map, excluded=excluded, errors=errors, naeherung=NAEHERUNG, n_tickers=len(live), rules=rules,
                   signals_new=sig_new, signals_update=sig_upd)
    json.dump(payload, open(out_json, "w"), ensure_ascii=False)
    _print(payload)


def f(v):
    return "—" if v is None else f"{v:+.2f}".replace(".", ",").replace("-", "−")


def _print(p):
    rows = sorted([g for g in p["groups"] if g["sub"] and not g.get("zuwenig")], key=lambda g: -(g["now"]["m"] or -999))
    print(f"Stand Close {p['stand']} · {p['n_tickers']} Titel · Top 5 nach 1M:")
    for g in rows[:5]:
        print(f"  {g['sub']}: 1W {f(g['now']['w'])} · 1M {f(g['now']['m'])} · {g['weeks']}/4 Wochen · handelbar {g['handel']['n']}/{g['n']}"
              + (f" (1M {f(g['handel'].get('m'))})" if g['handel']['n'] else "") + (" · Spekulation trägt" if g['spekulativ'] else "")
              + (f" · {g['etf']['s']} 1M {f(g['etf']['m'])} → {g['lesart']}" if g.get("etf") else ""))
    for s in p["signals_new"]:
        print(f"SIGNAL {s['sub']} [{s['rule']}] {s['text']}" + (" · nur beobachten" if s["nur_beobachten"] else ""))
    if p["signals_update"]:
        print(f"Rückblick aktualisiert: {len(p['signals_update'])} Signale")
    if p["excluded"]:
        print("Ausgeschlossen: " + " · ".join(f"{k} ({v})" for k, v in sorted(p["excluded"].items())))
    if p["naeherung"]:
        print("Close aus Stundenkerzen: " + " · ".join(p["naeherung"]))
    if p["errors"]:
        print("Ladefehler: " + " · ".join(p["errors"]))


if __name__ == "__main__":
    main()
