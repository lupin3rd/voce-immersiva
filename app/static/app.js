// GUI minimale: riceve eventi dal recognizer via WebSocket e disegna
// trascrizione + profilo lessicale di ogni parola. Nessuna dipendenza.

const HUES = {
  gioia: 44,
  tristezza: 212,
  rabbia: 356,
  paura: 276,
  fiducia: 146,
  disgusto: 86,
  sorpresa: 190,
  attese: 320,
};
const LABELS = {
  gioia: "gioia",
  tristezza: "tristezza",
  rabbia: "rabbia",
  paura: "paura",
  fiducia: "fiducia",
  disgusto: "disgusto",
  sorpresa: "sorpresa",
  attese: "attesa",
};

const $ = (id) => document.getElementById(id);
const el = {
  dot: $("stateDot"),
  state: $("stateLabel"),
  engine: $("engine"),
  history: $("history"),
  live: $("live"),
  transcript: $("transcript"),
  mPartial: $("mPartial"),
  mFinal: $("mFinal"),
  mRtf: $("mRtf"),
  mCount: $("mCount"),
  mRej: $("mRej"),
  spark: $("spark"),
  wText: $("wText"),
  wMeta: $("wMeta"),
  wEmotions: $("wEmotions"),
  wNorms: $("wNorms"),
  followTag: $("followTag"),
  sEmotion: $("sEmotion"),
  sGauges: $("sGauges"),
  sTiming: $("sTiming"),
  sReject: $("sReject"),
  sQuality: $("sQuality"),
  sCover: $("sCover"),
  routeOpen: $("routeOpen"),
  routeBadge: $("routeBadge"),
  routeDrawer: $("routeDrawer"),
  routeScrim: $("routeScrim"),
  routeClose: $("routeClose"),
  routeStatus: $("routeStatus"),
  routeFoot: $("routeFoot"),
  routeGroups: $("routeGroups"),
  oscHost: $("oscHost"),
  oscPort: $("oscPort"),
  midiPort: $("midiPort"),
  audioDevice: $("audioDevice"),
  audioStatus: $("audioStatus"),
  audioRefresh: $("audioRefresh"),
  levelFill: $("levelFill"),
  levelPeak: $("levelPeak"),
  levelDb: $("levelDb"),
  levelInfo: $("levelInfo"),
  trimSlider: $("trimSlider"),
  trimValue: $("trimValue"),
  sendPartials: $("sendPartials"),
  modelFinal: $("modelFinal"),
  modelRealtime: $("modelRealtime"),
  modelCustom: $("modelCustom"),
  modelCustomGo: $("modelCustomGo"),
  modelRefresh: $("modelRefresh"),
  modelStatus: $("modelStatus"),
  modelTag: $("modelTag"),
  notesOn: $("notesOn"),
  notesChannel: $("notesChannel"),
  notesVelocity: $("notesVelocity"),
  notesDuration: $("notesDuration"),
  notesInterval: $("notesInterval"),
  notesThreshold: $("notesThreshold"),
  notesVelocityMode: $("notesVelocityMode"),
  notesSource: $("notesSource"),
  notesRetrigger: $("notesRetrigger"),
  noteRows: $("noteRows"),
  notesStatus: $("notesStatus"),
  notesTag: $("notesTag"),
  notesOverlap: $("notesOverlap"),
  notesTranspose: $("notesTranspose"),
  notesStrum: $("notesStrum"),
  notesRelease: $("notesRelease"),
  notesBehavTag: $("notesBehavTag"),
  sceneSelect: $("sceneSelect"),
  sceneApply: $("sceneApply"),
  sceneSave: $("sceneSave"),
  sceneDelete: $("sceneDelete"),
  sceneActive: $("sceneActive"),
  outLog: $("outLog"),
  outStats: $("outStats"),
  outTag: $("outTag"),
  outPause: $("outPause"),
  outClear: $("outClear"),
  modeTag: $("modeTag"),
  modeHint: $("modeHint"),
  trigEnabled: $("trigEnabled"),
  triggerRows: $("triggerRows"),
  trigAdd: $("trigAdd"),
  trigDefaults: $("trigDefaults"),
  trigStatus: $("trigStatus"),
};
const modeButtons = Array.from(document.querySelectorAll(".mode-btn"));

const state = {
  follow: true,
  selected: null, // {word, key}
  currentKey: null,
  latencies: [],
  metrics: {},
  count: 0,
};

// ---------------------------------------------------------------- helpers
const fmt = (v, d = 2) => (v === null || v === undefined ? "—" : Number(v).toFixed(d));

function setVar(node, name, value) {
  node.style.setProperty(name, value);
}

function wordChip(word, index, key) {
  const span = document.createElement("span");
  span.className = "w";
  span.textContent = word.text;
  span.dataset.index = String(index);
  span.dataset.key = key;

  if (word.function) {
    span.classList.add("fn");
  } else if (word.known && word.emotion) {
    span.classList.add("known");
    // ItEM e' una similarita' coseno: sotto 0.30 e' rumore, non emozione.
    const salience = Math.min(1, Math.max(0, (word.emotion.score - 0.3) / 0.4));
    setVar(span, "--h", String(HUES[word.emotion.name] ?? 42));
    setVar(span, "--s", salience.toFixed(2));
    span.title = `${LABELS[word.emotion.name] ?? word.emotion.name} ${word.emotion.score} (distacco ${word.emotion.gap})`;
    if (salience < 0.02) span.classList.remove("known");
  } else {
    span.classList.add("unknown");
  }
  if (word.zipf !== null && word.zipf !== undefined && word.zipf < 3.6) {
    span.classList.add("rare");
  }
  if (state.selected && state.selected.key === key && state.selected.index === index) {
    span.classList.add("sel");
  }
  span.addEventListener("click", () => {
    state.selected = { word, index, key };
    state.follow = false;
    renderFollow();
    renderWord(word);
    document.querySelectorAll(".w.sel").forEach((n) => n.classList.remove("sel"));
    span.classList.add("sel");
  });
  return span;
}

function renderLine(container, words, key, cls) {
  container.replaceChildren();
  const p = document.createElement("p");
  p.className = cls;
  if (!words.length) {
    container.append(p);
    return;
  }
  words.forEach((w, i) => p.append(wordChip(w, i, key)));
  container.append(p);
}

// ------------------------------------------------------------- inspector
function renderFollow() {
  el.followTag.textContent = state.follow ? "segue l'ultima" : "bloccata";
  el.followTag.classList.toggle("off", !state.follow);
}

function renderWord(word) {
  if (!word) {
    el.wText.textContent = "—";
    el.wMeta.textContent = "";
    el.wEmotions.replaceChildren();
    el.wNorms.replaceChildren();
    return;
  }
  el.wText.textContent = word.text;
  const parts = [];
  if (word.lemma && word.lemma !== word.text.toLowerCase()) parts.push(word.lemma);
  if (word.pos) parts.push(word.pos);
  if (word.syllables) parts.push(`${word.syllables} sill.`);
  el.wMeta.textContent = parts.join(" · ");

  // barre delle 8 emozioni (ordinate per intensita')
  el.wEmotions.replaceChildren();
  const emotions = word.emotions || {};
  const entries = Object.entries(emotions).sort((a, b) => b[1] - a[1]);
  const maxScore = entries.length ? entries[0][1] : 1;
  for (const [name, score] of entries) {
    const row = document.createElement("div");
    row.className = "emo-row";
    setVar(row, "--h", String(HUES[name] ?? 42));

    const label = document.createElement("span");
    label.className = "emo-name";
    label.textContent = LABELS[name] ?? name;

    const bar = document.createElement("span");
    bar.className = "emo-bar";
    const fill = document.createElement("i");
    fill.style.width = `${Math.max(2, (score / maxScore) * 100)}%`;
    bar.append(fill);

    const val = document.createElement("span");
    val.className = "emo-val";
    val.textContent = score.toFixed(2);

    row.append(label, bar, val);
    el.wEmotions.append(row);
  }

  // norme psicologiche + fonologia
  el.wNorms.replaceChildren();
  const rows = [
    ["salienza", fmt(word.emotion?.score, 2)],
    ["distacco", fmt(word.emotion?.gap, 2)],
    ["valenza", fmt(word.valence, 1)],
    ["arousal", fmt(word.arousal, 1)],
    ["dominanza", fmt(word.dominance, 1)],
    ["concretezza", fmt(word.concreteness, 1)],
    ["immaginabilità", fmt(word.imageability, 1)],
    ["frequenza zipf", fmt(word.zipf, 2)],
    ["durezza", fmt(word.hardness, 2)],
    ["morbidezza", fmt(word.sonority, 2)],
    ["ritardo", word.t ? `${Math.round(word.t.delay_ms)} ms` : "—"],
    ["confidenza", word.t ? fmt(word.t.p, 2) : "—"],
  ];
  for (const [k, v] of rows) {
    const dt = document.createElement("dt");
    dt.textContent = k;
    const dd = document.createElement("dd");
    dd.textContent = v;
    if (v === "—") dd.classList.add("none");
    el.wNorms.append(dt, dd);
  }
}

