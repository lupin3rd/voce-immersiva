"""File del pacchetto portable Windows: launcher, marcatore, LEGGIMI.

Il build Windows non è eseguibile da Linux, ma questi file sono testo: si
possono verificare qui, compresi i fine linea CRLF (Notepad e cmd li vogliono).
"""

import importlib.util
from pathlib import Path

BUILD_PY = Path(__file__).resolve().parent.parent / "scripts" / "bundle" / "build.py"


def _load_build():
    spec = importlib.util.spec_from_file_location("voce_bundle_build", BUILD_PY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_write_portable_files(tmp_path: Path) -> None:
    build = _load_build()
    build.write_portable_files(tmp_path)

    assert (tmp_path / "portable").exists()
    assert (tmp_path / "portable").read_text(encoding="utf-8") == ""

    launcher = (tmp_path / "Avvia voce.bat").read_bytes()
    assert b"vocew.exe" in launcher
    assert b"\r\n" in launcher

    readme = (tmp_path / "LEGGIMI.txt").read_bytes()
    assert b"\r\n" in readme
    text = readme.decode("ascii")
    assert "portable" in text.lower()
    assert "dati" in text
    # niente caratteri non-ASCII: su console Windows vecchie si rompono
    readme.decode("ascii")


def test_launcher_starts_windowed_exe_from_its_folder(tmp_path: Path) -> None:
    build = _load_build()
    build.write_portable_files(tmp_path)
    launcher = (tmp_path / "Avvia voce.bat").read_text(encoding="ascii")
    assert "%~dp0vocew.exe" in launcher
    assert launcher.lstrip().startswith("@echo off")


def test_readme_lists_the_models_actually_included(tmp_path: Path) -> None:
    build = _load_build()
    build.write_portable_files(tmp_path, ("tiny", "small"))

    text = (tmp_path / "LEGGIMI.txt").read_bytes().decode("ascii")
    assert "tiny, small" in text
    assert "--model small" in text
    assert "--list-models" in text
    assert "3 volte piu' lento" in text


def test_default_models_are_tiny_and_small() -> None:
    build = _load_build()
    assert build.parse_args([]).models == "tiny,small"
    assert build.fetch_models_names("tiny, small ,") == ["tiny", "small"]


def test_bundle_dependencies_cover_pyproject() -> None:
    """Il bundle installa le dipendenze a mano: non deve restare indietro."""
    import re
    import tomllib

    root = BUILD_PY.parents[2]
    project = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]
    build = _load_build()

    def name_of(spec: str) -> str:
        return re.split(r"[<>=!\[;\s]", spec, maxsplit=1)[0].strip().lower()

    declared = {name_of(spec) for spec in project["dependencies"]}
    # `dev` (pytest) non fa parte del bundle
    for extra_name, extra in project.get("optional-dependencies", {}).items():
        if extra_name == "dev":
            continue
        declared |= {name_of(spec) for spec in extra}
    bundled = {name_of(spec) for spec in build.COMMON_DEPS}
    # installate a parte: RealtimeSTT con --no-deps, PyAudio compilata a mano
    explicit = {"realtimestt", "pyaudio"}

    missing = declared - bundled - explicit
    assert not missing, f"dipendenze mancanti da scripts/bundle/build.py: {sorted(missing)}"
