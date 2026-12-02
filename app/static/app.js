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
};

const state = {
  follow: true,
  selected: null, // {word, key}
  currentKey: null,
  finals: [],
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
function onPartial(event) {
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
  const words = event.words || [];
  if (!words.length) return;
  const key = `f${event.seq}`;
  const box = document.createElement("div");
  renderLine(box, words, key, "line hist");
  el.history.append(box.firstChild);
  while (el.history.children.length > 10) el.history.firstChild.remove();

  // la frase e' passata in cronologia: il rigo live si svuota
  el.live.replaceChildren();

  renderAggregate(event.aggregate);
  renderTiming(words);
  el.sQuality.textContent = formatQuality(event.quality);
  renderMetrics(event.metrics);
  routeValues(event.signals);
  pushLatency(event.final_ms);

  if (state.follow) {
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

function onHello(msg) {
  const cfg = msg.config || {};
  el.engine.textContent = `${cfg.model} / ${cfg.realtime_model} · ${cfg.device} · ${cfg.language}`;
  (msg.history || []).forEach((ev) => onFinal(ev));
  if (msg.last_reject) onRejected(msg.last_reject);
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
  backends: null,
  values: {},
  rows: new Map(),
  timer: null,
};

const GROUPS = [
  ["frase", "frase"],
  ["parola", "parola"],
  ["motore", "motore"],
];

const getPath = (obj, path) => path.split(".").reduce((o, k) => (o == null ? o : o[k]), obj);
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
    startLevelPolling();
  } else {
    stopLevelPolling();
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
        bindings: route.bindings,
      }),
    });
    const data = await res.json();
    if (data.ok) {
      route.backends = data.backends;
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
    if (v === null || v === undefined) {
      entry.value.textContent = "—";
      entry.value.classList.add("none");
      continue;
    }
    entry.value.classList.remove("none");
    entry.value.textContent =
      Number(v).toFixed(entry.signal.digits ?? 2) + (entry.signal.unit ? ` ${entry.signal.unit}` : "");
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

// ---------------------------------------------------------------- tasti
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && route.open) {
    toggleDrawer(false);
    return;
  }
  if (e.key === "Escape") {
    state.follow = true;
    renderFollow();
    document.querySelectorAll(".w.sel").forEach((n) => n.classList.remove("sel"));
  }
  if (e.key === "c") {
    el.history.replaceChildren();
  }
});

renderFollow();
setState("starting");
connect();