function gauge(label, value, min, max) {
  const wrap = document.createElement("div");
  wrap.className = "gauge";
  const name = document.createElement("span");
  name.textContent = label;
  const track = document.createElement("div");
  track.className = "track";
  const fill = document.createElement("i");
  const ratio = value === null || value === undefined ? 0 : (value - min) / (max - min);
  fill.style.width = `${Math.min(100, Math.max(0, ratio * 100))}%`;
  track.append(fill);
  wrap.append(name, track);
  return wrap;
}

function formatQuality(q) {
  if (!q) return "";
  const bits = [];
  if (q.avg_logprob !== null && q.avg_logprob !== undefined) bits.push(`lp ${q.avg_logprob}`);
  if (q.no_speech_prob !== null && q.no_speech_prob !== undefined) bits.push(`p_ns ${q.no_speech_prob}`);
  if (q.compression_ratio !== null && q.compression_ratio !== undefined) bits.push(`cr ${q.compression_ratio}`);
  if (q.unknown_ratio !== null && q.unknown_ratio !== undefined) bits.push(`voc ${q.unknown_ratio}`);
  if (q.rms !== null && q.rms !== undefined) bits.push(`rms ${q.rms}`);
  return bits.join(" · ");
}

function renderTiming(words) {
  el.sTiming.replaceChildren();
  const timed = (words || []).filter((w) => w.t && typeof w.t.delay_ms === "number");
  if (!timed.length) return;

  const worst = Math.max(...timed.map((w) => w.t.delay_ms));
  const span = Math.max(3200, worst * 1.08);
  const pct = (ms) => `${Math.min(100, (ms / span) * 100)}%`;

  for (const ms of [1000, 2000, 3000]) {
    if (ms > span) continue;
    const rule = document.createElement("i");
    rule.className = "tm-rule" + (ms >= 3000 ? " bad" : "");
    rule.style.left = pct(ms);
    const label = document.createElement("span");
    label.className = "tm-label";
    label.style.left = pct(ms);
    label.textContent = `${ms / 1000}s`;
    el.sTiming.append(rule, label);
  }

  for (const w of timed) {
    const dot = document.createElement("i");
    dot.className = "tm-word";
    dot.style.left = pct(w.t.delay_ms);
    if (w.emotion) setVar(dot, "--h", String(HUES[w.emotion.name] ?? 42));
    else setVar(dot, "--h", "220");
    dot.title = `${w.text} · ${Math.round(w.t.delay_ms)} ms`;
    el.sTiming.append(dot);
  }

  const cap = document.createElement("span");
  cap.className = "tm-label";
  cap.style.left = "0";
  cap.style.top = "-16px";
  cap.style.bottom = "auto";
  cap.style.transform = "none";
  cap.style.color = "var(--ink-dim)";
  cap.textContent = `peggiore ${(worst / 1000).toFixed(1)}s`;
  el.sTiming.append(cap);
}

function renderAggregate(agg) {
  if (!agg) return;
  el.sEmotion.replaceChildren();
  const em = agg.emotion;
  if (em) {
    const sw = document.createElement("span");
    sw.className = "swatch";
    setVar(sw, "--h", String(HUES[em.name] ?? 42));
    const txt = document.createElement("span");
    txt.textContent = `${LABELS[em.name] ?? em.name} · ${em.score.toFixed(2)}`;
    el.sEmotion.append(sw, txt);
  } else {
    el.sEmotion.textContent = "nessun dato emotivo";
  }
  el.sGauges.replaceChildren(
    gauge("valenza", agg.valence, 0, 9),
    gauge("arousal", agg.arousal, 0, 9),
    gauge("concretezza", agg.concreteness, 1, 9),
  );
  const content = agg.content ?? agg.words ?? 0;
  el.sCover.textContent = `parole note ${agg.known ?? 0}/${content}`;
}

// ---------------------------------------------------------------- metrics
function renderMetrics(m) {
  if (!m || !Object.keys(m).length) return;
  state.metrics = m;
  if (m.partial_ms !== null && m.partial_ms !== undefined) {
    el.mPartial.textContent = `${Math.round(m.partial_ms)} ms`;
  } else {
    el.mPartial.textContent = "—";
  }
  el.mFinal.textContent = m.final_ms_avg ? `${Math.round(m.final_ms_avg)} ms` : "—";
  el.mRtf.textContent = m.rtf_avg ? m.rtf_avg.toFixed(2) : "—";
  if (m.utterances !== undefined) {
    state.count = m.utterances;
    el.mCount.textContent = String(m.utterances);
  }
  if (m.rejected !== undefined) el.mRej.textContent = String(m.rejected);
}

function pushLatency(ms) {
  if (typeof ms !== "number") return;
  state.latencies.push(ms);
  if (state.latencies.length > 20) state.latencies.shift();
  drawSpark();
}

function drawSpark() {
  const canvas = el.spark;
  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  const values = state.latencies;
  if (!values.length) return;
  const max = Math.max(...values, 400);
  const bw = Math.max(2, w / values.length - 1.5);
  values.forEach((v, i) => {
    const bh = Math.max(1.5, (v / max) * (h - 2));
    ctx.fillStyle = v > 1200 ? "#e0645c" : v > 700 ? "#e5b567" : "#7fd1a0";
    ctx.globalAlpha = 0.35 + (i / values.length) * 0.65;
    ctx.fillRect(i * (bw + 1.5), h - bh, bw, bh);
  });
  ctx.globalAlpha = 1;
}

function setState(name) {
  const labels = {
    starting: "avvio",
    loading: "carico modelli…",
    listening: "in ascolto",
    recording: "parla",
    transcribing: "trascrivo",
    error: "errore",
    offline: "connessione persa",
  };
  el.dot.dataset.state = name;
  el.state.textContent = labels[name] ?? name;
}

// ------------------------------------------------------------------- flow
// I parziali arrivano 5-20 volte al secondo: si disegna al massimo una volta
// per frame (requestAnimationFrame), sempre con l'ultimo arrivato.
let partialQueued = null;
let partialRaf = 0;

function onPartial(event) {
  partialQueued = event;
  if (partialRaf) return;
  partialRaf = requestAnimationFrame(() => {
    partialRaf = 0;
    const pending = partialQueued;
    partialQueued = null;
    if (pending) renderPartial(pending);
  });
}

function renderPartial(event) {
  state.currentKey = `p${event.seq}`;
  renderLine(el.live, event.words || [], state.currentKey, "line");
  renderAggregate(event.aggregate);
  renderMetrics(event.metrics);
  routeValues(event.signals);

  const words = event.words || [];
  const know = words.filter((w) => w.known);
  if (state.follow && know.length) {
    const last = know[know.length - 1];
    state.selected = { word: last, index: words.indexOf(last), key: state.currentKey };
    renderWord(last);
  } else if (state.follow) {
    renderWord(null);
  }
  scrollEnd();
}

function onFinal(event) {
  // un parziale in coda non deve ridisegnare il rigo live dopo che il finale
  // l'ha appena svuotato
  if (partialRaf) {
    cancelAnimationFrame(partialRaf);
    partialRaf = 0;
    partialQueued = null;
  }
  const words = event.words || [];
  if (words.length) {
    const key = `f${event.seq}`;
    const box = document.createElement("div");
    renderLine(box, words, key, "line hist");
    el.history.append(box.firstChild);
    while (el.history.children.length > 10) el.history.firstChild.remove();
  }

  // la frase e' passata in cronologia: il rigo live si svuota comunque
  el.live.replaceChildren();

  renderAggregate(event.aggregate);
  renderTiming(words);
  el.sQuality.textContent = formatQuality(event.quality);
  renderMetrics(event.metrics);
  routeValues(event.signals);
  pushLatency(event.final_ms);

  if (state.follow && words.length) {
    const know = words.filter((w) => w.known && w.emotion);
    if (know.length) renderWord(know[know.length - 1]);
  }
  scrollEnd();
}

function onRejected(msg) {
  renderMetrics(msg.metrics);
  routeValues(msg.signals);
  const q = msg.metric || {};
  el.sQuality.textContent = formatQuality(q);
  const bits = [];
  if (q.no_speech_prob !== null && q.no_speech_prob !== undefined) bits.push(`p_ns ${q.no_speech_prob}`);
  if (q.avg_logprob !== null && q.avg_logprob !== undefined) bits.push(`lp ${q.avg_logprob}`);
  if (q.rms !== null && q.rms !== undefined) bits.push(`rms ${q.rms}`);
  if (q.unknown_ratio !== null && q.unknown_ratio !== undefined) bits.push(`voc ${q.unknown_ratio}`);

  const why = document.createElement("span");
  why.className = "why";
  why.textContent = `scarto · ${msg.reason}${bits.length ? ` (${bits.join(" · ")})` : ""}`;

  const what = document.createElement("span");
  what.className = "what";
  what.textContent = msg.text ? `«${msg.text}»` : "";

  el.sReject.replaceChildren(why, what);
  el.sReject.classList.add("on");
}

function onConfig(cfg) {
  if (!cfg || !cfg.model) return;
  el.engine.textContent = `${cfg.model} / ${cfg.realtime_model} · ${cfg.device} · ${cfg.language}`;
  if (route.loaded) renderModelSelects(cfg);
  else if (el.modelTag) el.modelTag.textContent = cfg.model;
}

function onHello(msg) {
  if (msg.output_mode) route.outputMode = msg.output_mode;
  renderMode();
  onConfig(msg.config || {});
  (msg.history || []).forEach((ev) => onFinal(ev));
  if (msg.last_reject) onRejected(msg.last_reject);
  // riconnessione: il server puo' essere ripartito con un'altra configurazione
  if (route.open) {
    loadRouting();
    loadAudio();
    loadModel();
    loadTriggers();
  }
}

function scrollEnd() {
  requestAnimationFrame(() => {
    el.transcript.scrollTop = el.transcript.scrollHeight;
  });
}

// ---------------------------------------------------------------- socket
let socket = null;
let retry = 0;

function connect() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  socket = new WebSocket(`${proto}://${location.host}/ws`);

  socket.onopen = () => {
    retry = 0;
  };
  socket.onmessage = (raw) => {
    let msg;
    try {
      msg = JSON.parse(raw.data);
    } catch {
      return;
    }
    switch (msg.type) {
      case "hello":
        onHello(msg);
        break;
      case "config":
        onConfig(msg.config || {});
        break;
      case "chord":
        onChord(msg);
        break;
      case "trigger":
        onTrigger(msg);
        break;
      case "mode":
        route.outputMode = msg.mode;
        renderMode();
        break;
      case "scenes":
        onScenesEvent(msg);
        break;
      case "state":
        setState(msg.state);
        break;
      case "partial":
        onPartial(msg);
        break;
      case "final":
        onFinal(msg);
        break;
      case "rejected":
        onRejected(msg);
        break;
      case "reset":
        el.history.replaceChildren();
        el.live.replaceChildren();
        state.latencies = [];
        drawSpark();
        break;
      case "warning":
        if (el.audioStatus) el.audioStatus.textContent = `⚠ ${msg.message}`;
        if (el.modelStatus && /modello/i.test(msg.message || "")) {
          el.modelStatus.textContent = `⚠ ${msg.message}`;
        }
        break;
      case "error":
        setState("error");
        console.error(msg.message);
        break;
      default:
        break;
    }
  };
  socket.onclose = () => {
    setState("offline");
    retry = Math.min(retry + 1, 6);
    setTimeout(connect, 400 * 2 ** (retry - 1));
  };
  socket.onerror = () => socket.close();
}

// -------------------------------------------------------------- instradamento
// Ogni valore prodotto e' una riga con due interruttori (OSC, MIDI). Il server
// manda i valori gia' calcolati in `event.signals`, cosi' qui non si duplica
// nessuna formula: si mostra e si scrive solo la configurazione.
const route = {
  open: false,
  loaded: false,
  signals: [],
  bindings: {},
  globals: { osc: { host: "127.0.0.1", port: 9000 }, midi: { port: "" }, send_partials: true },
  notes: null,
  scenes: {},
  activeScene: null,
  lastNote: null,
  models: [],
  backends: null,
  values: {},
  rows: new Map(),
  timer: null,
  // modalità e regole parola → evento
  outputMode: "analisi",
  triggers: { enabled: true, rules: [] },
  lastTrigger: null,
};

// nastro dell'uscita: la GUI chiede solo i messaggi nuovi (`since = seq`) e li
// accoda in cima. Il nastro resta anche a drawer chiuso, cosi' riaprendo si
// vedono le ultime cose uscite invece di un pannello vuoto.
const outbound = {
  seq: 0,
  paused: false,
  timer: null,
  max: 80,
};
const GROUPS = [
  ["frase", "frase"],
  ["parola", "parola"],
  ["motore", "motore"],
];

function setPath(obj, path, value) {
  const keys = path.split(".");
  const last = keys.pop();
  let node = obj;
  for (const k of keys) {
    if (node[k] === undefined || node[k] === null) node[k] = {};
    node = node[k];
  }
  node[last] = value;
}

function routeActiveCount() {
  return Object.values(route.bindings).filter((b) => b.osc.on || b.midi.on).length;
}

function renderBadge() {
  const n = routeActiveCount();
  el.routeBadge.textContent = String(n);
  el.routeBadge.classList.toggle("on", n > 0);
}

function toggleDrawer(open) {
  route.open = open;
  el.routeDrawer.hidden = !open;
  el.routeScrim.hidden = !open;
  el.routeOpen.classList.toggle("on", open);
  if (open && !route.loaded) loadRouting();
  if (open && route.loaded) refreshPorts();
  if (open) {
    loadAudio();
    loadModel();
    loadTriggers();
    startLevelPolling();
    startOutPolling();
  } else {
    stopLevelPolling();
    stopOutPolling();
  }
}

// ------------------------------------------------------------------ reti
async function loadRouting() {
  try {
    const res = await fetch("/api/routing");
    const data = await res.json();
    if (!data.ok) {
      el.routeStatus.textContent = data.error || "instradamento non disponibile";
      return;
    }
    route.loaded = true;
    route.signals = data.signals;
    route.bindings = data.bindings;
    route.globals = data.globals;
    route.notes = data.notes;
    route.scenes = data.scenes || {};
    route.activeScene = data.active_scene || null;
    route.lastNote = data.last_note;
    route.backends = data.backends;
    renderRouting();
  } catch (err) {
    el.routeStatus.textContent = `errore: ${err}`;
  }
}

async function saveRouting() {
  if (!route.loaded) return;
  try {
    const res = await fetch("/api/routing", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        osc: route.globals.osc,
        midi: route.globals.midi,
        send_partials: route.globals.send_partials,
        notes: route.notes,
        bindings: route.bindings,
      }),
    });
    const data = await res.json();
    if (data.ok) {
      route.backends = data.backends;
      route.activeScene = data.active_scene || null;
      renderScenes();
      renderStatus();
      el.routeFoot.textContent = "salvato";
    } else {
      el.routeFoot.textContent = data.error || "salvataggio rifiutato";
    }
  } catch (err) {
    el.routeFoot.textContent = `salvataggio fallito: ${err}`;
  }
}

function queueSave() {
  el.routeFoot.textContent = "…";
  clearTimeout(route.timer);
  route.timer = setTimeout(saveRouting, 320);
}

async function sendTest(id) {
  try {
    const res = await fetch("/api/routing/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ signal: id }),
    });
    const data = await res.json();
    el.routeFoot.textContent = data.ok
      ? `prova inviata · ${id} = ${Number(data.value).toFixed(3)}`
      : `prova non inviata: ${data.error || "nessun canale acceso"}`;
  } catch (err) {
    el.routeFoot.textContent = `prova fallita: ${err}`;
  }
}

// ------------------------------------------------------------------ disegno
function field(label, input, cls) {
  const wrap = document.createElement("label");
  wrap.className = "cfg-field" + (cls ? ` ${cls}` : "");
  const span = document.createElement("span");
  span.textContent = label;
  wrap.append(span, input);
  return wrap;
}

function numberInput(value, opts = {}) {
  const input = document.createElement("input");
  input.type = "number";
  input.step = opts.step ?? "any";
  if (opts.min !== undefined) input.min = String(opts.min);
  if (opts.max !== undefined) input.max = String(opts.max);
  input.value = String(value);
  return input;
}

function bindNumber(input, binding, path, opts = {}) {
  input.addEventListener("input", () => {
    const n = Number(input.value);
    if (!Number.isFinite(n)) return;
    if (opts.min !== undefined) input.value = String(Math.max(opts.min, n));
    if (opts.max !== undefined) input.value = String(Math.min(opts.max, n));
    setPath(binding, path, Number(input.value));
    queueSave();
  });
  return input;
}

