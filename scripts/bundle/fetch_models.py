#!/usr/bin/env python3
"""Scarica i modelli whisper inclusi nel bundle dentro ``models/<nome>``.

Default: ``tiny`` (velocità massima) e ``small`` (qualità, ~3x più lento), così
``voce --model small`` funziona dal primo avvio senza rete. Altri nomi si
possono aggiungere con ``--models tiny,small,large-v3-turbo``.

``snapshot_download`` con ``local_dir`` scrive file reali (non symlink come la
cache Hugging Face normale): servono per impacchettarli su Windows, dove i
symlink non esistono. A runtime ``pipeline._resolve_model`` usa questa cartella
se c'è, così il primo avvio è offline.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
MODELS_DIR = ROOT / "models"
PATTERNS = ["config.json", "model.bin", "tokenizer.json", "vocabulary.txt"]

# I due pesi che vale la pena avere sempre a bordo: tiny per l'anteprima,
# small perché è il primo modello il cui italiano si può mostrare a un attore.
DEFAULT_MODELS = ("tiny", "small")

# Ripiego se faster-whisper non è importabile (es. si lancia lo script a mano).
_FALLBACK_REPOS = {
    "tiny": "Systran/faster-whisper-tiny",
    "tiny.en": "Systran/faster-whisper-tiny.en",
    "base": "Systran/faster-whisper-base",
    "base.en": "Systran/faster-whisper-base.en",
    "small": "Systran/faster-whisper-small",
    "small.en": "Systran/faster-whisper-small.en",
    "medium": "Systran/faster-whisper-medium",
    "medium.en": "Systran/faster-whisper-medium.en",
    "large-v1": "Systran/faster-whisper-large-v1",
    "large-v2": "Systran/faster-whisper-large-v2",
    "large-v3": "Systran/faster-whisper-large-v3",
    "large": "Systran/faster-whisper-large-v3",
    "distil-large-v2": "Systran/faster-distil-whisper-large-v2",
    "distil-medium.en": "Systran/faster-distil-whisper-medium.en",
    "distil-small.en": "Systran/faster-distil-whisper-small.en",
    "distil-large-v3": "Systran/faster-distil-whisper-large-v3",
    "distil-large-v3.5": "distil-whisper/distil-large-v3.5-ct2",
    "large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
    "turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
}


def parse_models(value: str | None) -> list[str]:
    """``"tiny, small"`` -> ``["tiny", "small"]``; vuoto -> default del bundle."""
    if value is None or not value.strip():
        return list(DEFAULT_MODELS)
    names: list[str] = []
    for raw in value.split(","):
        name = raw.strip()
        if name and name not in names:
            names.append(name)
    if not names:
        raise ValueError("nessun modello indicato in --models")
    return names


def model_dir(name: str) -> Path:
    return MODELS_DIR / name


def repo_for(name: str) -> str:
    """Repository Hugging Face di un nome faster-whisper."""
    try:
        from faster_whisper.utils import _MODELS

        if name in _MODELS:
            return _MODELS[name]
    except Exception:  # faster-whisper assente: si usa la tabella locale
        pass
    return _FALLBACK_REPOS.get(name, f"Systran/faster-whisper-{name}")


def is_complete(path: Path) -> bool:
    return all((path / name).is_file() for name in PATTERNS)


def fetch(name: str, force: bool = False) -> bool:
    """Scarica un modello. ``False`` se è incompleto (e lo dice perché)."""
    out = model_dir(name)
    if not force and is_complete(out):
        print(f"== modello whisper {name} già presente in {out}, salto")
        return True

    try:
        from huggingface_hub import snapshot_download
    except Exception as exc:
        print(f"huggingface_hub non disponibile: {exc}", file=sys.stderr)
        return False

    repo = repo_for(name)
    out.mkdir(parents=True, exist_ok=True)
    print(f"== modello whisper {name} ({repo}) -> {out}")
    try:
        snapshot_download(repo, local_dir=str(out), allow_patterns=PATTERNS)
    except Exception as exc:
        print(f"download di {name} fallito: {type(exc).__name__}: {exc}", file=sys.stderr)
        return False

    missing = [pattern for pattern in PATTERNS if not (out / pattern).is_file()]
    if missing:
        print(f"modello {name} incompleto, mancano: {', '.join(missing)}", file=sys.stderr)
        return False
    total = sum((out / pattern).stat().st_size for pattern in PATTERNS)
    print(f"   ok: {total / 1e6:.1f} MB in {len(PATTERNS)} file")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Scarica i modelli whisper del bundle (default: tiny,small)"
    )
    parser.add_argument(
        "--models",
        default=",".join(DEFAULT_MODELS),
        metavar="LISTA",
        help=f"nomi separati da virgola (default: {','.join(DEFAULT_MODELS)})",
    )
    parser.add_argument("--force", action="store_true", help="riscarica anche se già presente")
    args = parser.parse_args(argv)

    try:
        names = parse_models(args.models)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    failures = [name for name in names if not fetch(name, force=args.force)]
    if failures:
        print(f"modelli non scaricati: {', '.join(failures)}", file=sys.stderr)
        return 1
    print(f"   modelli pronti in {MODELS_DIR}: {', '.join(names)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
