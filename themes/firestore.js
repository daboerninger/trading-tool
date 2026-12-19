// Firestore-Anbindung fuer den Reiter Themes (firebase-admin aus /Dev/Trading/node_modules).
//
//   node firestore.js seed [--force]     baskets.json + news.json + Standard-Regeln → settings/themes_config, settings/themes_news
//   node firestore.js export OUT.json    Konfiguration + offene Signale + letzter Stand → OUT.json (fuer basket_calc.py)
//   node firestore.js upload RES.json    Ergebnis → themes/latest, themes/{Stand}, theme_signals/*, themes/status
//   node firestore.js status ok|skip|error "Text"
//   node firestore.js watch              lauscht auf themes/request und startet run.sh --force (LaunchAgent, Knopf im Tool)
//
// Firestore (unter users/{UID}/):
//   settings/themes_config  { themes: {Theme: {Sub: {seit, t:[…]}}}, rules: {…} }   ← im Tool pflegbar
//   settings/themes_news    { items: {Sub: [{d, t, src, status}]} }                  ← im Tool pflegbar
//   themes/latest · themes/{YYYY-MM-DD} · themes/status
//   themes/request          { state: pending|running|done|error, at, picked, finished, text }   ← Knopf „Jetzt rechnen“
//   themes/classify         { ticker, state: pending|running|done|error, at, result }          ← Knopf „Korb vorschlagen“
//   theme_signals/{id}      { d, theme, sub, rule, text, members, werte, forward: {5,10,20}, headlines }
const fs = require('fs');
const path = require('path');
const admin = require('firebase-admin');
const serviceAccount = require(path.join(__dirname, '..', '..', 'trading-tool-181ce-firebase-adminsdk-fbsvc-e37af9bb04.json'));

admin.initializeApp({ credential: admin.credential.cert(serviceAccount) });
const db = admin.firestore();
const UID = 'OPfY8xdywLTU9wqWFwmtLRl7YFr2';
const U = p => db.doc(`users/${UID}/${p}`);
const now = admin.firestore.FieldValue.serverTimestamp;

const DEFAULT_RULES = {
  sprung_1w: 20,      // Signal "Sprung": Median-1W rel. QQQ steigt über diese Schwelle (pp)
  wochen_min: 3,      // Signal "Persistenz": Wochen>QQQ erreicht neu diesen Wert (von 4)
  breite_hoch: 80,    // Signal "Breite": Anteil > 50 SMA steigt auf mindestens …
  breite_tief: 50,    // … nachdem er vor 5 Tagen unter diesem Wert lag
  kippt: true,        // Signal "Kippt": ein Korb mit Wochen>=wochen_min fällt mit 1M rel. unter 0
  handel_preis: 10,   // handelbar: Kurs über … $ (Daniels Watchlist-Kriterium)
  handel_dvol_mio: 50 // handelbar: Ø-Dollarvolumen 20 Tage über … Mio. $
};

// Theme-Ebene: Deepvue-Tracker-ETF je Theme, "Theme/Sub" überschreibt für einen Korb (nur verifizierte Tracker-ETFs)
const DEFAULT_ETF_MAP = {
  'Quantum': 'QTUM', 'Cybersecurity': 'HACK', 'Semiconductors': 'SMH', 'AI-Infrastruktur': 'AIQ', 'Software': 'IGV',
  'Space & Defense': 'ITA', 'Healthcare': 'VHT', 'Healthcare/Gen-Editierung': 'ARKG', 'Healthcare/Adipositas / GLP-1': 'IBB',
  'Robotik & Autonomie': 'BOTZ', 'Energie & Strom': 'XLU', 'Energie & Strom/Solar': 'TAN',
  'Fintech & Krypto/Bitcoin Miner': 'WGMI', 'Fintech & Krypto/Krypto-Aktien': 'IBIT', 'Rohstoffe': 'XLB',
};

async function seed(force) {
  const cfgRef = U('settings/themes_config'), newsRef = U('settings/themes_news');
  const [c, n] = await Promise.all([cfgRef.get(), newsRef.get()]);
  if (!c.exists || force) {
    const b = JSON.parse(fs.readFileSync(path.join(__dirname, 'baskets.json'), 'utf8'));
    await cfgRef.set({ themes: b.themes, rules: DEFAULT_RULES, etf_map: DEFAULT_ETF_MAP, meta: b._meta, updated_at: now() });
    console.log('themes_config angelegt');
  } else console.log('themes_config existiert — nicht überschrieben (--force zum Überschreiben)');
  if (!n.exists || force) {
    const raw = JSON.parse(fs.readFileSync(path.join(__dirname, 'news.json'), 'utf8'));
    const items = {};
    for (const [k, v] of Object.entries(raw)) if (!k.startsWith('_')) items[k] = v.map(x => ({ ...x, status: 'bestaetigt' }));
    await newsRef.set({ items, updated_at: now() });
    console.log('themes_news angelegt');
  } else console.log('themes_news existiert — nicht überschrieben');
}

