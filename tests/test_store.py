"""Persistenza JSON: lettura tollerante e scrittura atomica."""

from __future__ import annotations

import json
from pathlib import Path

from app import store


def test_read_json_returns_none_for_missing_file(tmp_path: Path) -> None:
    assert store.read_json(tmp_path / "manca.json", "prova") is None
    assert store.read_json(None, "prova") is None


def test_read_json_tolerates_broken_and_non_object_files(tmp_path: Path) -> None:
    broken = tmp_path / "rotto.json"
    broken.write_text("{ non e' json", encoding="utf-8")
    assert store.read_json(broken, "prova") is None
    array = tmp_path / "lista.json"
    array.write_text("[1, 2, 3]", encoding="utf-8")
    assert store.read_json(array, "prova") is None
    assert store.read_json(tmp_path, "prova") is None  # una cartella, non un file


def test_write_json_creates_folders_and_roundtrips(tmp_path: Path) -> None:
    target = tmp_path / "sub" / "config.json"
    payload = {"chiave": "valore à", "n": 3}
    assert store.write_json(target, payload, "prova") is True
    assert store.read_json(target, "prova") == payload
    assert json.loads(target.read_text("utf-8")) == payload
    assert [p.name for p in target.parent.iterdir()] == ["config.json"]


def test_write_json_returns_false_on_failure(tmp_path: Path) -> None:
    # un file dove servirebbe una cartella: fallisce senza sollevare
    blocker = tmp_path / "blocco"
    blocker.write_text("x", encoding="utf-8")
    assert store.write_json(blocker / "config.json", {"a": 1}, "prova") is False
    assert store.write_json(None, {"a": 1}, "prova") is False
