"""Accordi per emozione e scene MIDI: dati, default e sanificazione.

Una ``notes`` e' la configurazione completa degli accordi: canale, velocity,
durata, comportamento e le note di ogni emozione. Le scene sono ``notes``
salvate con un nome. Qui non c'e' I/O: solo valori e regole di validazione.
"""

from __future__ import annotations

from .signals import EMOTIONS, _clamp, _num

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