async function exportCfg(out) {
  const [c, n, latest, sig] = await Promise.all([
    U('settings/themes_config').get(), U('settings/themes_news').get(), U('themes/latest').get(),
    db.collection(`users/${UID}/theme_signals`).get(),
  ]);
  if (!c.exists) throw new Error('settings/themes_config fehlt — zuerst: node firestore.js seed');
  const cfg = c.data();
  if (!cfg.etf_map) {                                               // einmalig nachtragen, danach im Tool pflegbar
    cfg.etf_map = DEFAULT_ETF_MAP;
    await U('settings/themes_config').set({ etf_map: DEFAULT_ETF_MAP }, { merge: true });
    console.log('etf_map angelegt');
  }
  const signals = sig.docs.map(d => ({ id: d.id, ...d.data() }))
    .filter(s => !(s.forward && s.forward['20'] != null))          // nur Signale, deren 20-Tage-Rückblick noch offen ist
    .map(({ updated_at, created_at, headlines, ...s }) => s);
  const payload = {
    themes: cfg.themes, rules: { ...DEFAULT_RULES, ...(cfg.rules || {}) }, etf_map: cfg.etf_map,
    news: n.exists ? (n.data().items || {}) : {},
    last_stand: latest.exists ? latest.data().stand : null,
    signals,
  };
  fs.writeFileSync(out, JSON.stringify(payload));
  // lokale Sicherung der im Tool gepflegten Konfiguration (Google-Drive-Sync des Ordners)
  fs.writeFileSync(path.join(__dirname, 'config_backup.json'), JSON.stringify({ themes: cfg.themes, rules: payload.rules, etf_map: cfg.etf_map, news: payload.news }, null, 1));
  const nSub = Object.values(cfg.themes).reduce((a, t) => a + Object.keys(t).length, 0);
  console.log(`Export: ${nSub} Körbe · ${signals.length} offene Signale · letzter Stand ${payload.last_stand}`);
}

async function upload(file) {
  const res = JSON.parse(fs.readFileSync(file, 'utf8'));
  const { signals_new = [], signals_update = [], ...payload } = res;
  const size = Buffer.byteLength(JSON.stringify(payload));
  if (size > 900_000) throw new Error(`Payload ${size} Bytes — Firestore-Grenze 1 MiB`);
  const doc = { ...payload, updated_at: now() };
  const batch = db.batch();
  batch.set(U('themes/latest'), doc);
  batch.set(U(`themes/${payload.stand}`), doc);
  // Ein Signal wird nur einmal angelegt: seine eingefrorenen Mitglieder überschreibt auch ein --force-Lauf nicht
  const exist = new Set((await db.collection(`users/${UID}/theme_signals`).get()).docs.map(d => d.id));
  const fresh = signals_new.filter(s => !exist.has(s.id));
  for (const s of fresh) batch.set(U(`theme_signals/${s.id}`), { ...s, created_at: now(), updated_at: now() });
  for (const s of signals_update) batch.set(U(`theme_signals/${s.id}`), { forward: s.forward, updated_at: now() }, { merge: true });
  batch.set(U('themes/status'), {
    ok: true, art: 'ok', stand: payload.stand, n_tickers: payload.n_tickers,
    errors: payload.errors || [], neue_signale: fresh.length, text: `Stand Close ${payload.stand}`, lauf: now(),
    gerechnet: now(),   // = latest.updated_at (selber Batch); daran erkennt ein offener Reiter neue Daten
  });
  await batch.commit();
  console.log(`Firestore: latest + ${payload.stand} (${(size / 1024).toFixed(0)} KB) · ${fresh.length} neue Signale (${signals_new.length - fresh.length} schon vorhanden) · ${signals_update.length} Rückblicke`);
}

async function status(art, text) {
  const ref = U('themes/status');
  const upd = { art, text: text || '', lauf: now() };
  if (art === 'error') upd.ok = false;
  await ref.set(upd, { merge: true });
  console.log(`Status: ${art} ${text || ''}`);
}

