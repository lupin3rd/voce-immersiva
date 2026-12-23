"""Percorsi: bundle in sola lettura contro cartella utente scrivibile.

Sono le righe che, sbagliate, fanno funzionare l'app in sviluppo e fallire
dentro Program Files o un AppImage.
"""

from app import paths


def test_lexicons_dir_default_is_inside_bundle() -> None:
    assert paths.lexicons_dir() == paths.bundle_root() / "data" / "lexicons"


def test_lexicons_dir_honours_env(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("VOCE_LEXICONS", str(tmp_path))
    assert paths.lexicons_dir() == tmp_path


def test_user_data_dir_is_created_and_overridable(tmp_path, monkeypatch) -> None:
    target = tmp_path / "dati"
    monkeypatch.setenv("VOCE_DATA", str(target))
    assert paths.user_data_dir() == target
    assert target.is_dir()


def test_routing_path_is_writable_not_in_bundle(tmp_path, monkeypatch) -> None:
    data = tmp_path / "user"
    monkeypatch.setenv("VOCE_DATA", str(data))
    target = paths.routing_path()
    assert target == data / "routing.json"
    # non deve mai essere accanto al pacchetto (sola lettura nel bundle)
    assert paths.bundle_root() not in target.parents


def test_routing_path_honours_explicit_override(tmp_path, monkeypatch) -> None:
    explicit = tmp_path / "routing-custom.json"
    monkeypatch.setenv("VOCE_ROUTING", str(explicit))
    assert paths.routing_path() == explicit


def test_routing_path_migrates_legacy_file(tmp_path, monkeypatch) -> None:
    data = tmp_path / "user"
    monkeypatch.setenv("VOCE_DATA", str(data))
    legacy = tmp_path / "legacy.json"
    legacy.write_text('{"globals": {"send_partials": false}}', encoding="utf-8")
    monkeypatch.setattr(paths, "_legacy_routing_path", lambda: legacy)

    target = paths.routing_path()
    assert target.read_text(encoding="utf-8") == legacy.read_text(encoding="utf-8")


def test_routing_path_does_not_overwrite_existing(tmp_path, monkeypatch) -> None:
    data = tmp_path / "user"
    data.mkdir()
    monkeypatch.setenv("VOCE_DATA", str(data))
    target = data / "routing.json"
    target.write_text("nuovo", encoding="utf-8")
    legacy = tmp_path / "legacy.json"
    legacy.write_text("vecchio", encoding="utf-8")
    monkeypatch.setattr(paths, "_legacy_routing_path", lambda: legacy)

    assert paths.routing_path().read_text(encoding="utf-8") == "nuovo"


def test_main_calls_freeze_support_before_parsing(monkeypatch) -> None:
    """Senza freeze_support il bundle Windows rilancia il processo (spawn)."""
    import multiprocessing

    import pytest

    from app.cli import main

    called: list[bool] = []
    monkeypatch.setattr(multiprocessing, "freeze_support", lambda: called.append(True))
    with pytest.raises(SystemExit):
        main(["--help"])  # argparse esce prima di avviare qualsiasi cosa
    assert called == [True]


# --------------------------------------------------------------- portable
def test_portable_data_dir_none_without_marker(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(paths, "app_dir", lambda: tmp_path)
    monkeypatch.delenv("VOCE_PORTABLE", raising=False)
    assert paths.portable_data_dir() is None


def test_portable_marker_redirects_user_data(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(paths, "app_dir", lambda: tmp_path)
    monkeypatch.delenv("VOCE_DATA", raising=False)
    monkeypatch.delenv("VOCE_PORTABLE", raising=False)
    (tmp_path / paths.PORTABLE_MARKER).write_text("", encoding="utf-8")

    data = paths.user_data_dir()
    assert data == tmp_path / paths.PORTABLE_DATA
    assert data.is_dir()


def test_portable_env_is_enough(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(paths, "app_dir", lambda: tmp_path)
    monkeypatch.delenv("VOCE_DATA", raising=False)
    monkeypatch.setenv("VOCE_PORTABLE", "1")
    assert paths.user_data_dir() == tmp_path / paths.PORTABLE_DATA


def test_explicit_data_beats_portable(tmp_path, monkeypatch) -> None:
    explicit = tmp_path / "esplicito"
    monkeypatch.setattr(paths, "app_dir", lambda: tmp_path)
    monkeypatch.setenv("VOCE_PORTABLE", "1")
    monkeypatch.setenv("VOCE_DATA", str(explicit))
    assert paths.user_data_dir() == explicit


def test_write_text_atomic_leaves_no_temp_files(tmp_path) -> None:
    target = tmp_path / "config.json"
    paths.write_text_atomic(target, '{"a": 1}\n')
    assert target.read_text("utf-8") == '{"a": 1}\n'
    assert [p.name for p in tmp_path.iterdir()] == ["config.json"]
    # sovrascrive in modo atomico: il contenuto nuovo prende il posto del vecchio
    paths.write_text_atomic(target, '{"a": 2}\n')
    assert target.read_text("utf-8") == '{"a": 2}\n'
