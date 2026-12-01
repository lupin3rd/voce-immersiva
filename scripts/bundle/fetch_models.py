#!/usr/bin/env python3
"""Scarica il modello whisper ``tiny`` dentro ``models/tiny`` per il bundle.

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
OUT = ROOT / "models" / "tiny"
REPO = "Systran/faster-whisper-tiny"
PATTERNS = ["config.json", "model.bin", "tokenizer.json", "vocabulary.txt"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scarica il modello whisper tiny per il bundle")
    parser.add_argument("--force", action="store_true", help="riscarica anche se già presente")
    args = parser.parse_args(argv)

    if not args.force and all((OUT / name).is_file() for name in PATTERNS):
        print(f"== modello whisper tiny già presente in {OUT}, salto")
        return 0

    try:
        from huggingface_hub import snapshot_download
    except Exception as exc:
        print(f"huggingface_hub non disponibile: {exc}", file=sys.stderr)
        return 1

    OUT.mkdir(parents=True, exist_ok=True)
    print(f"== modello whisper tiny -> {OUT}")
    snapshot_download(REPO, local_dir=str(OUT), allow_patterns=PATTERNS)

    missing = [name for name in PATTERNS if not (OUT / name).is_file()]
    if missing:
        print(f"modello incompleto, mancano: {', '.join(missing)}", file=sys.stderr)
        return 1
    total = sum((OUT / name).stat().st_size for name in PATTERNS)
    print(f"   ok: {total / 1e6:.1f} MB in {len(PATTERNS)} file")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
