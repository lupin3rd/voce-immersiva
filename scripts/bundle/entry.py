"""Entry point dell'eseguibile congelato.

Tiene la stessa CLI dell'installazione normale: ``voce --demo``, ``--mic``, ecc.
``freeze_support()`` è la prima cosa dentro ``main()`` (vedi app/cli.py).

L'eseguibile "windowed" (Windows, ``vocew.exe``, console=False) non ha stdout né
stderr: senza un segnaposto, il primo ``print`` o il logging di uvicorn
esploderebbero su ``None``. Qui li dirottiamo su un file di log nella cartella
utente, così un avvio fallito resta diagnosticabile invece di sparire.
"""

from __future__ import annotations

import os
import sys


def _ensure_streams() -> None:
    if sys.stdout is not None and sys.stderr is not None:
        return
    stream = None
    try:
        from app.paths import user_data_dir

        stream = open(user_data_dir() / "voce.log", "a", buffering=1, encoding="utf-8")  # noqa: SIM115
    except Exception:
        stream = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


_ensure_streams()

from app.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
