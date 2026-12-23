// Funzioni pure della GUI: nessun accesso al DOM, si possono testare con Node
// (`node --test tests/js`). app.js importa da qui costanti e formattazione.

export const HUES = {
  gioia: 44,
  tristezza: 212,
  rabbia: 356,
  paura: 276,
  fiducia: 146,
  disgusto: 86,
  sorpresa: 190,
  attese: 320,
};

export const LABELS = {
  gioia: "gioia",
  tristezza: "tristezza",
  rabbia: "rabbia",
  paura: "paura",
  fiducia: "fiducia",
  disgusto: "disgusto",
  sorpresa: "sorpresa",
  attese: "attesa",
};

export const OUT_KINDS = {
  osc: "OSC",
  cc: "CC",
  on: "NOTE",
  off: "OFF",
  error: "ERR",
  gap: "…",
};

export const fmt = (v, d = 2) =>
  v === null || v === undefined ? "—" : Number(v).toFixed(d);

export function formatQuality(q) {
  if (!q) return "";
  const bits = [];
  if (q.avg_logprob !== null && q.avg_logprob !== undefined) bits.push(`lp ${q.avg_logprob}`);
  if (q.no_speech_prob !== null && q.no_speech_prob !== undefined)
    bits.push(`p_ns ${q.no_speech_prob}`);
  if (q.compression_ratio !== null && q.compression_ratio !== undefined)
    bits.push(`cr ${q.compression_ratio}`);
  if (q.unknown_ratio !== null && q.unknown_ratio !== undefined) bits.push(`voc ${q.unknown_ratio}`);
  if (q.rms !== null && q.rms !== undefined) bits.push(`rms ${q.rms}`);
  return bits.join(" · ");
}

export function setPath(obj, path, value) {
  const keys = path.split(".");
  const last = keys.pop();
  let node = obj;
  for (const k of keys) {
    if (node[k] === undefined || node[k] === null) node[k] = {};
    node = node[k];
  }
  node[last] = value;
}

// ------------------------------------------------------------------ nastro
export function outTime(t) {
  const d = new Date(Number(t) * 1000);
  const p = (n, w = 2) => String(n).padStart(w, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}.${p(d.getMilliseconds(), 3)}`;
}

export function outText(e) {
  switch (e.kind) {
    case "osc":
      return `${e.host}:${e.port} ${e.address} ${Number(e.value).toFixed(3)}`;
    case "cc":
      return `canale ${e.channel} · CC ${e.cc} = ${e.value}`;
    case "on":
      return `canale ${e.channel} · nota ${e.note} on · v${e.velocity}`;
    case "off":
      return `canale ${e.channel} · nota ${e.note} off`;
    default:
      return `${e.channel ? `${e.channel}: ` : ""}${e.text || ""}`;
  }
}

// ------------------------------------------------------------------ regole
export function notesToText(notes) {
  return (notes || []).join(" ");
}

export function textToNotes(text) {
  return (text.match(/\d+/g) || [])
    .map((n) => Number(n))
    .filter((n) => n >= 0 && n <= 127)
    .slice(0, 8);
}

// come lo vuole il server per l'accordo: numeri validi, senza doppioni, max 8
export function parseNotes(text) {
  return [...new Set(textToNotes(text))].slice(0, 8);
}

export function actionSummary(action) {
  if (!action) return "—";
  if (action.kind === "cc") return `CC ${action.cc} = ${action.value} · ch${action.channel}`;
  const notes = (action.notes || []).join(" ");
  return `${notes || "nessuna nota"} · ch${action.channel}`;
}

export function overlapLabel(mode) {
  return { replace: "sostituisci", add: "aggiungi", latch: "latch" }[mode] || "sostituisci";
}

export function modelOptionLabel(item) {
  if (!item.bundled) return `${item.id} · da scaricare`;
  const size = item.bytes ? ` · ${Math.round(item.bytes / 1e6)} MB` : "";
  return `${item.id} · a bordo${size}`;
}
