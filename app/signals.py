"""Catalogo dei segnali instradabili, estrazione dal payload e rimappatura.

Un *segnale* e' un numero che il prototipo calcola (emozioni della frase,
valenza, salienza della parola, ritardo, RTF...) con un id stabile. Qui vivono
il catalogo, i binding di default e la conversione degli eventi in valori.
Le dipendenze sono solo dalla stdlib: nessun socket, nessun thread.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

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


# ------------------------------------------------------------- numeri
def _num(value, default: float) -> float:
    """Il JSON arriva dal browser: un campo vuoto o sporco non deve rompere tutto."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return default if math.isnan(number) else number


def _clamp(value, lo, hi):
    return max(lo, min(hi, value))
