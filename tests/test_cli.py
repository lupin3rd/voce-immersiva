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
