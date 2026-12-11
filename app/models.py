"""Catalogo dei modelli whisper proposti dalla CLI e dalla GUI.

Un solo posto per l'elenco: `voce --list-models` e la tendina della GUI devono
dire la stessa cosa, cioe' quali modelli sono gia' a bordo (offline) e quali
invece verranno scaricati al primo uso.
"""

from __future__ import annotations

from .paths import bundled_whisper_models, whisper_model_dir

# nome, nota. ASCII puro: la stessa nota finisce anche nel LEGGIMI del bundle.
KNOWN: tuple[tuple[str, str], ...] = (
    ("tiny", "default, massima velocita' (italiano approssimativo)"),
    ("base", "poco piu' preciso, senza salto di qualita'"),
    ("small", "italiano accettabile, ~3x il tempo di tiny"),
    ("medium", "qualita' alta, lento su CPU (serve GPU per il tempo reale)"),
    ("large-v3-turbo", "quasi large, ~4x piu' veloce: la scelta con GPU"),
    ("large-v3", "massima qualita', solo GPU"),
)


def _bytes_on_disk(name: str) -> int | None:
    folder = whisper_model_dir(name)
    try:
        return sum(f.stat().st_size for f in folder.glob("*") if f.is_file()) or None
    except OSError:
        return None


def catalogue() -> list[dict]:
    """Modelli noti + quelli a bordo non previsti, con lo stato reale."""
    bundled = bundled_whisper_models()
    notes = dict(KNOWN)
    names = [name for name, _ in KNOWN]
    names += [name for name in bundled if name not in notes]
    out: list[dict] = []
    for name in names:
        on_board = name in bundled
        out.append(
            {
                "id": name,
                "note": notes.get(name, "incluso nel bundle"),
                "bundled": on_board,
                "bytes": _bytes_on_disk(name) if on_board else None,
            }
        )
    return out


def bundled() -> list[str]:
    return bundled_whisper_models()
