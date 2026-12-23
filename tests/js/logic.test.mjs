// Test della logica pura della GUI (nessun DOM): `node --test tests/js`
import test from "node:test";
import assert from "node:assert/strict";

import {
  OUT_KINDS,
  actionSummary,
  fmt,
  formatQuality,
  modelOptionLabel,
  notesToText,
  outText,
  outTime,
  overlapLabel,
  parseNotes,
  setPath,
  textToNotes,
} from "../../app/static/logic.js";

test("fmt gestisce null e arrotonda", () => {
  assert.equal(fmt(null), "—");
  assert.equal(fmt(undefined), "—");
  assert.equal(fmt(1.234), "1.23");
  assert.equal(fmt(5), "5.00");
});

test("formatQuality elenca solo i campi presenti", () => {
  assert.equal(formatQuality(null), "");
  assert.equal(
    formatQuality({ avg_logprob: -0.31, rms: 0.06, no_speech_prob: null }),
    "lp -0.31 · rms 0.06",
  );
});

test("setPath crea i livelli intermedi", () => {
  const obj = {};
  setPath(obj, "osc.port", 9000);
  assert.deepEqual(obj, { osc: { port: 9000 } });
  setPath(obj, "osc.port", 9001);
  assert.deepEqual(obj, { osc: { port: 9001 } });
});

test("outTime formatta ore:minuti:secondi.millisecondi", () => {
  const d = new Date(2024, 0, 1, 13, 5, 9, 42);
  assert.equal(outTime(d.getTime() / 1000), "13:05:09.042");
});

test("outText copre tutti i tipi del nastro", () => {
  assert.equal(
    outText({ kind: "osc", host: "127.0.0.1", port: 9000, address: "/voce/x", value: 0.5 }),
    "127.0.0.1:9000 /voce/x 0.500",
  );
  assert.equal(
    outText({ kind: "cc", channel: 3, cc: 20, value: 127 }),
    "canale 3 · CC 20 = 127",
  );
  assert.equal(
    outText({ kind: "on", channel: 2, note: 60, velocity: 100 }),
    "canale 2 · nota 60 on · v100",
  );
  assert.equal(outText({ kind: "off", channel: 2, note: 60 }), "canale 2 · nota 60 off");
  assert.equal(outText({ kind: "error", channel: "OSC", text: "boom" }), "OSC: boom");
  assert.equal(outText({ kind: "gap", text: "3 messaggi" }), "3 messaggi");
  assert.equal(OUT_KINDS.gap, "…");
});

test("notesToText e textToNotes sono speculari sui valori validi", () => {
  assert.equal(notesToText([48, 54, 55, 61]), "48 54 55 61");
  assert.equal(notesToText(null), "");
  assert.deepEqual(textToNotes("48, 54 55 61"), [48, 54, 55, 61]);
  // fuori range scartate, massimo 8
  assert.deepEqual(textToNotes("200 999 60 61 62 63 64 65 66 67 68"), [60, 61, 62, 63, 64, 65, 66, 67]);
  assert.deepEqual(textToNotes(""), []);
});

test("parseNotes toglie i doppioni e tiene il range", () => {
  assert.deepEqual(parseNotes("60 60 64 64 127 128"), [60, 64, 127]);
});

test("actionSummary distingue note e control change", () => {
  assert.equal(actionSummary(null), "—");
  assert.equal(
    actionSummary({ kind: "notes", notes: [60, 64], channel: 3 }),
    "60 64 · ch3",
  );
  assert.equal(actionSummary({ kind: "notes", notes: [], channel: 3 }), "nessuna nota · ch3");
  assert.equal(
    actionSummary({ kind: "cc", cc: 20, value: 127, channel: 1 }),
    "CC 20 = 127 · ch1",
  );
});

test("overlapLabel traduce le modalità con fallback", () => {
  assert.equal(overlapLabel("replace"), "sostituisci");
  assert.equal(overlapLabel("add"), "aggiungi");
  assert.equal(overlapLabel("latch"), "latch");
  assert.equal(overlapLabel("boh"), "sostituisci");
  assert.equal(overlapLabel(undefined), "sostituisci");
});

test("modelOptionLabel dice a bordo o da scaricare", () => {
  assert.equal(modelOptionLabel({ id: "tiny", bundled: true, bytes: 75_000_000 }), "tiny · a bordo · 75 MB");
  assert.equal(modelOptionLabel({ id: "tiny", bundled: true, bytes: null }), "tiny · a bordo");
  assert.equal(modelOptionLabel({ id: "medium", bundled: false }), "medium · da scaricare");
});
