"""Parola chiave → evento immediato: la modalità «reattivo».

Perché esiste, in una frase: in scena il ritardo che si paga non è il modello,
è l'**attesa della fine della frase**. Il percorso `analisi` chiude l'utterance,
poi misura, poi decide: 1–3 s. Qui invece il testo parziale viene confrontato
appena arriva con una tabella di parole e l'evento parte subito (il parziale
compare a ~0,4–0,7 s dall'attacco della voce).

Tre scelte deliberate:

1. **Nessun modello, nessun lessico.** Il confronto è su stringhe normalizzate
   (minuscolo, senza accenti né punteggiatura): microsecondi, e nessuna
   dipendenza da spaCy. La modalità reattiva funziona anche se i lessici non
   sono stati scaricati.
2. **Una parola, più grafie.** Il riconoscimento in tempo reale sbaglia
   ("rabbia" → "robbia"), quindi ogni regola porta le sue varianti
   (rabbia, arrabbiato, incazzato) e può essere una frase intera.
3. **Una volta per frase.** Il parziale viene ri-decodificato molte volte al
   secondo e il testo riscritto: senza memoria, la stessa parola farebbe partire
   l'evento dieci volte. `retrigger` (con `cooldown_ms`) è l'eccezione
   esplicita, per i casi in cui la ripetizione è voluta.
"""

from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
from pathlib import Path

from .paths import write_text_atomic

log = logging.getLogger("voce.triggers")

SCHEMA_VERSION = 1
RULES_MAX = 60
WORDS_MAX = 12
NOTES_MAX = 8

_NON_WORD = re.compile(r"[^a-z0-9]+")


