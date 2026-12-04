// Laedt das Ergebnis von basket_calc.py nach Firestore:
//   users/{UID}/themes/latest        ← das, was der Reiter "Themes" zeigt
//   users/{UID}/themes/{Stand-Datum} ← Archiv, ein Dokument pro Close
// Aufruf: node upload.js DATEI.json   (firebase-admin kommt aus /Dev/Trading/node_modules)
const fs = require('fs');
const path = require('path');
const admin = require('firebase-admin');
const serviceAccount = require(path.join(__dirname, '..', '..', 'trading-tool-181ce-firebase-adminsdk-fbsvc-e37af9bb04.json'));

admin.initializeApp({ credential: admin.credential.cert(serviceAccount) });
const db = admin.firestore();
const UID = 'OPfY8xdywLTU9wqWFwmtLRl7YFr2';

async function main() {
  const file = process.argv[2];
  if (!file) throw new Error('Pfad zur JSON-Datei fehlt');
  const payload = JSON.parse(fs.readFileSync(file, 'utf8'));
  const size = Buffer.byteLength(JSON.stringify(payload));
  if (size > 900_000) throw new Error(`Payload ${size} Bytes — Firestore-Grenze 1 MiB`);
  const doc = { ...payload, updated_at: admin.firestore.FieldValue.serverTimestamp() };
  await db.doc(`users/${UID}/themes/latest`).set(doc);
  await db.doc(`users/${UID}/themes/${payload.stand}`).set(doc);
  console.log(`Firestore: themes/latest + themes/${payload.stand} (${(size / 1024).toFixed(0)} KB)`);
}

main().then(() => process.exit(0)).catch(e => { console.error(e.message); process.exit(1); });
