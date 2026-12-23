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

import contextlib
import os
import shutil
import sys
import tempfile
from pathlib import Path

APP_NAME = "voce-immersiva"


def bundle_root() -> Path:
    """Radice delle risorse: ``_MEIPASS`` se congelato, altrimenti il progetto."""
    frozen = getattr(sys, "_MEIPASS", None)
    if frozen:
        return Path(frozen)
    return Path(__file__).resolve().parent.parent


def app_dir() -> Path:
    """Cartella dell'eseguibile (nei bundle) o del progetto (in sviluppo)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return bundle_root()


PORTABLE_MARKER = "portable"
PORTABLE_DATA = "dati"


def portable_data_dir() -> Path | None:
    """Cartella dati accanto all'eseguibile, se il bundle è in modalità portable.

    Basta un file vuoto chiamato ``portable`` accanto a ``voce.exe``/``vocew.exe``
    (o ``VOCE_PORTABLE=1``): instradamento e log finiscono in ``dati/`` e la
    cartella si può spostare su una chiavetta senza perdere la configurazione.
    """
    base = app_dir()
    if (base / PORTABLE_MARKER).exists() or os.environ.get("VOCE_PORTABLE") == "1":
        return base / PORTABLE_DATA
    return None


def static_dir() -> Path:
    """File della GUI (sola lettura)."""
    return bundle_root() / "app" / "static"


def whisper_models_dir() -> Path:
    """Cartella dei modelli whisper inclusi nel bundle (può non esistere)."""
    return bundle_root() / "models"


def whisper_model_dir(name: str) -> Path:
    """Cartella di un modello whisper incluso nel bundle (se esiste)."""
    return whisper_models_dir() / name


def bundled_whisper_models() -> list[str]:
    """Nomi dei modelli whisper già a bordo, in ordine alfabetico.

    Un modello conta solo se la cartella contiene ``model.bin``: una cartella a
    metà (download interrotto) non deve sembrare utilizzabile offline.
    """
    base = whisper_models_dir()
    if not base.is_dir():
        return []
    return sorted(
        child.name for child in base.iterdir() if (child / "model.bin").is_file()
    )


def user_data_dir() -> Path:
    """Cartella scrivibile per l'utente (creata se manca).

    Ordine: ``VOCE_DATA`` > modalità portable (accanto all'eseguibile) >
    cartella standard del sistema (``platformdirs``).
    """
    override = os.environ.get("VOCE_DATA")
    if override:
        path = Path(override).expanduser()
    else:
        path = portable_data_dir()
        if path is None:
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


def scenes_path() -> Path:
    """Scene (preset degli accordi) accanto al routing, nella cartella dati."""
    override = os.environ.get("VOCE_SCENES")
    if override:
        return Path(override).expanduser()
    return user_data_dir() / "scenes.json"


def triggers_path() -> Path:
    """Regole parola → evento della modalità reattiva."""
    override = os.environ.get("VOCE_TRIGGERS")
    if override:
        return Path(override).expanduser()
    return user_data_dir() / "triggers.json"


def write_text_atomic(path: Path, text: str, encoding: str = "utf-8") -> None:
    """Scrittura atomica: file temporaneo nella stessa cartella + os.replace.

    Un crash o una scrittura concorrente non devono lasciare un JSON a metà
    (la configurazione si perderebbe al riavvio).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding=encoding) as fh:
            fh.write(text)
        os.replace(tmp_name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise
