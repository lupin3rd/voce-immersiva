"""Instradamento dei valori prodotti: OSC e MIDI.

Ogni numero che il prototipo calcola (emozioni della frase, valenza, salienza
della parola, ritardo, RTF...) e' un *segnale* con un id stabile. La GUI mostra
una riga per segnale con due interruttori: OSC e MIDI. Acceso uno, acceso
l'altro, o entrambi.

Tre scelte deliberate:

1. **Nessuna dipendenza obbligatoria.** OSC e' codificato a mano (sono ~20 righe:
   stringa padded a 4 byte + typetag `,f` + float32 big-endian). MIDI usa `mido`
   se c'e'; se manca, l'app parte lo stesso e la GUI dice cosa installare.
2. **Rimappatura dichiarata, non implicita.** Ogni binding porta con se' il
   range sorgente (es. valenza 1..9) e il range destinazione (MIDI 1..127,
   OSC 0..1). Il valore e' tagliato agli estremi, non wrappato.
3. **Il traffico non blocca il loop degli eventi.** I messaggi finiscono in una
   coda consumata da un thread dedicato: una porta MIDI lenta non rallenta la
   trascrizione. La coda e' corta e per i valori continui vale l'ultimo.
"""

from __future__ import annotations

import copy
import json
import logging
import math
import queue
import socket
import struct
import threading
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("voce.outbound")

EMOTIONS = ("gioia", "tristezza", "rabbia", "paura", "fiducia", "disgusto", "sorpresa", "attese")

# Tutte le norme nel nostro ANEW-It normalizzato stanno su una scala 1..9
# (verificato su data/lexicons/anew_it.tsv: min 1.1, max 9.0 su tutti i campi).
NORMS = {
    "valence": ("valenza", 1.0, 9.0, 2),
    "arousal": ("arousal", 1.0, 9.0, 2),
    "dominance": ("dominanza", 1.0, 9.0, 2),
    "concreteness": ("concretezza", 1.0, 9.0, 2),
    "imageability": ("immaginabilità", 1.0, 9.0, 2),
    "familiarity": ("familiarità", 1.0, 9.0, 2),
}


@dataclass(frozen=True)
class Signal:
    """Un numero instradabile. `kind` dice dove pescarlo nell'evento."""

    id: str
    label: str
    group: str  # "frase" | "parola" | "motore"
    lo: float
    hi: float
    kind: str  # "aggregate" | "word" | "metrics"
    path: tuple[str, ...]
    unit: str = ""
    digits: int = 2


def _catalog() -> list[Signal]:
    out: list[Signal] = []
    for name in EMOTIONS:
        out.append(
            Signal(f"sentence.emotion.{name}", f"emozione {name}", "frase", 0.0, 1.0,
                   "aggregate", ("emotions", name))
        )
    for key, (label, lo, hi, digits) in NORMS.items():
        out.append(
            Signal(f"sentence.{key}", label, "frase", lo, hi, "aggregate", (key,), digits=digits)
        )
    out.append(Signal("sentence.known_ratio", "parole note", "frase", 0.0, 1.0,
                      "aggregate", ("known_ratio",)))

    out.append(Signal("word.salience", "salienza", "parola", 0.0, 1.0, "word", ("emotion", "score")))
    out.append(Signal("word.gap", "distacco", "parola", 0.0, 0.6, "word", ("emotion", "gap")))
    for name in EMOTIONS:
        out.append(
            Signal(f"word.emotion.{name}", f"emozione {name}", "parola", 0.0, 1.0,
                   "word", ("emotions", name))
        )
    for key, (label, lo, hi, digits) in NORMS.items():
        out.append(Signal(f"word.{key}", label, "parola", lo, hi, "word", (key,), digits=digits))
    out.append(Signal("word.zipf", "frequenza zipf", "parola", 0.0, 8.0, "word", ("zipf",)))
    out.append(Signal("word.hardness", "durezza", "parola", 0.0, 1.0, "word", ("hardness",)))
    out.append(Signal("word.sonority", "morbidezza", "parola", 0.0, 1.0, "word", ("sonority",)))
    out.append(Signal("word.delay_ms", "ritardo parola", "parola", 0.0, 15000.0, "word",
                      ("t", "delay_ms"), unit="ms", digits=0))
    out.append(Signal("word.p", "confidenza", "parola", 0.0, 1.0, "word", ("t", "p")))

    out.append(Signal("engine.final_ms", "latenza finale", "motore", 0.0, 2000.0,
                      "metrics", ("final_ms",), unit="ms", digits=0))
    out.append(Signal("engine.final_ms_avg", "latenza finale media", "motore", 0.0, 2000.0,
                      "metrics", ("final_ms_avg",), unit="ms", digits=0))
    out.append(Signal("engine.partial_ms", "latenza primo parziale", "motore", 0.0, 2000.0,
                      "metrics", ("partial_ms",), unit="ms", digits=0))
    out.append(Signal("engine.rtf", "rtf", "motore", 0.0, 1.0, "metrics", ("rtf_avg",)))
    out.append(Signal("engine.utterances", "frasi", "motore", 0.0, 500.0,
                      "metrics", ("utterances",), digits=0))
    out.append(Signal("engine.rejected", "scarti", "motore", 0.0, 200.0,
                      "metrics", ("rejected",), digits=0))
    return out


