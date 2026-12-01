"""Dove stanno i dati: bundle in sola lettura contro cartella utente scrivibile.

Nel repository i lessici stanno in ``data/lexicons`` accanto al pacchetto. In un
bundle congelato (Program Files su Windows, AppImage su Linux) quella cartella è
di sola lettura o non esiste: i lessici si leggono da lì, la configurazione
(instradamento OSC/MIDI) va scritta nella cartella dati dell'utente.

Override da ambiente (utili nei test e nelle installazioni "portable"):
  VOCE_LEXICONS  cartella dei lessici TSV
  VOCE_DATA      cartella dati scrivibile (default: platformdirs)
  VOCE_ROUTING   file di instradamento esplicito
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_NAME = "voce-immersiva"


def bundle_root() -> Path:
    """Radice delle risorse: ``_MEIPASS`` se congelato, altrimenti il progetto."""
    frozen = getattr(sys, "_MEIPASS", None)
    if frozen:
        return Path(frozen)
    return Path(__file__).resolve().parent.parent


def static_dir() -> Path:
    """File della GUI (sola lettura)."""
    return bundle_root() / "app" / "static"


def whisper_model_dir(name: str) -> Path:
    """Cartella di un modello whisper incluso nel bundle (se esiste)."""
    return bundle_root() / "models" / name


def user_data_dir() -> Path:
    """Cartella scrivibile per l'utente (creata se manca)."""
    override = os.environ.get("VOCE_DATA")
    if override:
        path = Path(override).expanduser()
    else:
        try:
            from platformdirs import user_data_dir as _platform_user_data_dir

            path = Path(_platform_user_data_dir(APP_NAME, appauthor=False))
        except Exception:  # platformdirs assente: ripiego portabile
            path = Path.home() / ".local" / "share" / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def lexicons_dir() -> Path:
    """Cartella dei lessici ItEM/ANEW/SUBTLEX (sola lettura)."""
    override = os.environ.get("VOCE_LEXICONS")
    if override:
        return Path(override).expanduser()
    return bundle_root() / "data" / "lexicons"


def _legacy_routing_path() -> Path:
    return bundle_root() / "data" / "routing.json"


def routing_path() -> Path:
    """File di instradamento scrivibile, con migrazione dal vecchio percorso."""
    override = os.environ.get("VOCE_ROUTING")
    if override:
        return Path(override).expanduser()

    target = user_data_dir() / "routing.json"
    legacy = _legacy_routing_path()
    if not target.exists() and legacy.exists():
        try:
            shutil.copy2(legacy, target)
        except OSError:
            pass  # bundle di sola lettura o permessi: si riparte dai default
    return target