def normalise(text: str) -> str:
    """Minuscolo, senza accenti, senza punteggiatura: la forma che si confronta."""
    text = unicodedata.normalize("NFKD", (text or "").lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(_NON_WORD.sub(" ", text).split())


def tokens(text: str) -> list[str]:
    return normalise(text).split()


def _phrase_tokens(word: str) -> tuple[str, ...]:
    return tuple(tokens(word))


# ------------------------------------------------------------------- default
# Le stesse mappature del documento (mappatura_emozioni_midi.docx), sui canali
# delle scene: accordi a 4 note sul canale 3. Le varianti coprono il genere e
# gli errori tipici del riconoscimento in tempo reale.
DEFAULT_TRIGGERS: dict[str, tuple[tuple[int, ...], tuple[str, ...]]] = {
    "gioia": ((64, 68, 71, 75), ("gioia", "felice", "felicità", "contento", "contenta")),
    "tristezza": ((53, 56, 60, 63), ("tristezza", "triste", "piango", "piangere")),
    "rabbia": ((37, 44, 50, 53), ("rabbia", "arrabbiato", "arrabbiata", "incazzato")),
    "paura": ((47, 50, 53, 56), ("paura", "spaventato", "spaventata", "terrorizzato")),
    "fiducia": ((58, 62, 65, 72), ("fiducia", "fiducioso", "sicuro", "sicura")),
    "disgusto": ((51, 57, 58, 64), ("disgusto", "disgustato", "schifo", "ribrezzo")),
    "sorpresa": ((69, 73, 76, 80), ("sorpresa", "sorpreso", "stupito", "incredibile")),
    "attese": ((55, 60, 62, 65), ("attesa", "attese", "aspettando", "aspettare")),
}


def default_rules() -> list[dict]:
    return [
        {
            "id": name,
            "label": name,
            "words": list(words),
            "action": {
                "kind": "notes",
                "notes": list(notes),
                "channel": 3,
                "velocity": 100,
                "duration_ms": 900,
                "cc": 20,
                "value": 127,
            },
            "cooldown_ms": 600,
            "retrigger": False,
        }
        for name, (notes, words) in DEFAULT_TRIGGERS.items()
    ]


def default_config() -> dict:
    return {"version": SCHEMA_VERSION, "enabled": True, "rules": default_rules()}


# ------------------------------------------------------------------ sanare
def _clamp(value, lo, hi, default) -> int:
    try:
        number = round(float(value))
    except (TypeError, ValueError):
        return default
    return int(max(lo, min(hi, number)))


def _slug(text: str, fallback: str) -> str:
    slug = "-".join(tokens(text))[:40]
    return slug or fallback


def _sanitize_action(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    kind = "cc" if str(raw.get("kind")) == "cc" else "notes"
    notes: list[int] = []
    for item in raw.get("notes") or []:
        try:
            note = round(float(item))
        except (TypeError, ValueError):
            continue
        if 0 <= note <= 127 and note not in notes:
            notes.append(note)
        if len(notes) >= NOTES_MAX:
            break
    return {
        "kind": kind,
        "notes": notes,
        "channel": _clamp(raw.get("channel"), 1, 16, 1),
        "velocity": _clamp(raw.get("velocity"), 1, 127, 100),
        "duration_ms": _clamp(raw.get("duration_ms"), 20, 5000, 700),
        "cc": _clamp(raw.get("cc"), 0, 127, 20),
        "value": _clamp(raw.get("value"), 0, 127, 127),
    }


def _sanitize_rule(raw, index: int) -> dict | None:
    """Una regola senza parole non esiste: la si scarta invece di indovinare."""
    if not isinstance(raw, dict):
        return None
    words = raw.get("words")
    if isinstance(words, str):
        words = words.replace(";", ",").split(",")
    if not isinstance(words, (list, tuple)):
        return None
    clean: list[str] = []
    for item in words:
        text = " ".join(str(item or "").split())
        if text and _phrase_tokens(text) and text not in clean:
            clean.append(text[:60])
        if len(clean) >= WORDS_MAX:
            break
    if not clean:
        return None
    label = " ".join(str(raw.get("label") or clean[0]).split())[:40]
    action = _sanitize_action(raw.get("action"))
    if action["kind"] == "notes" and not action["notes"]:
        return None  # un accordo senza note non manda niente
    return {
        "id": _slug(str(raw.get("id") or label), f"regola{index + 1}"),
        "label": label or clean[0],
        "words": clean,
        "action": action,
        "cooldown_ms": _clamp(raw.get("cooldown_ms"), 0, 10000, 600),
        "retrigger": bool(raw.get("retrigger")),
    }


def sanitize(raw) -> dict:
    """Config dal browser o dal file: sempre una lista valida, mai un'eccezione."""
    raw = raw if isinstance(raw, dict) else {}
    incoming = raw.get("rules") if "rules" in raw else raw
    rules: list[dict] = []
    seen: set[str] = set()
    for index, item in enumerate(incoming if isinstance(incoming, list) else []):
        rule = _sanitize_rule(item, index)
        if rule is None:
            continue
        # due regole con lo stesso id si sovrascriverebbero nella GUI
        base, suffix = rule["id"], 2
        while rule["id"] in seen:
            rule["id"] = f"{base}{suffix}"
            suffix += 1
        seen.add(rule["id"])
        rules.append(rule)
        if len(rules) >= RULES_MAX:
            break
    return {
        "version": SCHEMA_VERSION,
        "enabled": bool(raw.get("enabled", True)),
        "rules": rules,
    }


# ------------------------------------------------------------------ motore
class Engine:
    """Regole compilate + memoria di cosa è già partito in questa frase."""

    def __init__(self, raw=None) -> None:
        self.set_rules(raw if raw is not None else default_config())

    def set_rules(self, raw) -> None:
        config = sanitize(raw)
        self.enabled: bool = config["enabled"]
        self.rules: list[dict] = config["rules"]
        self._compiled: list[tuple[dict, tuple[tuple[str, ...], ...]]] = [
            (rule, tuple(_phrase_tokens(w) for w in rule["words"] if _phrase_tokens(w)))
            for rule in self.rules
        ]
        self.reset()

    def snapshot(self) -> dict:
        return {"version": SCHEMA_VERSION, "enabled": self.enabled, "rules": self.rules}

    def reset(self) -> None:
        """Frase nuova: ogni regola torna disponibile."""
        # id -> (istante, indice dell'ultima occorrenza già usata)
        self._fired: dict[str, tuple[float, int]] = {}

    def feed(self, text: str, now: float | None = None) -> list[dict]:
        """Regole da far partire adesso, dato il testo corrente del parziale."""
        if not self.enabled or not text:
            return []
        now = time.monotonic() if now is None else now
        words = tokens(text)
        if not words:
            return []
        fired: list[dict] = []
        for rule, phrases in self._compiled:
            hit = _find_last(words, phrases)
            if hit is None:
                continue
            index, matched = hit
            previous = self._fired.get(rule["id"])
            if previous is not None:
                elapsed_ms = (now - previous[0]) * 1000.0
                # già partita in questa frase: solo `retrigger`, su una parola nuova
                if not rule["retrigger"]:
                    continue
                if index <= previous[1] or elapsed_ms < rule["cooldown_ms"]:
                    continue
            self._fired[rule["id"]] = (now, index)
            fired.append(
                {
                    "id": rule["id"],
                    "label": rule["label"],
                    "text": " ".join(matched),
                    "action": rule["action"],
                    "at": round(now, 3),
                }
            )
        return fired


def _find_last(words: list[str], phrases: tuple[tuple[str, ...], ...]) -> tuple[int, tuple[str, ...]] | None:
    """Ultima occorrenza (indice) tra tutte le varianti di una regola."""
    best: tuple[int, tuple[str, ...]] | None = None
    for phrase in phrases:
        size = len(phrase)
        if not size or size > len(words):
            continue
        for start in range(len(words) - size, -1, -1):
            if tuple(words[start : start + size]) == phrase:
                if best is None or start > best[0]:
                    best = (start, phrase)
                break
    return best


# ------------------------------------------------------------- persistenza
def load_triggers(path: Path | None) -> dict:
    """Regole parola → evento: dal file se c'è, altrimenti i default.

    Un file illeggibile non deve impedire di andare in scena: si torna ai
    default (le otto emozioni) e lo si scrive nel log.
    """
    if path is None or not path.exists():
        return default_config()
    try:
        raw = json.loads(path.read_text("utf-8"))
    except Exception as exc:
        log.warning("regole illeggibili (%s): uso i default", exc)
        return default_config()
    return raw if isinstance(raw, dict) else default_config()


def save_triggers(path: Path, config: dict) -> None:
    """Scrittura atomica delle regole (un crash non lascia un JSON a meta')."""
    payload = {"version": SCHEMA_VERSION, **config}
    try:
        write_text_atomic(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    except Exception as exc:
        log.warning("salvataggio regole fallito: %s", exc)