// Manueller Lauf aus dem Tool (5.12.2026): Das Tool schreibt themes/request {state:'pending'}.
// Dieser Prozess läuft dauerhaft (LaunchAgent local.tradingtool-themes-watch), hört per Snapshot-Listener
// zu (kein Polling) und startet run.sh --force. Fortschritt und Ergebnis gehen an dasselbe Dokument zurück.
function watch() {
  const { spawn } = require('child_process');
  const ref = U('themes/request');
  const ts = () => new Date().toLocaleString('sv-SE');          // Ortszeit wie run.log
  let busy = false;
  console.log(`${ts()} watch: lausche auf themes/request`);
  ref.onSnapshot(async snap => {
    const r = snap.exists ? snap.data() : null;
    if (!r || r.state !== 'pending' || busy) return;
    // Anfragen älter als 15 Minuten (Mac war aus) nicht nachholen — der Login-Lauf deckt das ab
    const at = r.at?.toDate ? r.at.toDate() : null;
    if (at && Date.now() - at > 15 * 60e3) { await ref.set({ state: 'error', text: 'Anfrage verfallen (Mac war nicht erreichbar)', finished: now() }, { merge: true }); return; }
    busy = true;
    await ref.set({ state: 'running', picked: now(), text: 'Rechnet …' }, { merge: true });
    console.log(`${ts()} watch: starte run.sh --force`);
    const out = fs.openSync(path.join(__dirname, 'run.log'), 'a');
    const p = spawn('/bin/zsh', [path.join(__dirname, 'run.sh'), '--force'], { cwd: __dirname, stdio: ['ignore', out, out] });
    p.on('close', async code => {
      fs.closeSync(out);
      const st = (await U('themes/status').get()).data() || {};
      const ok = code === 0;
      await ref.set({ state: ok ? 'done' : 'error', finished: now(), rc: code,
        text: ok ? (st.text || 'fertig') : (code === 4 ? 'Es läuft schon ein Lauf' : (st.text || `run.sh endete mit ${code}`)) }, { merge: true });
      console.log(`${ts()} watch: run.sh beendet (${code})`);
      busy = false;
    });
  }, err => { console.error(`${ts()} watch: Listener-Fehler ${err.message}`); process.exit(1); });   // LaunchAgent startet neu

  // Korb-Vorschlag (5.12.2026): python3 classify.py TICKER → Ergebnis-JSON zurück an themes/classify
  const cref = U('themes/classify');
  let cbusy = false;
  const handle = async r => {
    if (!r || r.state !== 'pending' || cbusy) return;
    const at = r.at?.toDate ? r.at.toDate() : null;
    if (at && Date.now() - at > 15 * 60e3) { await cref.set({ state: 'error', text: 'Anfrage verfallen' }, { merge: true }); return; }
    const t = String(r.ticker || '').toUpperCase();
    if (!/^[A-Z0-9.\-]{1,10}$/.test(t)) { await cref.set({ state: 'error', text: 'Ticker ungültig' }, { merge: true }); return; }
    cbusy = true;
    await cref.set({ state: 'running' }, { merge: true });
    console.log(`${ts()} watch: Korb-Vorschlag ${t}`);
    const p = spawn('python3', [path.join(__dirname, 'classify.py'), t], { cwd: __dirname });
    let out = '', err = '';
    p.stdout.on('data', d => out += d); p.stderr.on('data', d => err += d);
    const kill = setTimeout(() => p.kill(), 60e3);
    p.on('close', async code => {
      clearTimeout(kill);
      let res = null; try { res = JSON.parse(out); } catch (e) {}
      // Anfrage zwischendurch ersetzt (anderer Ticker)? Dann das alte Ergebnis verwerfen
      const cur = (await cref.get()).data() || {};
      if (cur.ticker === t && cur.state === 'running')
        await cref.set(res && !res.fehler ? { state: 'done', result: res, finished: now() }
          : { state: 'error', text: res?.fehler || `classify.py endete mit ${code}: ${err.slice(-200)}`, finished: now() }, { merge: true });
      console.log(`${ts()} watch: Korb-Vorschlag ${t} fertig (${code})`);
      cbusy = false;
      const again = (await cref.get()).data();          // währenddessen neue Anfrage? Dann gleich bearbeiten
      if (again?.state === 'pending') handle(again);
    });
  };
  cref.onSnapshot(snap => handle(snap.exists ? snap.data() : null), err => { console.error(`${ts()} watch: Listener-Fehler (classify) ${err.message}`); process.exit(1); });
}

const [cmd, a1, a2] = process.argv.slice(2);
if (cmd === 'watch') watch();
else {
  const run = { seed: () => seed(a1 === '--force'), export: () => exportCfg(a1), upload: () => upload(a1), status: () => status(a1, a2) }[cmd];
  if (!run) { console.error('Befehl: seed | export OUT | upload RES | status ok|skip|error TEXT | watch'); process.exit(2); }
  run().then(() => process.exit(0)).catch(e => { console.error(e.message); process.exit(1); });
}
