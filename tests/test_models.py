"""Scelta del modello whisper: cosa è a bordo, cosa si scarica, cosa si annuncia.

Il caso che conta: ``--model small`` deve funzionare offline quando la cartella
è nel bundle, e dire chiaramente quando invece scaricherà da Hugging Face.
"""

import importlib.util
from pathlib import Path

import pytest

from app import paths
from app.cli import list_models
from app.pipeline import _resolve_model

ROOT = Path(__file__).resolve().parent.parent
FETCH_MODELS = ROOT / "scripts" / "bundle" / "fetch_models.py"


def _load_fetch_models():
    spec = importlib.util.spec_from_file_location("voce_fetch_models", FETCH_MODELS)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fake_bundle(tmp_path: Path, monkeypatch, names: list[str]) -> Path:
    """Un bundle finto con i modelli indicati già completi."""
    for name in names:
        folder = tmp_path / "models" / name
        folder.mkdir(parents=True)
        (folder / "model.bin").write_bytes(b"x")
        (folder / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(paths, "bundle_root", lambda: tmp_path)
    return tmp_path


def test_bundled_models_are_sorted_and_skip_incomplete_folders(tmp_path, monkeypatch) -> None:
    root = _fake_bundle(tmp_path, monkeypatch, ["tiny", "small"])
    (root / "models" / "medium").mkdir()  # download interrotto: niente model.bin
    assert paths.bundled_whisper_models() == ["small", "tiny"]


def test_bundled_models_empty_without_models_dir(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(paths, "bundle_root", lambda: tmp_path)
    assert paths.bundled_whisper_models() == []


def test_resolve_model_prefers_the_bundled_folder(tmp_path, monkeypatch) -> None:
    root = _fake_bundle(tmp_path, monkeypatch, ["tiny", "small"])
    assert _resolve_model("small") == str(root / "models" / "small")


def test_resolve_model_keeps_the_name_when_not_bundled(tmp_path, monkeypatch) -> None:
    _fake_bundle(tmp_path, monkeypatch, ["tiny"])
    assert _resolve_model("small") == "small"


def test_parse_models_defaults_to_tiny_and_small() -> None:
    fetch = _load_fetch_models()
    assert fetch.parse_models(None) == ["tiny", "small"]
    assert fetch.parse_models("") == ["tiny", "small"]


def test_parse_models_accepts_csv_without_duplicates() -> None:
    fetch = _load_fetch_models()
    assert fetch.parse_models(" tiny , small ,tiny ") == ["tiny", "small"]


def test_parse_models_rejects_empty_list() -> None:
    fetch = _load_fetch_models()
    with pytest.raises(ValueError):
        fetch.parse_models(" , ")


def test_repo_for_uses_the_faster_whisper_table() -> None:
    fetch = _load_fetch_models()
    assert fetch.repo_for("small") == "Systran/faster-whisper-small"
    assert fetch.repo_for("tiny") == "Systran/faster-whisper-tiny"
    assert fetch.repo_for("large-v3-turbo").endswith("faster-whisper-large-v3-turbo")
    # nome sconosciuto: ricade sulla convenzione Systran, senza crashare
    assert fetch.repo_for("mio-modello") == "Systran/faster-whisper-mio-modello"


def test_is_complete_requires_every_pattern(tmp_path, monkeypatch) -> None:
    fetch = _load_fetch_models()
    monkeypatch.setattr(fetch, "MODELS_DIR", tmp_path / "models")
    folder = tmp_path / "models" / "small"
    folder.mkdir(parents=True)
    (folder / "model.bin").write_bytes(b"x")
    assert fetch.is_complete(folder) is False
    for pattern in fetch.PATTERNS:
        (folder / pattern).write_bytes(b"x")
    assert fetch.is_complete(folder) is True


def test_list_models_says_what_is_on_board(tmp_path, monkeypatch, capsys) -> None:
    _fake_bundle(tmp_path, monkeypatch, ["tiny", "small"])

    assert list_models("small", "tiny") == 0
    out = capsys.readouterr().out
    assert "a bordo" in out
    assert "small, tiny" in out

    rows = {line.split()[0]: line for line in out.splitlines() if line[:1].isalpha()}
    assert "si'" in rows["tiny"]
    assert "si'" in rows["small"]
    assert "da scaricare" in rows["medium"]
    assert "--model small" in out