function renderRouting() {
  el.oscHost.value = route.globals.osc.host;
  el.oscPort.value = String(route.globals.osc.port);
  el.sendPartials.checked = Boolean(route.globals.send_partials);
  renderPorts();

  el.routeGroups.replaceChildren();
  route.rows.clear();

  for (const [key, title] of GROUPS) {
    const signals = route.signals.filter((s) => s.group === key);
    if (!signals.length) continue;

    const head = document.createElement("h2");
    head.className = "route-group";
    const on = signals.filter((s) => {
      const b = route.bindings[s.id];
      return b && (b.osc.on || b.midi.on);
    }).length;
    head.textContent = `${title} · ${signals.length}`;
    if (on) head.dataset.on = String(on);
    el.routeGroups.append(head);

    for (const signal of signals) el.routeGroups.append(routeRow(signal));
  }

  renderBadge();
  renderStatus();
  renderScenes();
  renderNotes();
  if (!el.routeFoot.textContent || el.routeFoot.textContent === "—") {
    el.routeFoot.textContent = "le modifiche si salvano da sole in data/routing.json";
  }
  routeValues(null, true);
}

function routeRow(signal) {
  const binding = route.bindings[signal.id];
  const block = document.createElement("div");
  block.className = "route-block";
  block.dataset.id = signal.id;

  const row = document.createElement("div");
  row.className = "route-row";

  const oscBtn = document.createElement("button");
  oscBtn.className = "chip osc";
  oscBtn.textContent = "OSC";
  const midiBtn = document.createElement("button");
  midiBtn.className = "chip midi";
  midiBtn.textContent = "MIDI";

  const label = document.createElement("span");
  label.className = "route-label";
  label.textContent = signal.label;

  const value = document.createElement("span");
  value.className = "route-value";
  value.textContent = "—";

  const test = document.createElement("button");
  test.className = "route-test";
  test.textContent = "↗";
  test.title = "manda una prova su questo segnale";
  test.addEventListener("click", () => sendTest(signal.id));

  row.append(oscBtn, midiBtn, label, value, test);

  // configurazione: visibile solo quando almeno un canale e' acceso
  const cfg = document.createElement("div");
  cfg.className = "route-cfg";
  cfg.hidden = !(binding.osc.on || binding.midi.on);

  cfg.append(
    field("da sorgente", bindNumber(numberInput(binding.source.min), binding, "source.min")),
    field("a sorgente", bindNumber(numberInput(binding.source.max), binding, "source.max")),
    field(
      "messaggio OSC",
      (() => {
        const input = document.createElement("input");
        input.type = "text";
        input.spellcheck = false;
        input.value = binding.osc.address;
        input.addEventListener("input", () => {
          binding.osc.address = input.value.trim() || `/voce/${signal.id.replace(/\./g, "/")}`;
          queueSave();
        });
        return input;
      })(),
      "wide",
    ),
    field("porta OSC (0 = globale)", bindNumber(numberInput(binding.osc.port, { min: 0, max: 65535, step: 1 }),
      binding, "osc.port", { min: 0, max: 65535 }), "hint"),
    field("OSC da", bindNumber(numberInput(binding.osc.min), binding, "osc.min")),
    field("OSC a", bindNumber(numberInput(binding.osc.max), binding, "osc.max")),
    field("canale MIDI", bindNumber(numberInput(binding.midi.channel, { min: 1, max: 16, step: 1 }),
      binding, "midi.channel", { min: 1, max: 16 })),
    field("CC", bindNumber(numberInput(binding.midi.cc, { min: 0, max: 127, step: 1 }),
      binding, "midi.cc", { min: 0, max: 127 })),
    field("MIDI da", bindNumber(numberInput(binding.midi.min, { min: 0, max: 127, step: 1 }),
      binding, "midi.min", { min: 0, max: 127 })),
    field("MIDI a", bindNumber(numberInput(binding.midi.max, { min: 0, max: 127, step: 1 }),
      binding, "midi.max", { min: 0, max: 127 })),
    field("rate Hz", bindNumber(numberInput(binding.rate_hz, { min: 1, max: 60, step: 1 }),
      binding, "rate_hz", { min: 1, max: 60 }), "hint"),
  );

  const sync = () => {
    oscBtn.classList.toggle("on", binding.osc.on);
    midiBtn.classList.toggle("on", binding.midi.on);
    block.classList.toggle("armed", binding.osc.on || binding.midi.on);
    cfg.hidden = !(binding.osc.on || binding.midi.on);
    renderBadge();
  };

  oscBtn.addEventListener("click", () => {
    binding.osc.on = !binding.osc.on;
    sync();
    queueSave();
  });
  midiBtn.addEventListener("click", () => {
    binding.midi.on = !binding.midi.on;
    sync();
    queueSave();
  });

  sync();
  block.append(row, cfg);
  route.rows.set(signal.id, { value, signal, block });
  return block;
}

function renderPorts() {
  const midi = route.backends?.midi;
  el.midiPort.replaceChildren();
  const none = document.createElement("option");
  none.value = "";
  none.textContent = midi?.available ? "nessuna" : "mido non installato";
  el.midiPort.append(none);
  for (const name of midi?.ports || []) {
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = name;
    el.midiPort.append(opt);
  }
  el.midiPort.value = route.globals.midi.port || "";
  el.midiPort.disabled = !midi?.available;
}

function renderStatus() {
  const midi = route.backends?.midi;
  const bits = [`OSC ${route.globals.osc.host}:${route.globals.osc.port}`];
  if (!midi?.available) bits.push("MIDI non disponibile");
  else bits.push(midi.open ? `MIDI ${midi.open}` : "MIDI senza porta");
  el.routeStatus.textContent = bits.join(" · ");
  if (midi?.error) el.routeFoot.textContent = midi.error;
}

async function refreshPorts() {
  try {
    const res = await fetch("/api/routing");
    const data = await res.json();
    if (!data.ok) return;
    route.backends = data.backends;
    renderPorts();
    renderStatus();
  } catch {
    /* la GUI resta usabile anche se il refresh delle porte fallisce */
  }
}

// ------------------------------------------------------ monitor dell'uscita
// Il nastro non indovina: legge quello che il thread di uscita ha spedito
// davvero (OSC, CC, note on/off) e gli errori. Serve a rispondere in scena a
// "lo sta mandando?" senza un sniffer di rete aperto di fianco.
const OUT_KINDS = { osc: "OSC", cc: "CC", on: "NOTE", off: "OFF", error: "ERR", gap: "…" };

