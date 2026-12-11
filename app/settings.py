"""Impostazioni persistenti (device scelto e trim) nella cartella utente."""

from __future__ import annotations

import json
import os
from pathlib import Path

from .paths import user_data_dir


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
    data = load()
    data.update(changes)
    try:
        settings_path().write_text(
            json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    except OSError:
        pass
    return data