SIGNALS: list[Signal] = _catalog()
SIGNAL_BY_ID: dict[str, Signal] = {s.id: s for s in SIGNALS}

# libreria MIDI comoda: se manca, l'app funziona lo stesso (solo OSC)
MIDI_CC_RESERVED = 120  # >= 120 sono channel mode: non li proponiamo come default


def _slug(signal_id: str) -> str:
    return "/voce/" + signal_id.replace(".", "/").replace("_", "-")


def default_cc(index: int) -> int:
    return 20 + (index % (MIDI_CC_RESERVED - 20))


def default_binding(index: int, signal: Signal) -> dict:
    return {
        "source": {"min": signal.lo, "max": signal.hi},
        "osc": {"on": False, "address": _slug(signal.id), "port": 0, "min": 0.0, "max": 1.0},
        "midi": {"on": False, "channel": 1, "cc": default_cc(index), "min": 1, "max": 127},
        "rate_hz": 20.0,
    }


def default_globals() -> dict:
    return {
        "osc": {"host": "127.0.0.1", "port": 9000},
        "midi": {"port": ""},
        "send_partials": True,
    }


DEFAULT_BINDINGS: dict[str, dict] = {
    s.id: default_binding(i, s) for i, s in enumerate(SIGNALS)
}


# ------------------------------------------------------------------ estrazione
def _get(node, path: tuple[str, ...]):
    for key in path:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    return node


def extract(event: dict) -> dict[str, float | None]:
    """Valore corrente di ogni segnale, dal payload che sta per andare in GUI.

    Le norme "parola" seguono l'ultima parola di contenuto della frase in corso
    (la stessa che la GUI mostra quando non e' bloccata su una parola).

    La frase ha un valore solo quando un aggregato esiste; il motore legge le
    metriche. Un `None` non viene mai spedito: meglio nessun messaggio di un
    valore inventato.
    """
    aggregate = dict(event.get("aggregate") or {})
    metrics = event.get("metrics") or {}
    words = event.get("words") or []
    if aggregate and aggregate.get("known_ratio") is None:
        # fallback per eventi senza il calcolo di _aggregate: il denominatore
        # sono le parole di contenuto, non tutti i token.
        total = aggregate.get("content")
        if total is None:
            total = aggregate.get("words") or 0
        aggregate["known_ratio"] = (aggregate.get("known") or 0) / total if total else None

    # ogni segnale "parola" prende l'ultima parola che ha davvero quel campo
    source = {"aggregate": aggregate, "metrics": metrics, "word": words[::-1]}

    out: dict[str, float | None] = {}
    for signal in SIGNALS:
        bucket = source[signal.kind]
        if signal.kind == "word":
            value = None
            for word in bucket:
                value = _get(word, signal.path)
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    break
                value = None
        else:
            value = _get(bucket, signal.path)
        out[signal.id] = float(value) if isinstance(value, (int, float)) else None
    return out