function outTime(t) {
  const d = new Date(Number(t) * 1000);
  const p = (n, w = 2) => String(n).padStart(w, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}.${p(d.getMilliseconds(), 3)}`;
}

function outText(e) {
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

function outLine(e) {
  const li = document.createElement("li");
  li.className = `out-line ${e.kind}`;
  const time = document.createElement("span");
  time.className = "out-time";
  time.textContent = outTime(e.t);
  const kind = document.createElement("span");
  kind.className = "out-kind";
  kind.textContent = OUT_KINDS[e.kind] || String(e.kind).toUpperCase();
  const text = document.createElement("span");
  text.textContent = outText(e);
  text.title = text.textContent;
  li.append(time, kind, text);
  el.outLog.prepend(li);
  while (el.outLog.children.length > outbound.max) el.outLog.lastChild.remove();
}

function renderOutStats(data, error) {
  if (error) {
    el.outStats.textContent = error;
    if (el.outTag) el.outTag.textContent = "—";
    return;
  }
  const totals = data.totals || {};
  const osc = Number(totals.osc || 0);
  const midi = Number(totals.midi || 0);
  const bits = [`OSC ${osc}`, `MIDI ${midi}`, `~${Number(data.rate || 0).toFixed(1)} msg/s`];
  if (outbound.paused) bits.push("in pausa");
  el.outStats.textContent = bits.join(" · ");
  if (el.outTag) el.outTag.textContent = String(osc + midi);
  const oscError = data.backends?.osc?.error;
  const midiError = data.backends?.midi?.error;
  if (oscError) el.routeFoot.textContent = `OSC: ${oscError}`;
  else if (midiError) el.routeFoot.textContent = midiError;
}

async function pollOutbound(reset = false) {
  if (outbound.paused && !reset) return;
  if (reset) {
    el.outLog.replaceChildren();
    outbound.seq = 0;
  }
  try {
    const res = await fetch(`/api/routing/log?since=${outbound.seq}`, { cache: "no-store" });
    const data = await res.json();
    if (!data.ok) {
      renderOutStats(null, data.error || "uscita non disponibile");
      return;
    }
    const seq = Number(data.seq) || 0;
    if (seq < outbound.seq) {
      // il server e' ripartito: il suo nastro ricomincia da zero
      el.outLog.replaceChildren();
    } else if (outbound.seq > 0) {
      // in pausa il deque del server puo' aver ruotato: lo si dice invece di
      // far credere che sia uscito tutto
      const oldest = Number(data.oldest) || 0;
      if (oldest > outbound.seq + 1) {
        outLine({
          kind: "gap",
          t: Date.now() / 1000,
          text: `${oldest - outbound.seq - 1} messaggi non mostrati (pausa lunga)`,
        });
      }
    }
    outbound.seq = seq;
    for (const entry of data.entries || []) outLine(entry);
    renderOutStats(data);
  } catch (err) {
    renderOutStats(null, `monitor non raggiungibile: ${err.message || err}`);
  }
}

function startOutPolling() {
  pollOutbound(true);
  if (outbound.timer) return;
  outbound.timer = setInterval(() => pollOutbound(false), 500);
}

function stopOutPolling() {
  clearInterval(outbound.timer);
  outbound.timer = null;
}

// ------------------------------------------- modalità · parola → evento
// Due modi di produrre l'uscita. In `analisi` decide il modello (lessici,
// segnali, frase chiusa): preciso ma in ritardo di 1–3 s. In `reattivo` decide
// una tabella di parole sul parziale: appena la parola compare, l'evento parte.
const MODE_HINT = {
  analisi:
    "per ogni parziale: spaCy + lessici → segnali → MIDI. Le frasi si chiudono " +
    "col silenzio: il finale arriva 1–3 s dopo, e i segnali seguono quello.",
  reattivo:
    "nessuna analisi: il parziale appena arriva viene confrontato con le regole " +
    "e l'evento parte subito. Niente segnali, niente accordi di frase.",
};

function renderMode() {
  const mode = route.outputMode || "analisi";
  modeButtons.forEach((b) => b.classList.toggle("on", b.dataset.mode === mode));
  if (el.modeTag) el.modeTag.textContent = mode;
  if (el.modeHint) el.modeHint.textContent = MODE_HINT[mode] || "";
  // il CSS nasconde i pannelli che esistono solo per l'analisi
  el.routeDrawer.dataset.mode = mode;
  renderTriggerStatus();
}

async function setMode(mode) {
  if (route.outputMode === mode) return;
  try {
    const res = await fetch("/api/mode", {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode }),
    });
    const data = await res.json();
    if (!data.ok) {
      if (el.modeHint) el.modeHint.textContent = data.error || "modalità non cambiata";
      return;
    }
    route.outputMode = data.mode;
    renderMode();
  } catch (err) {
    if (el.modeHint) el.modeHint.textContent = `modalità non cambiata: ${err}`;
  }
}

function defaultTriggerAction() {
  return { kind: "notes", notes: [60, 64, 67], channel: 3, velocity: 100, duration_ms: 800, cc: 20, value: 127 };
}

async function loadTriggers() {
  try {
    const res = await fetch("/api/triggers", { cache: "no-store" });
    const data = await res.json();
    if (!data.ok) {
      el.trigStatus.textContent = data.error || "regole non disponibili";
      return;
    }
    route.triggers = { enabled: Boolean(data.enabled), rules: data.rules || [] };
    route.lastTrigger = data.last || route.lastTrigger;
    renderTriggers();
  } catch (err) {
    el.trigStatus.textContent = `regole non lette: ${err}`;
  }
}

let trigTimer = null;
function queueTrigSave() {
  el.trigStatus.textContent = "…";
  clearTimeout(trigTimer);
  trigTimer = setTimeout(saveTriggers, 350);
}

async function saveTriggers() {
  // una regola senza parole e' una bozza: il server la scarta (per progetto),
  // quindi non si manda e resta locale finche' non si scrive la parola
  const ready = route.triggers.rules.filter((r) => (r.words || []).length > 0);
  try {
    const res = await fetch("/api/triggers", {
      method: "PUT",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: route.triggers.enabled, rules: ready }),
    });
    const data = await res.json();
    el.trigStatus.textContent = data.ok
      ? `${ready.length} regole · ${route.triggers.enabled ? "attive" : "spente"}`
      : `non salvate: ${data.error || "errore"}`;
  } catch (err) {
    el.trigStatus.textContent = `non salvate: ${err}`;
  }
}

function notesToText(notes) {
  return (notes || []).join(" ");
}

function textToNotes(text) {
  return (text.match(/\d+/g) || [])
    .map((n) => Number(n))
    .filter((n) => n >= 0 && n <= 127)
    .slice(0, 8);
}

function actionSummary(action) {
  if (!action) return "—";
  if (action.kind === "cc") return `CC ${action.cc} = ${action.value} · ch${action.channel}`;
  const notes = (action.notes || []).join(" ");
  return `${notes || "nessuna nota"} · ch${action.channel}`;
}

function triggerRow(rule, index) {
  // compressa di default: si vede subito "parole → azione", si apre per correggere
  const box = document.createElement("details");
  box.className = "fold fold-sub trigger-row";

  const summary = document.createElement("summary");
  const words = document.createElement("span");
  words.className = "trig-summary";
  words.textContent = (rule.words || []).join(", ") || "nuova regola — scrivi la parola";
  const tag = document.createElement("span");
  tag.className = "fold-tag";
  tag.textContent = actionSummary(rule.action);
  summary.append(words, tag);

  const head = document.createElement("div");
  head.className = "trigger-head";

  const wordInput = document.createElement("input");
  wordInput.type = "text";
  wordInput.spellcheck = false;
  wordInput.className = "trig-words";
  wordInput.value = (rule.words || []).join(", ");
  wordInput.placeholder = "rabbia, arrabbiato, incazzato";
  wordInput.title = "parole o frasi che fanno partire l'evento, separate da virgola";
  wordInput.addEventListener("input", () => {
    rule.words = wordInput.value
      .split(",")
      .map((w) => w.trim())
      .filter(Boolean);
    words.textContent = (rule.words || []).join(", ") || "nuova regola — scrivi la parola";
    queueTrigSave();
  });

  const test = document.createElement("button");
  test.className = "route-test";
  test.textContent = "↗";
  test.title = "manda adesso questa azione (non serve dire la parola)";
  test.addEventListener("click", (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    testTrigger(rule);
  });

  const del = document.createElement("button");
  del.className = "route-test";
  del.textContent = "×";
  del.title = "elimina la regola";
  del.addEventListener("click", (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    route.triggers.rules.splice(index, 1);
    renderTriggers();
    queueTrigSave();
  });

  head.append(wordInput, test, del);

  const cfg = document.createElement("div");
  cfg.className = "route-cfg";
  const action = rule.action || (rule.action = defaultTriggerAction());

  const kind = document.createElement("select");
  for (const [value, text] of [
    ["notes", "accordo / note"],
    ["cc", "control change"],
  ]) {
    const opt = document.createElement("option");
    opt.value = value;
    opt.textContent = text;
    kind.append(opt);
  }
  kind.value = action.kind === "cc" ? "cc" : "notes";

  const notes = document.createElement("input");
  notes.type = "text";
  notes.spellcheck = false;
  notes.value = notesToText(action.notes);
  notes.addEventListener("input", () => {
    action.notes = textToNotes(notes.value);
    tag.textContent = actionSummary(action);
    queueTrigSave();
  });

  const cc = numberInput(action.cc, { min: 0, max: 127, step: 1 });
  cc.addEventListener("input", () => {
    action.cc = Math.max(0, Math.min(127, Number(cc.value) || 0));
    queueTrigSave();
  });
  const ccValue = numberInput(action.value, { min: 0, max: 127, step: 1 });
  ccValue.addEventListener("input", () => {
    action.value = Math.max(0, Math.min(127, Number(ccValue.value) || 0));
    queueTrigSave();
  });

  const channel = numberInput(action.channel, { min: 1, max: 16, step: 1 });
  channel.addEventListener("input", () => {
    action.channel = Math.max(1, Math.min(16, Number(channel.value) || 1));
    queueTrigSave();
  });
  const velocity = numberInput(action.velocity, { min: 1, max: 127, step: 1 });
  velocity.addEventListener("input", () => {
    action.velocity = Math.max(1, Math.min(127, Number(velocity.value) || 1));
    queueTrigSave();
  });
  const duration = numberInput(action.duration_ms, { min: 20, max: 5000, step: 10 });
  duration.addEventListener("input", () => {
    action.duration_ms = Math.max(20, Math.min(5000, Number(duration.value) || 20));
    queueTrigSave();
  });

  const cooldown = numberInput(rule.cooldown_ms, { min: 0, max: 10000, step: 10 });
  cooldown.addEventListener("input", () => {
    rule.cooldown_ms = Math.max(0, Math.min(10000, Number(cooldown.value) || 0));
    queueTrigSave();
  });

  const retrigger = document.createElement("input");
  retrigger.type = "checkbox";
  retrigger.checked = Boolean(rule.retrigger);
  retrigger.addEventListener("change", () => {
    rule.retrigger = retrigger.checked;
    queueTrigSave();
  });
  const retriggerField = field("ripeti nella stessa frase", retrigger, "chk");

  const notesField = field("note", notes);
  const ccField = field("CC", cc);
  const valueField = field("valore", ccValue);
  const velocityField = field("velocity", velocity);
  const durationField = field("durata (ms)", duration);

  const sync = () => {
    const isCc = kind.value === "cc";
    notesField.hidden = isCc;
    velocityField.hidden = isCc;
    durationField.hidden = isCc;
    ccField.hidden = !isCc;
    valueField.hidden = !isCc;
  };
  kind.addEventListener("change", () => {
    action.kind = kind.value;
    sync();
    tag.textContent = actionSummary(action);
    queueTrigSave();
  });
  sync();

  cfg.append(
    field("azione", kind),
    notesField,
    velocityField,
    durationField,
    ccField,
    valueField,
    field("canale", channel),
    field("cooldown (ms)", cooldown),
    retriggerField,
  );

  box.append(summary, head, cfg);
  return box;
}

function renderTriggers() {
  if (!el.triggerRows) return;
  el.triggerRows.replaceChildren();
  route.triggers.rules.forEach((rule, index) => {
    el.triggerRows.append(triggerRow(rule, index));
  });
  el.trigEnabled.checked = Boolean(route.triggers.enabled);
  renderTriggerStatus();
}

function renderTriggerStatus() {
  if (!el.trigStatus) return;
  const count = route.triggers.rules.length;
  const bits = [
    `${count} regole`,
    route.triggers.enabled ? "attive" : "spente",
    `${route.outputMode === "reattivo" ? "reattivo" : "analisi"}`,
  ];
  const last = route.lastTrigger;
  if (last?.label) {
    const delay = Number.isFinite(last.since_start_ms) ? ` · +${Math.round(last.since_start_ms)} ms` : "";
    bits.push(`ultima: ${last.label} (${last.detail || "—"}${delay})`);
  }
  el.trigStatus.textContent = bits.join(" · ");
}

async function testTrigger(rule) {
  if (!(rule.words || []).length) {
    el.trigStatus.textContent = "scrivi prima la parola: una regola senza parole non esiste";
    return;
  }
  // la regola appena scritta deve arrivare al server prima della prova
  await saveTriggers();
  try {
    const res = await fetch("/api/triggers/test", {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: rule.id }),
    });
    const data = await res.json();
    el.trigStatus.textContent = data.ok
      ? `prova inviata · ${data.trigger?.label || rule.id} (${data.trigger?.detail || "—"})`
      : `prova non inviata: ${data.error || "errore"}`;
  } catch (err) {
    el.trigStatus.textContent = `prova fallita: ${err}`;
  }
}

function onTrigger(msg) {
  route.lastTrigger = msg;
  renderTriggerStatus();
}

async function resetTriggers() {
  try {
    const res = await fetch("/api/triggers/reset", { method: "POST", cache: "no-store" });
    const data = await res.json();
    if (!data.ok) {
      el.trigStatus.textContent = data.error || "regole non ripristinate";
      return;
    }
    route.triggers = { enabled: Boolean(data.enabled), rules: data.rules || [] };
    renderTriggers();
    el.trigStatus.textContent = `${route.triggers.rules.length} regole delle emozioni ripristinate`;
  } catch (err) {
    el.trigStatus.textContent = `non ripristinate: ${err}`;
  }
}


// ------------------------------------------------------------------ modello
// Il modello si cambia a caldo come il microfono, ma costa di piu': il server
// chiude il recognizer, ricarica i pesi e riapre il microfono. La GUI resta
// connessa e mostra lo stato "carico modelli…".
async function loadModel() {
  el.modelStatus.textContent = "leggo i modelli…";
  try {
    const res = await fetch("/api/model", { cache: "no-store" });
    const data = await res.json();
    if (!data.ok) {
      el.modelStatus.textContent = data.error || "modelli non disponibili";
      return;
    }
    route.models = data.models || [];
    renderModelSelects(data.config || {});
    if (data.mode === "demo") {
      el.modelStatus.textContent = "modalità demo: nessun modello caricato";
    } else {
      el.modelStatus.textContent = (data.bundled || []).length
        ? `a bordo: ${data.bundled.join(", ")} · gli altri si scaricano al primo uso`
        : "nessun modello a bordo: il primo avvio scarica da Hugging Face";
    }
  } catch (err) {
    el.modelStatus.textContent = `errore nel leggere i modelli: ${err}`;
  }
}

function modelOptionLabel(item) {
  if (!item.bundled) return `${item.id} · da scaricare`;
  const size = item.bytes ? ` · ${Math.round(item.bytes / 1e6)} MB` : "";
  return `${item.id} · a bordo${size}`;
}

function fillModelSelect(select, current) {
  if (!select) return;
  select.replaceChildren();
  const known = new Set();
  for (const item of route.models) {
    known.add(item.id);
    const opt = document.createElement("option");
    opt.value = item.id;
    opt.textContent = modelOptionLabel(item);
    select.append(opt);
  }
  if (current && !known.has(current)) {
    const opt = document.createElement("option");
    opt.value = current;
    opt.textContent = `${current} · non in elenco`;
    select.append(opt);
  }
  if (current) select.value = current;
}

function renderModelSelects(cfg) {
  fillModelSelect(el.modelFinal, cfg.model);
  fillModelSelect(el.modelRealtime, cfg.realtime_model);
  if (el.modelTag) el.modelTag.textContent = cfg.model || "—";
  if (cfg.model) el.engine.textContent = `${cfg.model} / ${cfg.realtime_model} · ${cfg.device} · ${cfg.language}`;
}

async function switchModel(payload, label) {
  el.modelStatus.textContent = `carico ${label}… (qualche secondo)`;
  setState("loading");
  try {
    const res = await fetch("/api/model", {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data.ok) {
      renderModelSelects(data.config || {});
      el.modelStatus.textContent = data.note || "modello in caricamento…";
    } else {
      el.modelStatus.textContent = `cambio rifiutato: ${data.error || "errore"}`;
      await loadModel();
    }
  } catch (err) {
    el.modelStatus.textContent = `cambio fallito: ${err}`;
    await loadModel();
  }
}

// ------------------------------------------------------- accordi per emozione
// Una sensazione prevalente non e' un valore continuo: e' un evento. Quindi
// qui si configura *cosa* suonare per ogni emozione, non un range.
function emotionNames() {
  const prefix = "sentence.emotion.";
  return route.signals.filter((s) => s.id.startsWith(prefix)).map((s) => s.id.slice(prefix.length));
}

function renderNotes() {
  const cfg = route.notes;
  if (!cfg) return;
  el.notesOn.checked = Boolean(cfg.enabled);
  setInputValue(el.notesChannel, cfg.channel);
  setInputValue(el.notesVelocity, cfg.velocity);
  setInputValue(el.notesDuration, cfg.duration_ms);
  setInputValue(el.notesInterval, cfg.min_interval_ms);
  setInputValue(el.notesThreshold, cfg.threshold);
  el.notesVelocityMode.value = cfg.velocity_mode;
  el.notesSource.value = cfg.source;
  el.notesRetrigger.checked = Boolean(cfg.retrigger);
  el.notesOverlap.value = cfg.overlap || "replace";
  setInputValue(el.notesTranspose, cfg.transpose || 0);
  setInputValue(el.notesStrum, cfg.strum_ms || 0);
  if (el.notesBehavTag) el.notesBehavTag.textContent = overlapLabel(cfg.overlap);

  const names = emotionNames();
  const rows = Array.from(el.noteRows.children);
  const sameShape =
    rows.length === names.length && rows.every((row, index) => row.dataset.emotion === names[index]);
  if (sameShape) {
    // riuso delle righe: ricrearle a ogni evento (es. cambio scena da un'altra
    // finestra) farebbe perdere il focus a chi sta scrivendo
    rows.forEach((row, index) => {
      const program = cfg.programs[names[index]] || (cfg.programs[names[index]] = { on: true, notes: [] });
      row._refresh(program);
    });
  } else {
    el.noteRows.replaceChildren();
    for (const name of names) {
      const program = cfg.programs[name] || (cfg.programs[name] = { on: true, notes: [] });
      const row = noteRow(name, program);
      row._refresh(program);
      el.noteRows.append(row);
    }
  }
  renderNotesStatus();
}

function setInputValue(input, value) {
  // non toccare il campo su cui l'utente sta scrivendo
  if (!input || document.activeElement === input) return;
  input.value = String(value);
}

function noteRow(name, program) {
  const row = document.createElement("div");
  row.className = "note-row";
  row.dataset.emotion = name;

  const label = document.createElement("button");
  label.className = "chip midi";
  label.textContent = name;
  label.title = "accendi o spegni l'accordo di questa emozione";

  const notes = document.createElement("input");
  notes.type = "text";
  notes.spellcheck = false;
  notes.className = "note-input";
  notes.placeholder = "48 54 55 61";
  notes.value = (program.notes || []).join(" ");
  notes.title = "note MIDI (0-127), separate da spazio: premute insieme";

  const test = document.createElement("button");
  test.className = "route-test";
  test.textContent = "↗";
  test.title = "suona questo accordo sulla porta MIDI aperta";
  test.addEventListener("click", () => testNotes(name));

  // il programma si rilegge da route.notes: un evento `scenes` sostituisce
  // l'oggetto e i closure non devono scrivere nella copia vecchia
  const current = () => {
    if (!route.notes) return program;
    return (route.notes.programs[name] ||= { on: true, notes: [] });
  };
  const sync = () => label.classList.toggle("on", Boolean(current().on));
  label.addEventListener("click", () => {
    const p = current();
    p.on = !p.on;
    sync();
    renderNotesStatus();
    queueSave();
  });
  notes.addEventListener("input", () => {
    const parsed = (notes.value.match(/\d+/g) || []).map(Number).filter((n) => n >= 0 && n <= 127);
    current().notes = [...new Set(parsed)].slice(0, 8);
    renderNotesStatus();
    queueSave();
  });

  row._refresh = (next) => {
    const p = route.notes?.programs?.[name] || next;
    if (document.activeElement !== notes) notes.value = (p.notes || []).join(" ");
    sync();
  };
  sync();
  row.append(label, notes, test);
  return row;
}

function overlapLabel(mode) {
  return { replace: "sostituisci", add: "aggiungi", latch: "latch" }[mode] || "sostituisci";
}

async function releaseNotes() {
  try {
    const res = await fetch("/api/routing/notes/release", { method: "POST" });
    const data = await res.json();
    el.notesStatus.textContent = data.ok ? "note lasciate" : `non rilasciate: ${data.error || "errore"}`;
  } catch (err) {
    el.notesStatus.textContent = `rilascio fallito: ${err}`;
  }
}

// ------------------------------------------------------------------ scene
// In live si cambia scena, non si "configura": la tendina serve a preparare, i
// tasti 1-9 servono a suonare. Una scena e' una `notes` completa.
const sceneNames = () => Object.keys(route.scenes || {});

function renderScenes() {
  if (!el.sceneSelect) return;
  const names = sceneNames();
  const keep = route.activeScene || el.sceneSelect.value || names[0] || "";
  el.sceneSelect.replaceChildren();
  names.forEach((name, index) => {
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = `${index + 1} · ${name}`;
    el.sceneSelect.append(opt);
  });
  el.sceneSelect.value = names.includes(keep) ? keep : names[0] || "";
  if (el.sceneActive) el.sceneActive.textContent = route.activeScene || (names.length ? "modificata" : "—");
}

async function sceneRequest(path, payload) {
  try {
    const res = await fetch(path, {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload || {}),
    });
    return await res.json();
  } catch (err) {
    return { ok: false, error: String(err) };
  }
}

function adoptScenes(data) {
  if (!data || !data.ok) return false;
  route.scenes = data.scenes || {};
  route.activeScene = data.active_scene || null;
  route.notes = data.notes || route.notes;
  route.lastNote = data.last_note ?? route.lastNote;
  renderScenes();
  renderNotes();
  return true;
}

async function applyScene(name) {
  if (!name) return;
  const data = await sceneRequest("/api/scenes/apply", { name });
  if (adoptScenes(data)) {
    el.notesStatus.textContent = `scena «${name}» · canale ${route.notes.channel} · ${route.notes.enabled ? "attiva" : "disattivata"}`;
  } else {
    el.notesStatus.textContent = `scena non caricata: ${data.error || "errore"}`;
  }
}

async function saveSceneAs() {
  const suggested = route.activeScene || `scena${sceneNames().length + 1}`;
  const name = window.prompt("nome della scena, max 8 caratteri (sovrascrive se esiste)", suggested);
  if (!name || !name.trim()) return;
  if (name.trim().length > 8) {
    el.notesStatus.textContent = `nome troppo lungo: ${name.trim().length} caratteri (max 8)`;
    return;
  }
  const data = await sceneRequest("/api/scenes", { name: name.trim(), notes: route.notes });
  if (adoptScenes(data)) {
    el.notesStatus.textContent = `scena «${name.trim()}» salvata · tasti 1-9 per richiamarla`;
  } else {
    el.notesStatus.textContent = `scena non salvata: ${data.error || "errore"}`;
  }
}

async function deleteScene() {
  const name = el.sceneSelect.value;
  if (!name) return;
  if (!window.confirm(`eliminare la scena «${name}»?`)) return;
  const data = await sceneRequest("/api/scenes/delete", { name });
  if (adoptScenes(data)) el.notesStatus.textContent = `scena «${name}» eliminata`;
  else el.notesStatus.textContent = `scena non eliminata: ${data.error || "errore"}`;
}

function onScenesEvent(msg) {
  // un'altra finestra (o il server) ha cambiato scena: la GUI si allinea
  adoptScenes(msg);
}

function renderNotesStatus() {
  const cfg = route.notes;
  if (!cfg) return;
  const names = emotionNames();
  const armed = names.filter((n) => cfg.programs[n]?.on && (cfg.programs[n]?.notes || []).length).length;
  const midi = route.backends?.midi;
  const bits = [`canale ${cfg.channel}`, `${armed} accordi pronti`];
  if (!cfg.enabled) bits.push("disattivato");
  if (!midi?.available) bits.push("MIDI non disponibile");
  else if (!midi.open) bits.push("nessuna porta MIDI aperta");
  if (route.lastNote?.emotion) {
    const v = route.lastNote.velocity !== undefined ? ` v${route.lastNote.velocity}` : "";
    bits.push(`ultimo: ${route.lastNote.emotion} (${(route.lastNote.notes || []).join(" ")})${v}`);
  }
  el.notesStatus.textContent = bits.join(" · ");
  if (el.notesTag) el.notesTag.textContent = cfg.enabled ? `${armed}` : "off";
}

async function testNotes(emotion) {
  try {
    const res = await fetch("/api/routing/notes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ emotion }),
    });
    const data = await res.json();
    el.notesStatus.textContent = data.ok
      ? `accordo ${emotion} inviato · ${(data.notes || []).join(" ")} (v${data.velocity})`
      : `accordo non inviato: ${data.error || "nessuna porta MIDI"}`;
  } catch (err) {
    el.notesStatus.textContent = `prova fallita: ${err}`;
  }
}

function onChord(msg) {
  if (!msg.emotion) return;
  route.lastNote = msg;
  renderNotesStatus();
}

// --------------------------------------------------------- ingresso audio
// L'elenco arriva dal server: ogni voce porta con se' l'host API, perche' su
// Windows lo stesso microfono compare piu' volte (MME, DirectSound, WASAPI).
async function loadAudio() {
  el.audioStatus.textContent = "leggo i dispositivi…";
  try {
    const res = await fetch("/api/audio", { cache: "no-store" });
    const data = await res.json();
    const select = el.audioDevice;
    select.replaceChildren();

    const auto = document.createElement("option");
    auto.value = "";
    auto.textContent = "predefinito di sistema";
    select.append(auto);

    for (const device of data.devices || []) {
      const option = document.createElement("option");
      option.value = device.key;
      option.textContent = device.label || `${device.name} · ${device.host_api_name}`;
      select.append(option);
    }
    select.value = data.current || "";
    const trim = Number(data.trim_db ?? 0);
    el.trimSlider.value = String(trim);
    el.trimValue.textContent = `${trim} dB`;

    if (data.error) {
      el.audioStatus.textContent = `driver audio non disponibile: ${data.error}`;
      select.disabled = true;
    } else if (data.mode === "demo") {
      el.audioStatus.textContent = "modalità demo: l'ingresso è simulato";
      select.disabled = true;
    } else if (!data.devices || !data.devices.length) {
      el.audioStatus.textContent = "nessun ingresso trovato: attacca il microfono e premi aggiorna";
      select.disabled = false;
    } else {
      el.audioStatus.textContent = `${data.devices.length} ingressi · il cambio riapre il microfono senza ricaricare il modello`;
      select.disabled = false;
    }
    el.trimSlider.disabled = select.disabled;
  } catch (err) {
    el.audioStatus.textContent = `errore nel leggere i dispositivi: ${err}`;
  }
}

async function switchAudio(key) {
  el.audioDevice.disabled = true;
  el.audioStatus.textContent = "riapro il microfono…";
  try {
    const res = await fetch("/api/audio", {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key }),
    });
    const data = await res.json();
    if (data.ok) {
      const label = el.audioDevice.selectedOptions[0]?.textContent || key || "predefinito";
      el.audioStatus.textContent = data.warning ? `⚠ ${data.warning}` : `ingresso: ${label}`;
    } else {
      el.audioStatus.textContent = `cambio rifiutato: ${data.error || "errore"}`;
      await loadAudio(); // riallinea la select al valore reale
    }
  } catch (err) {
    el.audioStatus.textContent = `cambio fallito: ${err}`;
    await loadAudio();
  } finally {
    el.audioDevice.disabled = false;
  }
}

function routeValues(signals, force = false) {
  if (signals) Object.assign(route.values, signals);
  if (!route.loaded || (!signals && !force)) return;
  for (const [id, entry] of route.rows) {
    const v = route.values[id];
    const empty = v === null || v === undefined;
    const text = empty
      ? "—"
      : Number(v).toFixed(entry.signal.digits ?? 2) +
        (entry.signal.unit ? ` ${entry.signal.unit}` : "");
    if (entry.shown === text) continue; // niente scritture DOM inutili
    entry.shown = text;
    entry.value.textContent = text;
    entry.value.classList.toggle("none", empty);
  }
}

// ------------------------------------------------------- livello / trim
let levelTimer = null;
let trimTimer = null;

function renderLevel(status) {
  const dbfs = Number(status.dbfs ?? -60);
  const peak = Number(status.peak_dbfs ?? -60);
  const pct = (v) => Math.max(0, Math.min(100, ((v + 60) / 60) * 100));
  el.levelFill.style.width = `${pct(dbfs)}%`;
  el.levelFill.dataset.clip = dbfs > -3 ? "hot" : dbfs > -12 ? "warm" : "ok";
  el.levelPeak.style.left = `${pct(peak)}%`;
  el.levelDb.textContent = `${dbfs.toFixed(0)} dBFS`;
  if (status.state === "error") {
    el.levelInfo.textContent = "errore";
    el.audioStatus.textContent = `cattura: ${status.error || "errore"}`;
  } else {
    const who = status.device_name || status.device || "predefinito";
    el.levelInfo.textContent =
      `${who} · ${status.rate || "—"} Hz · ${status.channels || "—"}ch · ${status.state}`;
  }
}

async function pollLevel() {
  try {
    const res = await fetch("/api/audio/level", { cache: "no-store" });
    renderLevel(await res.json());
  } catch {
    /* il meter non deve rompere il pannello */
  }
}

function startLevelPolling() {
  if (levelTimer) return;
  pollLevel();
  levelTimer = setInterval(pollLevel, 150);
}

function stopLevelPolling() {
  clearInterval(levelTimer);
  levelTimer = null;
}

async function saveTrim() {
  const db = Number(el.trimSlider.value);
  try {
    const res = await fetch("/api/audio/trim", {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ db }),
    });
    const data = await res.json();
    if (!data.ok) el.audioStatus.textContent = `trim non salvato: ${data.error || "errore"}`;
  } catch (err) {
    el.audioStatus.textContent = `trim non salvato: ${err}`;
  }
}

// --------------------------------------------------- controlli globali
el.routeOpen.addEventListener("click", () => toggleDrawer(!route.open));
el.routeClose.addEventListener("click", () => toggleDrawer(false));
el.routeScrim.addEventListener("click", () => toggleDrawer(false));

el.audioRefresh.addEventListener("click", () => loadAudio());
el.audioDevice.addEventListener("change", () => {
  switchAudio(el.audioDevice.value || null);
});
el.trimSlider.addEventListener("input", () => {
  el.trimValue.textContent = `${el.trimSlider.value} dB`;
  clearTimeout(trimTimer);
  trimTimer = setTimeout(saveTrim, 200);
});

el.oscHost.addEventListener("input", () => {
  route.globals.osc.host = el.oscHost.value.trim() || "127.0.0.1";
  queueSave();
  renderStatus();
});
el.oscPort.addEventListener("input", () => {
  const n = Number(el.oscPort.value);
  if (!Number.isFinite(n) || n < 1) return;
  route.globals.osc.port = Math.min(65535, n);
  queueSave();
  renderStatus();
});
el.midiPort.addEventListener("change", () => {
  route.globals.midi.port = el.midiPort.value;
  queueSave();
});
el.sendPartials.addEventListener("change", () => {
  route.globals.send_partials = el.sendPartials.checked;
  queueSave();
});

// ------------------------------------------------------------ monitor uscita
el.outPause.addEventListener("click", () => {
  outbound.paused = !outbound.paused;
  el.outPause.textContent = outbound.paused ? "riprendi" : "pausa";
  if (!outbound.paused) pollOutbound(false);
});
el.outClear.addEventListener("click", () => {
  el.outLog.replaceChildren();
});

// ------------------------------------------- modalità e regole parola → evento
modeButtons.forEach((button) => {
  button.addEventListener("click", () => setMode(button.dataset.mode));
});
el.trigEnabled.addEventListener("change", () => {
  route.triggers.enabled = el.trigEnabled.checked;
  renderTriggerStatus();
  queueTrigSave();
});
el.trigAdd.addEventListener("click", () => {
  route.triggers.rules.push({
    // l'id resta stabile dal browser al file: senza, la prova non troverebbe la regola
    id: `regola${route.triggers.rules.length + 1}-${Date.now().toString(36).slice(-4)}`,
    label: "nuova",
    words: [],
    action: defaultTriggerAction(),
    cooldown_ms: 600,
    retrigger: false,
  });
  renderTriggers();
});
el.trigDefaults.addEventListener("click", () => resetTriggers());

// ------------------------------------------------------------------ modello
el.modelRefresh.addEventListener("click", () => loadModel());
el.modelFinal.addEventListener("change", () => switchModel({ model: el.modelFinal.value }, el.modelFinal.value));
el.modelRealtime.addEventListener("change", () =>
  switchModel({ realtime_model: el.modelRealtime.value }, el.modelRealtime.value),
);
el.modelCustomGo.addEventListener("click", () => {
  const value = el.modelCustom.value.trim();
  if (value) switchModel({ model: value }, value);
});

// ------------------------------------------------------------------ accordi
function noteNumber(input, key, opts = {}) {
  input.addEventListener("input", () => {
    const n = Number(input.value);
    if (!Number.isFinite(n) || !route.notes) return;
    route.notes[key] = Math.max(opts.min ?? 0, Math.min(opts.max ?? 99999, n));
    renderNotesStatus();
    queueSave();
  });
}

el.notesOn.addEventListener("change", () => {
  if (!route.notes) return;
  route.notes.enabled = el.notesOn.checked;
  renderNotesStatus();
  queueSave();
});
el.notesSource.addEventListener("change", () => {
  if (!route.notes) return;
  route.notes.source = el.notesSource.value;
  queueSave();
});
el.notesVelocityMode.addEventListener("change", () => {
  if (!route.notes) return;
  route.notes.velocity_mode = el.notesVelocityMode.value;
  queueSave();
});
el.notesRetrigger.addEventListener("change", () => {
  if (!route.notes) return;
  route.notes.retrigger = el.notesRetrigger.checked;
  queueSave();
});
noteNumber(el.notesChannel, "channel", { min: 1, max: 16 });
noteNumber(el.notesVelocity, "velocity", { min: 1, max: 127 });
noteNumber(el.notesDuration, "duration_ms", { min: 20, max: 5000 });
noteNumber(el.notesInterval, "min_interval_ms", { min: 0, max: 10000 });
noteNumber(el.notesThreshold, "threshold", { min: 0, max: 1 });
noteNumber(el.notesTranspose, "transpose", { min: -12, max: 12 });
noteNumber(el.notesStrum, "strum_ms", { min: 0, max: 200 });
el.notesOverlap.addEventListener("change", () => {
  if (!route.notes) return;
  route.notes.overlap = el.notesOverlap.value;
  if (el.notesBehavTag) el.notesBehavTag.textContent = overlapLabel(route.notes.overlap);
  queueSave();
});
el.notesRelease.addEventListener("click", () => releaseNotes());
el.sceneSelect.addEventListener("change", () => {
  if (el.sceneActive) el.sceneActive.textContent = route.activeScene || "—";
});
el.sceneApply.addEventListener("click", () => applyScene(el.sceneSelect.value));
el.sceneSave.addEventListener("click", () => saveSceneAs());
el.sceneDelete.addEventListener("click", () => deleteScene());

// ---------------------------------------------------------------- tasti
document.addEventListener("keydown", (e) => {
  const typing = Boolean(e.target && e.target.closest && e.target.closest("input, select, textarea"));
  // 1-9 = cambia scena: in live si suona con i tasti, non col mouse
  if (!typing && !e.ctrlKey && !e.metaKey && !e.altKey && /^[1-9]$/.test(e.key)) {
    const name = sceneNames()[Number(e.key) - 1];
    if (name) {
      applyScene(name);
      return;
    }
  }
  if (e.key === "Escape" && route.open) {
    toggleDrawer(false);
    return;
  }
  if (e.key === "Escape") {
    state.follow = true;
    renderFollow();
    document.querySelectorAll(".w.sel").forEach((n) => n.classList.remove("sel"));
  }
  if (!typing && e.key === "c") {
    el.history.replaceChildren();
  }
});

renderFollow();
setState("starting");
connect();
