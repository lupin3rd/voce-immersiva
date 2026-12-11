"""CLI: versione stampabile (utile per supporto e per il bundle congelato)."""

import pytest

from app import __version__
from app.cli import main


def test_version_flag(capsys) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert __version__ in out


def test_mode_flag_is_accepted(capsys) -> None:
    """`--mode reattivo` esiste e non richiede un microfono per essere letto."""
    assert main(["--mode", "reattivo", "--list-models"]) == 0
    out = capsys.readouterr().out
    assert "modello finale" in out


def test_mode_flag_rejects_unknown_values() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--mode", "teatro"])
    assert exc.value.code == 2
