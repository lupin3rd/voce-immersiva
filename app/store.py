"""Persistenza JSON dei file di configurazione: lettura tollerante, scrittura atomica.

Un file illeggibile o corrotto non deve impedire di andare in scena: si logga
e si torna ``None`` (chi chiama usa i default). La scrittura passa da
``write_text_atomic`` (file temporaneo + ``os.replace``): un crash non lascia
un JSON a metà.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from .paths import write_text_atomic

log = logging.getLogger("voce.store")


def read_json(path: Path | None, what: str) -> dict | None:
    """Legge un oggetto JSON; ``None`` se manca, è illeggibile o non è un oggetto."""
    if path is None or not path.exists():
        return None
    try:
        raw = json.loads(path.read_text("utf-8"))
    except Exception as exc:
        log.warning("%s illeggibile (%s): uso i default", what, exc)
        return None
    if not isinstance(raw, dict):
        log.warning("%s non e' un oggetto JSON: uso i default", what)
        return None
    return raw


def write_json(path: Path | None, payload: dict, what: str) -> bool:
    """Scrive un oggetto JSON in modo atomico; ``False`` (con warning) se fallisce."""
    if path is None:
        return False
    try:
        write_text_atomic(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    except Exception as exc:
        log.warning("salvataggio %s fallito: %s", what, exc)
        return False
    return True
