"""Esegue i test della logica pura della GUI con Node (se disponibile).

I test veri stanno in ``tests/js/logic.test.mjs``; qui c'è solo il ponte per
farli girare dentro pytest. Senza node (o senza npm) si salta, non si fallisce.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_frontend_logic_with_node() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node non disponibile: test della GUI saltati")
    result = subprocess.run(
        [node, "--test", str(ROOT / "tests" / "js" / "logic.test.mjs")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
