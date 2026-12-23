"""Impostazioni persistenti (device scelto e trim) nella cartella utente."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from .paths import user_data_dir, write_text_atomic

# trim, audio, modello e modalità arrivano da handler diversi: l'aggiornamento
# load-modify-write va serializzato, altrimenti due scritture si perdono
_LOCK = threading.Lock()


def settings_path() -> Path:
    override = os.environ.get("VOCE_SETTINGS")
    if override:
        return Path(override).expanduser()
    return user_data_dir() / "settings.json"


def load() -> dict:
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def update(**changes) -> dict:
    """Aggiorna e salva; un errore di scrittura non deve rompere l'app."""
    with _LOCK:
        data = load()
        data.update(changes)
        try:
            write_text_atomic(
                settings_path(), json.dumps(data, indent=2, ensure_ascii=False)
            )
        except OSError:
            pass
        return data