# --------------------------------------------------------------------- rimappa
def remap(value: float, src_min: float, src_max: float, dst_min: float, dst_max: float) -> float:
    """Taglia agli estremi (no wrap-around) e riporta sul range di destinazione."""
    span = src_max - src_min
    t = 0.5 if abs(span) < 1e-9 else (value - src_min) / span
    t = min(1.0, max(0.0, t))
    return dst_min + t * (dst_max - dst_min)


# ----------------------------------------------------------------------- OSC
def _osc_pad(raw: bytes) -> bytes:
    return raw + b"\x00" * (4 - len(raw) % 4)


def osc_message(address: str, value: float) -> bytes:
    """OSC 1.0: indirizzo padded, typetag `,f`, float32 big-endian."""
    return _osc_pad(address.encode("utf-8")) + _osc_pad(b",f") + struct.pack(">f", float(value))


class OscOut:
    def __init__(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setblocking(False)
        self.sent = 0
        self.last_error: str | None = None

    def send(self, host: str, port: int, address: str, value: float) -> None:
        try:
            self._sock.sendto(osc_message(address, value), (host, int(port)))
            self.sent += 1
            self.last_error = None
        except Exception as exc:  # porta sbagliata, host irrisolvibile, rete
            self.last_error = f"{type(exc).__name__}: {exc}"

    def close(self) -> None:
        try:
            self._sock.close()
        except Exception:
            pass


# ---------------------------------------------------------------------- MIDI
class MidiOut:
    """Wrapper tollerante su mido: senza mido/python-rtmidi la GUI lo dice."""

    def __init__(self) -> None:
        self._mido = None
        self._port = None
        self._port_name: str | None = None
        self.last_error: str | None = None
        self.sent = 0
        try:
            # import locale: dipendenza opzionale, non deve rompere l'avvio
            import mido

            self._mido = mido
        except Exception as exc:
            self.last_error = (
                f"mido assente: installa con `pip install mido python-rtmidi` ({type(exc).__name__})"
            )

    @property
    def available(self) -> bool:
        return self._mido is not None

    @property
    def ready(self) -> bool:
        return self._port is not None

    @property
    def open_name(self) -> str | None:
        return self._port_name

    def ports(self) -> list[str]:
        if self._mido is None:
            return []
        try:
            return list(self._mido.get_output_names())
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            return []

    def open(self, name: str | None) -> None:
        if self._mido is None or not name:
            return
        if self._port is not None and self._port_name == name:
            return
        self.close()
        try:
            self._port = self._mido.open_output(name)
            self._port_name = name
            self.last_error = None
            log.debug("MIDI out: %s", name)
        except Exception as exc:
            self._port = None
            self._port_name = None
            self.last_error = f"{type(exc).__name__}: {exc}"

    def send_cc(self, channel: int, cc: int, value: int) -> None:
        if self._port is None:
            return
        try:
            self._port.send(
                self._mido.Message("control_change", channel=channel, control=cc, value=value)
            )
            self.sent += 1
            self.last_error = None
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"

    def close(self) -> None:
        if self._port is not None:
            try:
                self._port.close()
            except Exception:
                pass
        self._port = None
        self._port_name = None


# -------------------------------------------------------------------- router
class Router:
    """Tiene i binding, li applica agli eventi e spedisce fuori dal loop."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.osc = OscOut()
        self.midi = MidiOut()
        self.globals = default_globals()
        self.bindings = copy.deepcopy(DEFAULT_BINDINGS)
        self._last_sent: dict[str, float] = {}
        self._last_value: dict[str, float] = {}
        self._q: queue.Queue = queue.Queue(maxsize=2048)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="outbound", daemon=True)
        self._thread.start()
        self.load()

    # ------------------------------------------------------------ persistenza
    def load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text("utf-8"))
        except Exception as exc:
            log.warning("routing illeggibile (%s): uso i default", exc)
            return
        self._install(raw, save=False)

    def _install(self, raw: dict, *, save: bool) -> None:
        globals_ = default_globals()
        for section in ("osc", "midi"):
            for key, value in (raw.get(section) or {}).items():
                if key in globals_[section]:
                    globals_[section][key] = value
        if isinstance(raw.get("send_partials"), bool):
            globals_["send_partials"] = raw["send_partials"]

        bindings = copy.deepcopy(DEFAULT_BINDINGS)
        for sid, incoming in (raw.get("bindings") or {}).items():
            if sid not in bindings or not isinstance(incoming, dict):
                continue
            merged = bindings[sid]
            for section in ("source", "osc", "midi"):
                if isinstance(incoming.get(section), dict):
                    for key, value in incoming[section].items():
                        if key in merged[section]:
                            merged[section][key] = value
            if isinstance(incoming.get("rate_hz"), (int, float)):
                merged["rate_hz"] = float(incoming["rate_hz"])

        self.bindings = {sid: _sanitize(sid, b) for sid, b in bindings.items()}
        self.globals = _sanitize_globals(globals_)
        self.midi.open(self.globals["midi"]["port"] or None)
        if save:
            self.save()

    def save(self) -> None:
        if self.path is None:
            return
        payload = {
            "version": 1,
            **{k: v for k, v in self.globals.items()},
            "bindings": {
                sid: b for sid, b in self.bindings.items() if b != DEFAULT_BINDINGS[sid]
            },
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", "utf-8")
        except Exception as exc:
            log.warning("salvataggio routing fallito: %s", exc)

    # ------------------------------------------------------------------ API
    def apply(self, raw: dict) -> dict:
        """Sostituisce i binding (copia-e-scrivi: nessun lock in lettura)."""
        self._install(raw if isinstance(raw, dict) else {}, save=True)
        return self.snapshot()

    def snapshot(self) -> dict:
        return {
            "signals": [
                {
                    "id": s.id,
                    "label": s.label,
                    "group": s.group,
                    "lo": s.lo,
                    "hi": s.hi,
                    "unit": s.unit,
                    "digits": s.digits,
                }
                for s in SIGNALS
            ],
            "bindings": self.bindings,
            "globals": self.globals,
            "backends": {
                "osc": {"available": True, "error": self.osc.last_error, "sent": self.osc.sent},
                "midi": {
                    "available": self.midi.available,
                    "error": self.midi.last_error,
                    "sent": self.midi.sent,
                    "ports": self.midi.ports(),
                    "open": self.midi.open_name,
                },
            },
        }

    def test(self, signal_id: str) -> dict:
        """Manda una volta il valore corrente (o il centro del range)."""
        signal = SIGNAL_BY_ID.get(signal_id)
        if signal is None:
            return {"ok": False, "error": f"segnale sconosciuto: {signal_id}"}
        value = self._last_value.get(signal_id)
        if value is None:
            value = (signal.lo + signal.hi) / 2
        sent = self._dispatch(signal_id, value)
        binding = self.bindings[signal_id]
        error = self.osc.last_error or self.midi.last_error
        if binding["midi"]["on"] and not self.midi.ready:
            error = error or "nessuna porta MIDI aperta (scegline una)"
        if sent == 0 and not error:
            error = "nessun canale acceso su questo segnale"
        return {"ok": sent > 0, "sent": sent, "value": value, "error": error}

    # ------------------------------------------------------------- instradare
    def process(self, event: dict) -> None:
        values = event.get("signals")
        if not values:
            return
        self._last_value.update({k: v for k, v in values.items() if v is not None})
        kind = event.get("type")
        if kind != "final" and not self.globals["send_partials"]:
            return
        now = time.monotonic()
        for sid, value in values.items():
            if value is None:
                continue
            binding = self.bindings.get(sid)
            if binding is None:
                continue
            if not (binding["osc"]["on"] or binding["midi"]["on"]):
                continue
            # rate limit: i parziali arrivano molte volte al secondo, il finale
            # passa sempre (e' il valore che l'utente considera definitivo)
            if kind != "final":
                interval = 1.0 / max(1.0, float(binding["rate_hz"]))
                if now - self._last_sent.get(sid, 0.0) < interval:
                    continue
            self._last_sent[sid] = now
            self._dispatch(sid, value, binding=binding)

    def _dispatch(self, sid: str, value: float, *, binding: dict | None = None) -> int:
        binding = binding or self.bindings.get(sid)
        if binding is None:
            return 0
        source = binding["source"]
        sent = 0
        osc = binding["osc"]
        if osc["on"]:
            port = int(osc["port"] or self.globals["osc"]["port"])
            mapped = remap(value, source["min"], source["max"], osc["min"], osc["max"])
            self._push(("osc", self.globals["osc"]["host"], port, str(osc["address"]), mapped))
            sent += 1
        midi = binding["midi"]
        if midi["on"] and self.midi.ready:
            scaled = remap(value, source["min"], source["max"], midi["min"], midi["max"])
            self._push(("midi", int(midi["channel"]) - 1, int(midi["cc"]), round(scaled)))
            sent += 1
        return sent

    def _push(self, item: tuple) -> None:
        try:
            self._q.put_nowait(item)
        except queue.Full:
            # la coda e' piena: per un segnale continuo l'ultimo valore e' quello
            # che conta, quindi si scarta il piu' vecchio invece di bloccare
            try:
                self._q.get_nowait()
                self._q.put_nowait(item)
            except Exception:
                pass

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                item = self._q.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                if item[0] == "osc":
                    _, host, port, address, value = item
                    self.osc.send(host, port, address, value)
                else:
                    _, channel, cc, value = item
                    self.midi.send_cc(channel, cc, value)
            except Exception:
                log.exception("invio outbound fallito")

    def close(self) -> None:
        self._stop.set()
        self.osc.close()
        self.midi.close()


# ------------------------------------------------------------------ sanificare
def _num(value, default: float) -> float:
    """Il JSON arriva dal browser: un campo vuoto o sporco non deve rompere tutto."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return default if math.isnan(number) else number


def _clamp(value, lo, hi):
    return max(lo, min(hi, value))


def _sanitize(sid: str, binding: dict) -> dict:
    signal = SIGNAL_BY_ID[sid]
    source = binding["source"]
    src_min = _num(source["min"], signal.lo)
    src_max = _num(source["max"], signal.hi)
    if abs(src_max - src_min) < 1e-9:
        src_min, src_max = signal.lo, signal.hi

    osc = binding["osc"]
    osc_min = _num(osc["min"], 0.0)
    osc_max = _num(osc["max"], 1.0)
    if abs(osc_max - osc_min) < 1e-9:
        osc_min, osc_max = 0.0, 1.0

    midi = binding["midi"]
    midi_min = round(_clamp(_num(midi["min"], 1), 0, 127))
    midi_max = round(_clamp(_num(midi["max"], 127), 0, 127))
    if midi_min == midi_max:
        midi_min, midi_max = 1, 127

    address = str(osc["address"] or _slug(sid)).strip()
    if not address.startswith("/"):
        address = "/" + address

    return {
        "source": {"min": src_min, "max": src_max},
        "osc": {
            "on": bool(osc["on"]),
            "address": address,
            "port": round(_clamp(_num(osc["port"], 0.0), 0, 65535)),
            "min": osc_min,
            "max": osc_max,
        },
        "midi": {
            "on": bool(midi["on"]),
            "channel": round(_clamp(_num(midi["channel"], 1), 1, 16)),
            "cc": round(_clamp(_num(midi["cc"], 0), 0, 127)),
            "min": midi_min,
            "max": midi_max,
        },
        "rate_hz": _clamp(_num(binding["rate_hz"], 20.0), 1.0, 60.0),
    }


def _sanitize_globals(globals_: dict) -> dict:
    host = str(globals_["osc"]["host"] or "127.0.0.1").strip()
    port = round(_clamp(_num(globals_["osc"]["port"], 9000), 1, 65535))
    return {
        "osc": {"host": host or "127.0.0.1", "port": port},
        "midi": {"port": str(globals_["midi"]["port"] or "")},
        "send_partials": bool(globals_["send_partials"]),
    }


def default_path() -> Path:
    """Dove salvare l'instradamento: cartella utente, non accanto al pacchetto."""
    from .paths import routing_path

    return routing_path()
