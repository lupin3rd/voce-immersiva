#!/usr/bin/env python3
"""Driver di build del bundle onedir, valido su Linux e Windows.

Fa quello che fanno a mano i due script di piattaforma:

1. crea ``.bundle-venv`` (separato da ``.venv``);
2. installa le dipendenze runtime **senza torch** (RealtimeSTT e silero-vad lo
   dichiarano, ma qui non serve: l'ASR è faster-whisper, il VAD è ONNX);
3. compila/installa PyAudio contro PortAudio (su Linux) o usa la wheel (Windows);
4. scarica lessici e modello whisper ``tiny`` dentro ``models/``;
5. esegue PyInstaller con lo stub di torch in ``PYTHONPATH``.

Su Linux va invocato tramite ``scripts/bundle/build.sh``, che prepara
PortAudio; su Windows si lancia direttamente.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
VENV = ROOT / ".bundle-venv"
IS_WIN = os.name == "nt"

SPACY_MODEL = (
    "https://github.com/explosion/spacy-models/releases/download/"
    "it_core_news_sm-3.8.0/it_core_news_sm-3.8.0-py3-none-any.whl"
)

# Dipendenze di RealtimeSTT e silero-vad, elencate a mano perché entrambe
# tirano dentro torch con le loro dipendenze normali.
COMMON_DEPS = [
    "faster-whisper==1.2.1",
    "onnxruntime>=1.16.1",
    "packaging",
    "webrtcvad-wheels==2.0.14",
    "halo==0.0.31",
    "colorama==0.4.6",
    "scipy==1.17.1",
    "websockets==16.0",
    "websocket-client==1.9.0",
    "soundfile==0.13.1",
    "fastapi>=0.115",
    "uvicorn[standard]>=0.30",
    "spacy>=3.8",
    "platformdirs>=4.0",
    "mido>=1.3",
    "python-rtmidi>=1.5",
    "openpyxl>=3.1",
    "huggingface_hub",
]


def venv_python() -> Path:
    return VENV / ("Scripts/python.exe" if IS_WIN else "bin/python")


def run(cmd: list[str], *, env: dict[str, str] | None = None) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True, cwd=ROOT, env=env)


def uv(*args: str, env: dict[str, str] | None = None) -> None:
    run(["uv", *args], env=env)


def ensure_venv() -> Path:
    python = venv_python()
    if not python.exists():
        print(f"== virtualenv di build ({VENV.name})")
        uv("venv", "--python", "3.12", str(VENV))
    if not python.exists():  # uv può aver scelto un nome diverso
        raise SystemExit(f"python del venv non trovato: {python}")
    return python


def ensure_portaudio_env(env: dict[str, str]) -> None:
    """Su Linux PyAudio va compilato: header e lib devono essere trovabili."""
    if IS_WIN:
        return
    if Path("/usr/include/portaudio.h").exists():
        return
    local = ROOT / ".portaudio"
    inc = local / "usr" / "include"
    lib = local / "lib"
    if (inc / "portaudio.h").exists():
        env.setdefault("CPATH", str(inc))
        env.setdefault("LIBRARY_PATH", str(lib))
        return
    raise SystemExit(
        "PortAudio non trovato: esegui scripts/bundle/build.sh "
        "(estrae header e lib senza root) oppure installa portaudio19-dev."
    )


def install_deps(python: Path, env: dict[str, str]) -> None:
    uv("pip", "install", "--python", str(python), "pyinstaller>=6", env=env)

    print("== dipendenze runtime (senza torch)")
    uv(
        "pip", "install", "--python", str(python), "--no-deps",
        "RealtimeSTT[faster-whisper,silero-onnx-cpu]==1.2.0",
        env=env,
    )
    uv(
        "pip", "install", "--python", str(python), "--no-deps",
        "silero-vad[onnx-cpu]>=6.2.1",
        env=env,
    )
    uv("pip", "install", "--python", str(python), *COMMON_DEPS, env=env)

    # PyAudio: su Windows c'è la wheel; su Linux va compilato dall'sdist contro
    # il PortAudio trovato (un wheel in cache altrove può non dichiarare
    # NEEDED libportaudio.so.2 e rompere l'audio nel bundle).
    if IS_WIN:
        uv("pip", "install", "--python", str(python), "PyAudio==0.2.14", env=env)
    else:
        uv(
            "pip", "install", "--python", str(python),
            "--no-binary", "pyaudio", "--reinstall-package", "pyaudio",
            "PyAudio==0.2.14",
            env=env,
        )


def ensure_spacy_model(python: Path, env: dict[str, str]) -> None:
    probe = subprocess.run(
        [str(python), "-c", "import it_core_news_sm"], check=False, cwd=ROOT, capture_output=True
    )
    if probe.returncode == 0:
        return
    print("== modello spaCy it_core_news_sm")
    uv("pip", "install", "--python", str(python), SPACY_MODEL, env=env)


def main() -> int:
    os.chdir(ROOT)
    env = os.environ.copy()

    python = ensure_venv()
    ensure_portaudio_env(env)
    install_deps(python, env)
    ensure_spacy_model(python, env)

    print("== lessici (ItEM, ANEW-It, SUBTLEX-IT)")
    run([str(python), "scripts/fetch_resources.py"], env=env)
    print("== modello whisper tiny incluso nel bundle")
    run([str(python), "scripts/bundle/fetch_models.py"], env=env)

    # Lo stub deve venire PRIMA di site-packages: l'hook di PyInstaller non deve
    # vedere il torch eventualmente installato nel venv.
    build_env = env.copy()
    stub = str(ROOT / "scripts" / "torch_stub")
    build_env["PYTHONPATH"] = stub + (
        os.pathsep + build_env["PYTHONPATH"] if build_env.get("PYTHONPATH") else ""
    )

    print("== PyInstaller (torch ombreggiato dallo stub)")
    for path in (ROOT / "build", ROOT / "dist"):
        shutil.rmtree(path, ignore_errors=True)
    run(
        [
            str(python), "-m", "PyInstaller", "--clean", "--noconfirm",
            "scripts/bundle/voce.spec",
        ],
        env=build_env,
    )

    exe = ROOT / "dist" / "voce" / ("voce.exe" if IS_WIN else "voce")
    print(f"\nfatto: {exe}")
    if not exe.exists():
        print("ERRORE: eseguibile non prodotto", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
