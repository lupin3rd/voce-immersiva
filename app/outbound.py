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
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from .paths import write_text_atomic

log = logging.getLogger("voce.outbound")

# Quanti messaggi tenere in memoria per il monitor della GUI. Serve a *vedere*
# che cosa e' uscito davvero: la GUI li legge con /api/routing/log?since=N e
# mostra solo i nuovi. Un deque da 120 voci e' un nastro di pochi secondi con
# i valori continui a 20 Hz, e non cresce con la durata della scena.
LOG_MAX = 120

# sentinella: "la chiave non c'era nel payload" (distinta da un valore nullo)
_UNSET = object()

# versione dei file di configurazione che sappiamo leggere
SUPPORTED_VERSION = 1


def _warn_if_newer(raw: dict, what: str) -> None:
    """Un file scritto da una versione futura si prova a leggere, ma lo si dice."""
    version = raw.get("version")
    if isinstance(version, int) and version > SUPPORTED_VERSION:
        log.warning(
            "%s di una versione piu' nuova (%s > %s): provo a leggerlo comunque",
            what,
            version,
            SUPPORTED_VERSION,
        )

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


# ------------------------------------------------------------------ accordi
# Oltre ai CC continui serve un evento *discreto*: la sensazione prevalente di
# una frase diventa un accordo, cioe' N note premute insieme sullo stesso
# canale. I valori sono solo un punto di partenza (la GUI li lascia cambiare):
# consonanze per gioia/fiducia, settime diminuite per paura/disgusto, cluster
# basso per rabbia, salto d'ottava per sorpresa, sospensione per attese.
DEFAULT_PROGRAMS: dict[str, tuple[int, ...]] = {
    "gioia": (60, 64, 67, 72),
    "tristezza": (57, 60, 64, 67),
    "rabbia": (48, 54, 55, 61),
    "paura": (49, 52, 55, 58),
    "fiducia": (48, 55, 60, 64),
    "disgusto": (47, 48, 53, 54),
    "sorpresa": (72, 78, 84, 85),
    "attese": (43, 50, 55, 60),
}

NOTES_MAX = 8  # un accordo piu' grande non e' piu' una sensazione
OVERLAP_MODES = ("replace", "add", "latch")


def default_programs() -> dict[str, dict]:
    return {name: {"on": True, "notes": list(DEFAULT_PROGRAMS[name])} for name in EMOTIONS}


def default_notes() -> dict:
    return {
        "enabled": False,
        # dove si legge la sensazione prevalente: frase chiusa o parola in corso
        "source": "sentence",
        "channel": 1,
        "velocity": 100,
        # "fixed": sempre la stessa velocity; "score": segue l'intensita'
        "velocity_mode": "fixed",
        "duration_ms": 700,
        "min_interval_ms": 400,
        "threshold": 0.0,
        # False = un accordo solo quando la sensazione cambia (di norma basta)
        "retrigger": False,
        # cosa fa un accordo nuovo a quello che sta ancora suonando:
        #   "replace" spegne subito il precedente (default: un accordo alla volta)
        #   "add"     lo lascia morire alla sua durata (i cluster si sommano)
        #   "latch"   lo tiene premuto finche' non arriva un altro accordo
        "overlap": "replace",
        "transpose": 0,
        # 0 = note insieme; >0 = note sfasate di N ms (accordo "strimpellato")
        "strum_ms": 0,
        "programs": default_programs(),
    }


# -------------------------------------------------------------------- scene
# Le due possibilita' della mappatura scritte a mano
# (mappatura_emozioni_midi.docx): accordi a 4 note sul canale 3, una nota sola
# per emozione sul canale 4. Sono scene di partenza, non leggi: si modificano in
# GUI e si salvano addosso, e in live si cambiano con un tasto (1..9).
# Nomi corti: si leggono nel pannello e si scelgono al volo in live, dove non
# c'e' tempo per una frase. Otto caratteri sono il tetto (SCENE_NAME_MAX).
SCENE_CHORDS = "accordi"      # canale 3
SCENE_SINGLE = "singole"      # canale 4 (una nota per emozione)

SCENE_NAME_MAX = 8

DOCX_CHORDS: dict[str, tuple[int, ...]] = {
    "gioia": (64, 68, 71, 75),
    "tristezza": (53, 56, 60, 63),
    "rabbia": (37, 44, 50, 53),
    "paura": (47, 50, 53, 56),
    "fiducia": (58, 62, 65, 72),
    "disgusto": (51, 57, 58, 64),
    "sorpresa": (69, 73, 76, 80),
    "attese": (55, 60, 62, 65),
}

DOCX_SINGLE: dict[str, tuple[int, ...]] = {
    "gioia": (74,),
    "tristezza": (48,),
    "rabbia": (39,),
    "paura": (61,),
    "fiducia": (83,),
    "disgusto": (52,),
    "sorpresa": (89,),
    "attese": (67,),
}


def _scene(notes_map: dict[str, tuple[int, ...]], **overrides) -> dict:
    """Una scena = una `notes` completa: si applica e si salva tutta intera."""
    cfg = default_notes()
    cfg["enabled"] = True
    cfg["programs"] = {
        name: {"on": True, "notes": list(notes_map.get(name, DEFAULT_PROGRAMS[name]))}
        for name in EMOTIONS
    }
    cfg.update(overrides)
    return cfg


def default_scenes() -> dict[str, dict]:
    return {
        SCENE_CHORDS: _scene(DOCX_CHORDS, channel=3, duration_ms=900, velocity=100),
        SCENE_SINGLE: _scene(DOCX_SINGLE, channel=4, duration_ms=400, velocity=90),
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

    def send(self, host: str, port: int, address: str, value: float) -> bool:
        try:
            self._sock.sendto(osc_message(address, value), (host, int(port)))
            self.sent += 1
            self.last_error = None
            return True
        except Exception as exc:  # porta sbagliata, host irrisolvibile, rete
            self.last_error = f"{type(exc).__name__}: {exc}"
            return False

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

    def send_note_on(self, channel: int, note: int, velocity: int) -> None:
        if self._port is None:
            return
        try:
            self._port.send(
                self._mido.Message("note_on", channel=channel, note=note, velocity=velocity)
            )
            self.sent += 1
            self.last_error = None
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"

    def send_note_off(self, channel: int, note: int) -> None:
        if self._port is None:
            return
        try:
            self._port.send(
                self._mido.Message("note_off", channel=channel, note=note, velocity=0)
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

    def __init__(self, path: Path | None = None, scenes_path: Path | None = None) -> None:
        self.path = path
        self.scenes_path = scenes_path
        self.scenes: dict[str, dict] = default_scenes()
        self.active_scene: str | None = next(iter(self.scenes))
        self.osc = OscOut()
        self.midi = MidiOut()
        self.globals = default_globals()
        self.notes = default_notes()
        self.bindings = copy.deepcopy(DEFAULT_BINDINGS)
        # da dove vengono le note correnti: se il routing le porta, sono loro
        # l'autorita' e la scena attiva si deduce (non si sovrascrive al riavvio)
        self._notes_from_file = False
        self._explicit_active: object = _UNSET
        self._scenes_loaded = False
        self._last_sent: dict[str, float] = {}
        self._last_value: dict[str, float] = {}
        # monitor dell'uscita: cosa e' stato mandato davvero, in ordine
        self._log: deque = deque(maxlen=LOG_MAX)
        self._log_seq = 0
        self._errors: dict[str, str] = {}
        # il nastro lo scrive il thread outbound ma lo legge il loop asyncio
        # (e `fire` ci scrive dal loop): seq e append devono essere atomici
        self._monitor_lock = threading.Lock()
        # stato del trigger degli accordi: cambia solo quando si manda un accordo
        self.note_seq = 0
        self.last_note: dict | None = None
        # modalità reattiva: ultimo evento parola → MIDI partito davvero
        self.trigger_seq = 0
        self.last_trigger: dict | None = None
        self._note_emotion: str | None = None
        self._note_at = 0.0
        self._q: queue.Queue = queue.Queue(maxsize=2048)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="outbound", daemon=True)
        self._thread.start()
        self.load()
        self._load_scenes()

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
        """Installa un payload parziale: le sezioni assenti restano com'erano."""
        raw = raw if isinstance(raw, dict) else {}
        _warn_if_newer(raw, "routing")
        globals_ = copy.deepcopy(self.globals)
        for section in ("osc", "midi"):
            incoming = raw.get(section)
            if not isinstance(incoming, dict):
                continue
            for key, value in incoming.items():
                if key in globals_[section]:
                    globals_[section][key] = value
        if isinstance(raw.get("send_partials"), bool):
            globals_["send_partials"] = raw["send_partials"]

        if "bindings" in raw:
            bindings = copy.deepcopy(DEFAULT_BINDINGS)
            incoming_bindings = raw.get("bindings")
            if isinstance(incoming_bindings, dict):
                for sid, incoming in incoming_bindings.items():
                    if sid not in bindings or not isinstance(incoming, dict):
                        continue
                    merged = bindings[sid]
                    for section in ("source", "osc", "midi"):
                        block = incoming.get(section)
                        if isinstance(block, dict):
                            for key, value in block.items():
                                if key in merged[section]:
                                    merged[section][key] = value
                    if isinstance(incoming.get("rate_hz"), (int, float)):
                        merged["rate_hz"] = float(incoming["rate_hz"])
            self.bindings = {sid: _sanitize(sid, b) for sid, b in bindings.items()}

        self.globals = _sanitize_globals(globals_)

        notes_given = "notes" in raw
        if notes_given:
            self.notes = _sanitize_notes(raw.get("notes"))
        self._notes_from_file = notes_given
        self._explicit_active = raw.get("active") if "active" in raw else _UNSET

        self.midi.open(self.globals["midi"]["port"] or None)
        if self._scenes_loaded:
            self._apply_active(notes_given)
        if save:
            self.save()

    def _apply_active(self, notes_given: bool) -> None:
        """Allinea l'etichetta della scena alle note che ci sono davvero.

        Una modifica a mano esce dalla scena (`active_scene = None`); una scena
        dichiarata vale solo se le note sono le sue. Cosi' al riavvio le note
        salvate in routing.json non vengono sovrascritte dalla scena vecchia.
        """
        explicit = self._explicit_active
        if notes_given:
            if (
                isinstance(explicit, str)
                and explicit in self.scenes
                and self.scenes[explicit] == self.notes
            ):
                self.active_scene = explicit
            else:
                self.active_scene = next(
                    (name for name, scene in self.scenes.items() if scene == self.notes),
                    None,
                )
        elif isinstance(explicit, str) and explicit in self.scenes:
            self.active_scene = explicit
            self.notes = _sanitize_notes(self.scenes[explicit])

    def save(self) -> None:
        if self.path is None:
            return
        payload = {
            "version": 1,
            **{k: v for k, v in self.globals.items()},
            # la scena attiva vive qui: scenes.json puo' essere piu' vecchio
            "active": self.active_scene,
            "notes": self.notes,
            "bindings": {
                sid: b for sid, b in self.bindings.items() if b != DEFAULT_BINDINGS[sid]
            },
        }
        try:
            write_text_atomic(self.path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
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
            "notes": self.notes,
            "scenes": self.scenes,
            "active_scene": self.active_scene,
            "last_note": self.last_note,
            "backends": self._backends(),
        }

    def _backends(self) -> dict:
        return {
            "osc": {"available": True, "error": self.osc.last_error, "sent": self.osc.sent},
            "midi": {
                "available": self.midi.available,
                "error": self.midi.last_error,
                "sent": self.midi.sent,
                "ports": self.midi.ports(),
                "open": self.midi.open_name,
            },
        }

    # ---------------------------------------------------------------- monitor
    def _record(self, kind: str, **fields) -> None:
        """Annota un messaggio uscito (o un errore): la GUI lo mostra."""
        with self._monitor_lock:
            self._log_seq += 1
            entry = {"seq": self._log_seq, "t": round(time.time(), 3), "kind": kind}
            entry.update(fields)
            self._log.append(entry)

    def _check_error(self, kind: str, holder) -> None:
        """Un errore nuovo (non ripetuto a ogni messaggio) finisce nel nastro."""
        error = getattr(holder, "last_error", None)
        if not error:
            with self._monitor_lock:
                self._errors.pop(kind, None)
            return
        with self._monitor_lock:
            if self._errors.get(kind) == error:
                return
            self._errors[kind] = error
        self._record("error", channel=kind, text=error)

    def tail(self, since: int = 0, limit: int = LOG_MAX) -> dict:
        """Messaggi con `seq > since`, piu' i totali: la GUI li consuma a poll."""
        with self._monitor_lock:
            log = list(self._log)
            seq = self._log_seq
            now = time.time()
            recent = sum(1 for e in log if now - e["t"] <= 2.0)
        entries = [e for e in log if e["seq"] > since]
        return {
            "seq": seq,
            # primo seq ancora in memoria: se > since+1 la GUI sa di aver perso
            # dei messaggi (es. pausa lunga con il deque ruotato)
            "oldest": log[0]["seq"] if log else seq + 1,
            "entries": entries[-limit:],
            "rate": round(recent / 2.0, 1),
            "totals": {"osc": self.osc.sent, "midi": self.midi.sent},
            "backends": self._backends(),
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

    def test_notes(self, emotion: str) -> dict:
        """Suona l'accordo di un'emozione, senza aspettare che venga detta.

        Modalita' fissa `replace`: una prova non deve lasciare un accordo
        appeso nel synth. Arpeggio e trasposizione sono quelli configurati,
        cosi' la prova suona davvero come suonera' in scena.
        """
        cfg = self.notes
        program = cfg["programs"].get(emotion)
        if program is None:
            return {"ok": False, "error": f"emozione sconosciuta: {emotion}"}
        if not program["notes"]:
            return {"ok": False, "error": f"nessuna nota impostata per {emotion}"}
        if not self.midi.ready:
            return {"ok": False, "error": "nessuna porta MIDI aperta (scegline una)"}
        notes = _transpose(program["notes"], int(cfg["transpose"]))
        if not notes:
            return {"ok": False, "error": "la trasposizione porta le note fuori range"}
        channel = int(cfg["channel"]) - 1
        velocity = int(cfg["velocity"])
        # modalita' fissa `replace`: una prova non deve lasciare note appese
        self._push(
            ("notes", channel, tuple(notes), velocity, cfg["duration_ms"], "replace",
             cfg["strum_ms"])
        )
        return {"ok": True, "sent": 1, "notes": notes, "velocity": velocity}

    def release_notes(self) -> dict:
        """Lascia subito tutto quello che sta suonando (serve con `latch`)."""
        self._push(("release",))
        return {"ok": True}

    # ------------------------------------------------------------ reattivo
    def fire(self, rule: dict, delay_ms: float | None = None) -> dict:
        """Manda adesso l'azione di una regola parola → evento.

        È il cuore della modalità reattiva: nessun segnale, nessuna soglia,
        nessuna attesa della frase. Se la porta MIDI non è aperta lo dice, invece
        di far finta di niente: in scena un evento che non parte deve vedersi.
        """
        action = dict(rule.get("action") or {})
        if not self.midi.ready:
            return {"ok": False, "error": "nessuna porta MIDI aperta (scegline una)"}
        if action.get("kind") == "cc":
            channel = int(action.get("channel") or 1) - 1
            cc = int(action.get("cc") or 0)
            value = int(action.get("value") or 0)
            self._push(("cc", channel, cc, value))
            detail = f"CC {cc} = {value} · canale {channel + 1}"
        else:
            notes = [int(n) for n in action.get("notes") or [] if 0 <= int(n) <= 127]
            if not notes:
                return {"ok": False, "error": "la regola non ha note da suonare"}
            channel = int(action.get("channel") or 1) - 1
            self._push(
                (
                    "notes",
                    channel,
                    tuple(notes),
                    int(action.get("velocity") or 100),
                    int(action.get("duration_ms") or 700),
                    "replace",
                    0,
                )
            )
            detail = f"note {' '.join(str(n) for n in notes)} · canale {channel + 1}"
        self.trigger_seq += 1
        self.last_trigger = {
            "seq": self.trigger_seq,
            "id": str(rule.get("id") or ""),
            "label": str(rule.get("label") or rule.get("id") or ""),
            "text": str(rule.get("text") or ""),
            "detail": detail,
            "since_start_ms": round(delay_ms, 1) if isinstance(delay_ms, (int, float)) else None,
            "at": round(time.time(), 3),
        }
        self._record("trigger", channel=detail, text=self.last_trigger["label"])
        return {"ok": True, "trigger": self.last_trigger}

    # -------------------------------------------------------------- le scene
    def _load_scenes(self) -> None:
        path = self.scenes_path
        file_active = None
        if path is not None and path.exists():
            try:
                raw = json.loads(path.read_text("utf-8"))
            except Exception as exc:
                log.warning("scene illeggibili (%s): uso i default", exc)
                raw = None
            if isinstance(raw, dict):
                _warn_if_newer(raw, "scene")
                incoming = raw.get("scenes")
                scenes: dict[str, dict] = {}
                if isinstance(incoming, dict):
                    for name, value in incoming.items():
                        clean = str(name).strip()
                        if clean:
                            scenes[clean] = _sanitize_notes(value)
                if scenes:
                    self.scenes = scenes
                file_active = raw.get("active")
        self._scenes_loaded = True
        if not self._notes_from_file:
            # il routing non porta note: vale la scena attiva del file scene
            self._explicit_active = file_active
            if isinstance(file_active, str) and file_active in self.scenes:
                self.active_scene = file_active
                self.notes = _sanitize_notes(self.scenes[file_active])
                return
        self._apply_active(self._notes_from_file)

    def _save_scenes(self) -> None:
        path = self.scenes_path
        if path is None:
            return
        payload = {
            "version": 1,
            "active": self.active_scene,
            "scenes": self.scenes,
        }
        try:
            write_text_atomic(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
        except Exception as exc:
            log.warning("salvataggio scene fallito: %s", exc)

    def save_scene(self, name: str, notes: dict | None = None) -> dict:
        """Salva la configurazione accordi corrente (o quella passata) come scena."""
        clean = str(name or "").strip()
        if not clean:
            return {"ok": False, **self.snapshot(), "error": "serve un nome per la scena"}
        if len(clean) > SCENE_NAME_MAX:
            return {
                "ok": False,
                **self.snapshot(),
                "error": f"nome troppo lungo (max {SCENE_NAME_MAX} caratteri)",
            }
        self.scenes[clean] = _sanitize_notes(self.notes if notes is None else notes)
        self.active_scene = clean
        self._save_scenes()
        return {"ok": True, **self.snapshot()}

    def delete_scene(self, name: str) -> dict:
        clean = str(name or "").strip()
        if clean not in self.scenes:
            return {"ok": False, **self.snapshot(), "error": f"scena sconosciuta: {clean}"}
        if len(self.scenes) == 1:
            return {"ok": False, **self.snapshot(), "error": "serve almeno una scena"}
        del self.scenes[clean]
        if self.active_scene == clean:
            self.active_scene = None
        self._save_scenes()
        return {"ok": True, **self.snapshot()}

    def apply_scene(self, name: str) -> dict:
        """Mette in scena una scena: rilascia le note e sostituisce la config.

        E' l'operazione da fare in live: non tocca modello, microfono né valori
        continui, e non lascia mai un accordo appeso della scena precedente.
        """
        clean = str(name or "").strip()
        scene = self.scenes.get(clean)
        if scene is None:
            return {"ok": False, **self.snapshot(), "error": f"scena sconosciuta: {clean}"}
        self.release_notes()
        self.notes = _sanitize_notes(scene)
        # riparte pulita: la stessa emozione deve poter suonare di nuovo
        self._note_emotion = None
        self._note_at = 0.0
        self.active_scene = clean
        self.save()
        self._save_scenes()
        return {"ok": True, **self.snapshot()}


    # ------------------------------------------------------------- instradare
    def process(self, event: dict) -> None:
        values = event.get("signals")
        # i valori continui possono mancare (evento senza analisi), gli accordi
        # no: la sensazione prevalente vive in `aggregate`, non nei signals
        if values:
            self._process_values(event, values)
        self._maybe_notes(event)

    def _process_values(self, event: dict, values: dict) -> None:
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

    def _maybe_notes(self, event: dict) -> None:
        """Un accordo quando la sensazione prevalente cambia (o a ogni frase).

        Non e' un CC che segue un valore: e' un evento. Per questo di norma si
        manda solo al *cambio* di emozione dominante, con un intervallo minimo
        e una soglia, altrimenti una frase lunga farebbe partire lo stesso
        accordo decine di volte.
        """
        cfg = self.notes
        if not cfg["enabled"] or not self.midi.ready:
            return
        kind = event.get("type")
        if cfg["source"] == "word":
            if kind not in ("partial", "final"):
                return
            # chi ha spento i parziali non si aspetta accordi a ogni parola
            if kind == "partial" and not self.globals["send_partials"]:
                return
            name, score = _dominant_word(event)
        else:
            if kind != "final":
                return
            name, score = _dominant_sentence(event)
        if not name or score < cfg["threshold"]:
            return
        program = cfg["programs"].get(name)
        if not program or not program["on"] or not program["notes"]:
            return
        if not cfg["retrigger"] and name == self._note_emotion:
            return
        now = time.monotonic()
        if (now - self._note_at) * 1000.0 < cfg["min_interval_ms"]:
            return
        velocity = int(cfg["velocity"])
        if cfg["velocity_mode"] == "score":
            velocity = round(remap(score, 0.0, 1.0, 40.0, float(cfg["velocity"])))
        notes = _transpose(program["notes"], int(cfg["transpose"]))
        if not notes:
            return  # trasposizione fuori range: meglio nessun accordo che uno sbagliato
        self._note_emotion = name
        self._note_at = now
        self.note_seq += 1
        self.last_note = {
            "emotion": name,
            "score": round(score, 3),
            "notes": notes,
            "velocity": velocity,
            "overlap": cfg["overlap"],
            "seq": self.note_seq,
        }
        self._push(
            ("notes", int(cfg["channel"]) - 1, tuple(notes), velocity, cfg["duration_ms"],
             cfg["overlap"], cfg["strum_ms"])
        )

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
            self._push(("cc", int(midi["channel"]) - 1, int(midi["cc"]), round(scaled)))
            sent += 1
        return sent

    def _push(self, item: tuple) -> None:
        """Accoda un messaggio per il thread di uscita.

        Con la coda piena si scarta il messaggio continuo piu' vecchio (OSC o
        CC di un segnale): per un valore continuo vale l'ultimo. I messaggi
        discreti (note, release) non si scartano mai se c'e' un continuo da
        buttare: una nota appesa nel synth in scena si sente.
        """
        try:
            self._q.put_nowait(item)
            return
        except queue.Full:
            pass
        keep: list[tuple] = []
        dropped = False
        while True:
            try:
                queued = self._q.get_nowait()
            except queue.Empty:
                break
            if not dropped and queued[0] in ("osc", "cc"):
                dropped = True
                continue
            keep.append(queued)
        for queued in keep:
            try:
                self._q.put_nowait(queued)
            except queue.Full:
                pass
        if dropped or item[0] not in ("osc", "cc"):
            try:
                self._q.put_nowait(item)
            except queue.Full:
                pass

    def _run(self) -> None:
        # timeline MIDI: (quando, "on"|"off", canale, nota, velocity)
        # serve sia per i note_off sia per gli accordi "strimpellati", dove i
        # note_on sono sfasati di `strum_ms` l'uno dall'altro
        timeline: list[tuple[float, str, int, int, int]] = []
        while not self._stop.is_set():
            now = time.monotonic()
            timeline = self._flush_timeline(timeline, now)
            # se un evento scade prima del prossimo in coda, non si aspetta 0.2s
            timeout = min(0.2, max(0.0, timeline[0][0] - now)) if timeline else 0.2
            try:
                item = self._q.get(timeout=timeout)
            except queue.Empty:
                continue
            try:
                kind = item[0]
                if kind == "osc":
                    _, host, port, address, value = item
                    if self.osc.send(host, port, address, value):
                        self._record(
                            "osc",
                            address=address,
                            value=round(float(value), 4),
                            host=host,
                            port=int(port),
                        )
                    self._check_error("OSC", self.osc)
                elif kind == "cc":
                    _, channel, cc, value = item
                    if self.midi.ready:
                        self.midi.send_cc(channel, cc, value)
                        self._record("cc", channel=channel + 1, cc=cc, value=value)
                    self._check_error("MIDI", self.midi)
                elif kind == "release":
                    timeline = self._flush_timeline(timeline, float("inf"))
                elif kind == "notes":
                    _, channel, notes, velocity, duration, overlap, strum_ms = item
                    timeline = self._schedule_chord(
                        timeline, channel, notes, velocity, duration, overlap, strum_ms
                    )
                elif kind == "quit":
                    break
            except Exception:
                log.exception("invio outbound fallito")
        # chiusura: nessuna nota deve restare premuta nel synth
        self._flush_timeline(timeline, float("inf"))

    def _schedule_chord(
        self,
        timeline: list,
        channel: int,
        notes,
        velocity: int,
        duration,
        overlap: str,
        strum_ms,
    ) -> list:
        """Accorda le note e decide che fine fa quello che sta gia' suonando."""
        if overlap in ("replace", "latch"):
            # un accordo alla volta: si spengono subito le note precedenti
            timeline = self._flush_timeline(timeline, float("inf"))

        start = time.monotonic()
        # con `latch` non c'e' scadenza: l'accordo resta finche' non ne arriva un altro
        release_at = float("inf") if overlap == "latch" else start + max(0.02, duration / 1000.0)
        strum = max(0.0, float(strum_ms or 0)) / 1000.0
        for index, note in enumerate(notes):
            offset = index * strum
            if offset <= 0:
                self._note_on(channel, note, velocity)
            else:
                timeline.append((start + offset, "on", channel, note, velocity))
            timeline.append((release_at + offset, "off", channel, note, 0))
        timeline.sort()
        return timeline

    def _note_on(self, channel: int, note: int, velocity: int) -> None:
        if not self.midi.ready:
            return
        self.midi.send_note_on(channel, note, velocity)
        self._record("on", channel=channel + 1, note=note, velocity=velocity)
        self._check_error("MIDI", self.midi)

    def _note_off(self, channel: int, note: int) -> None:
        if not self.midi.ready:
            return
        self.midi.send_note_off(channel, note)
        self._record("off", channel=channel + 1, note=note)
        self._check_error("MIDI", self.midi)

    def _flush_timeline(self, timeline: list, now: float) -> list:
        while timeline and timeline[0][0] <= now:
            _, kind, channel, note, velocity = timeline.pop(0)
            if kind == "on":
                self._note_on(channel, note, velocity)
            else:
                self._note_off(channel, note)
        return timeline

    def close(self) -> None:
        """Chiude mandando prima i note_off ancora pendenti.

        Si accoda un `release` + `quit` e si aspetta che il thread li abbia
        smaltiti: chiudere subito socket/porta MIDI mentre la coda ha ancora
        dentro un note_off lascerebbe la nota appesa nel synth.
        """
        self._push(("release",))
        self._push(("quit",))
        try:
            self._thread.join(timeout=2.0)
        except Exception:
            pass
        self._stop.set()
        if self._thread.is_alive():
            try:
                self._thread.join(timeout=0.5)
            except Exception:
                pass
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


def _note_list(value, fallback: list[int]) -> list[int]:
    """Lista di note da JSON o da stringa ("48 54 55 61", "48,54,55,61").

    Una lista vuota resta vuota: svuotare il campo di un'emozione e' il modo
    per dire "questa emozione non manda accordi" senza spegnere tutto.
    """
    if isinstance(value, str):
        value = value.replace(",", " ").split()
    if not isinstance(value, (list, tuple)):
        return list(fallback)
    notes: list[int] = []
    for item in value:
        try:
            note = round(float(item))
        except (TypeError, ValueError):
            continue
        if 0 <= note <= 127 and note not in notes:
            notes.append(note)
        if len(notes) >= NOTES_MAX:
            break
    return notes


def _sanitize_notes(raw) -> dict:
    """Config degli accordi: quella del browser, sempre ricondotta a valori validi."""
    base = default_notes()
    raw = raw if isinstance(raw, dict) else {}
    programs = base["programs"]
    incoming = raw.get("programs")
    if isinstance(incoming, dict):
        for name in EMOTIONS:
            item = incoming.get(name)
            if isinstance(item, dict):
                programs[name] = {
                    "on": bool(item.get("on", True)),
                    "notes": _note_list(item.get("notes"), programs[name]["notes"]),
                }
            elif isinstance(item, (list, tuple, str)):
                # forma corta ammessa: "rabbia": [48, 54, 55, 61]
                programs[name] = {
                    "on": True,
                    "notes": _note_list(item, programs[name]["notes"]),
                }
    return {
        "enabled": bool(raw.get("enabled", base["enabled"])),
        "source": "word" if str(raw.get("source")) == "word" else "sentence",
        "channel": round(_clamp(_num(raw.get("channel"), 1), 1, 16)),
        "velocity": round(_clamp(_num(raw.get("velocity"), 100), 1, 127)),
        "velocity_mode": "score" if str(raw.get("velocity_mode")) == "score" else "fixed",
        "duration_ms": round(_clamp(_num(raw.get("duration_ms"), 700), 20, 5000)),
        "min_interval_ms": round(_clamp(_num(raw.get("min_interval_ms"), 400), 0, 10000)),
        "threshold": _clamp(_num(raw.get("threshold"), 0.0), 0.0, 1.0),
        "retrigger": bool(raw.get("retrigger", base["retrigger"])),
        "overlap": _overlap(raw.get("overlap")),
        "transpose": round(_clamp(_num(raw.get("transpose"), 0), -12, 12)),
        "strum_ms": round(_clamp(_num(raw.get("strum_ms"), 0), 0, 200)),
        "programs": programs,
    }


def _overlap(value) -> str:
    """Come un accordo nuovo tratta quello ancora in suono."""
    text = str(value or "").strip().lower()
    return text if text in OVERLAP_MODES else "replace"


def _transpose(notes, semitones: int) -> list[int]:
    """Trasporta l'accordo; le note che uscirebbero da 0..127 si scartano."""
    if not semitones:
        return list(notes)
    return [note + semitones for note in notes if 0 <= note + semitones <= 127]


def _dominant_sentence(event: dict) -> tuple[str | None, float]:
    """Emozione dominante della frase e la sua intensita' (0..1)."""
    emotion = (event.get("aggregate") or {}).get("emotion")
    if not isinstance(emotion, dict) or not emotion.get("name"):
        return None, 0.0
    try:
        score = float(emotion.get("score") or 0.0)
    except (TypeError, ValueError):
        score = 0.0
    return str(emotion["name"]), score


def _dominant_word(event: dict) -> tuple[str | None, float]:
    """Emozione dominante dell'ultima parola che ne ha una."""
    for word in reversed(event.get("words") or []):
        emotions = word.get("emotions") or {}
        if not emotions:
            continue
        name, score = max(emotions.items(), key=lambda kv: kv[1])
        return str(name), float(score)
    return None, 0.0


def default_path() -> Path:
    """Dove salvare l'instradamento: cartella utente, non accanto al pacchetto."""
    from .paths import routing_path

    return routing_path()
