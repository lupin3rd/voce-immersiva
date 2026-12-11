#!/usr/bin/env python3
"""Driver di build del bundle onedir, valido su Linux e Windows.

Fa quello che fanno a mano i due script di piattaforma:

1. crea ``.bundle-venv`` (separato da ``.venv``);
2. installa le dipendenze runtime **senza torch** (RealtimeSTT e silero-vad lo
   dichiarano, ma qui non serve: l'ASR è faster-whisper, il VAD è ONNX);
3. compila/installa PyAudio contro PortAudio (su Linux) o usa la wheel (Windows);
4. scarica lessici e modelli whisper (default: ``tiny`` e ``small``) dentro
   ``models/``;
5. esegue PyInstaller con gli stub (torch, PyAV) in ``PYTHONPATH``.

Su Linux va invocato tramite ``scripts/bundle/build.sh``, che prepara
PortAudio; su Windows si lancia direttamente.
"""

from __future__ import annotations

import argparse
import hashlib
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


def write_portable_files(dist: Path, models: tuple[str, ...] | list[str] = ("tiny", "small")) -> None:
    """Rende il bundle Windows una versione *portable* a doppio clic.

    - ``portable``: marcatore che sposta i dati in ``dati/`` accanto all'exe,
      invece di ``%LOCALAPPDATA%`` (vedi app/paths.py);
    - ``Avvia voce.bat``: avvia ``vocew.exe`` senza finestra console;
    - ``LEGGIMI.txt``: istruzioni in italiano.
    """
    launcher = (
        "@echo off\r\n"
        "rem voce immersiva - avvio senza finestra console (GUI nel browser)\r\n"
        'start "" "%~dp0vocew.exe" %*\r\n'
    )
    included = ", ".join(models) if models else "nessuno"
    readme = f"""voce immersiva - versione portable
==================================

1. Doppio clic su "Avvia voce.bat".
2. Il browser si apre su http://127.0.0.1:8848
   (se non si apre, copia l'indirizzo a mano).

Per chiudere: chiudi la scheda del browser e termina "vocew" dal
Gestione attivita (oppure usa voce.exe da riga di comando e premi q).

Dati e configurazione
---------------------
Questa e' una versione portable: instradamento OSC/MIDI e log stanno
nella cartella "dati" accanto a questo file, non in %LOCALAPPDATA%.
Puoi copiare tutta la cartella su un'altra macchina o su una chiavetta
senza perdere la configurazione.

Microfono / scheda audio
------------------------
Apri "audio - instradamento" in alto a destra e scegli l'ingresso.
Se attacchi una scheda USB dopo l'avvio, premi "aggiorna".

Modelli
-------
I modelli whisper inclusi sono: {included}. Funzionano senza rete.
  tiny   velocissimo, italiano approssimativo (default)
  small  piu' preciso, circa 3 volte piu' lento
Scegli il modello finale con: voce.exe --model small
L'anteprima mentre parli resta su tiny: voce.exe --model small --realtime-model tiny
Elenca quello che hai a bordo con: voce.exe --list-models
Modelli piu' grandi (medium, large-v3, large-v3-turbo) non sono inclusi:
si scaricano da Hugging Face al primo avvio con lo stesso --model.
"""
    (dist / "portable").write_text("", encoding="utf-8")
    (dist / "Avvia voce.bat").write_text(launcher, encoding="ascii", newline="")
    (dist / "LEGGIMI.txt").write_text(readme, encoding="ascii", newline="\r\n")


def package(dist: Path) -> Path:
    """Crea l'archivio da distribuire: zip su Windows, tar.xz su Linux."""
    base_name = ROOT / "dist" / ("voce-windows-x86_64" if IS_WIN else "voce-linux-x86_64")
    fmt = "zip" if IS_WIN else "xztar"
    archive = shutil.make_archive(str(base_name), fmt, root_dir=str(dist.parent), base_dir=dist.name)
    print(f"archivio: {archive}")
    return Path(archive)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build del bundle onedir di voce immersiva")
    parser.add_argument(
        "--zip",
        action="store_true",
        help="crea l'archivio portabile in dist/ (zip su Windows, tar.xz su Linux)",
    )
    parser.add_argument(
        "--refresh-data",
        action="store_true",
        help="riscarica lessici e modello whisper anche se già presenti",
    )
    parser.add_argument(
        "--no-model",
        action="store_true",
        help="non includere i modelli whisper (li scarica al primo avvio): bundle più piccolo",
    )
    parser.add_argument(
        "--models",
        default="tiny,small",
        metavar="LISTA",
        help=(
            "modelli whisper da includere, separati da virgola "
            "(default: tiny,small; ignorato con --no-model)"
        ),
    )
    return parser.parse_args(argv)


LEXICON_FILES = ("item_it.tsv", "anew_it.tsv", "subtlex_it.tsv.gz")


def fetch_models_names(spec: str) -> list[str]:
    """Stessa normalizzazione di fetch_models.parse_models (virgole e spazi)."""
    return [name.strip() for name in spec.split(",") if name.strip()]


def lexicons_present() -> bool:
    return all((ROOT / "data" / "lexicons" / name).is_file() for name in LEXICON_FILES)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    os.chdir(ROOT)
    env = os.environ.copy()

    python = ensure_venv()
    ensure_portaudio_env(env)
    install_deps(python, env)
    ensure_spacy_model(python, env)

    if lexicons_present() and not args.refresh_data:
        print("== lessici già presenti, salto il download")
    else:
        print("== lessici (ItEM, ANEW-It, SUBTLEX-IT)")
        run([str(python), "scripts/fetch_resources.py"], env=env)
    if args.no_model:
        shutil.rmtree(ROOT / "models", ignore_errors=True)
        print("== modelli whisper NON inclusi: verranno scaricati al primo avvio")
    else:
        print(f"== modelli whisper inclusi nel bundle: {args.models}")
        model_args = [
            str(python), "scripts/bundle/fetch_models.py", "--models", args.models,
        ]
        if args.refresh_data:
            model_args.append("--force")
        run(model_args, env=env)

    # Lo stub deve venire PRIMA di site-packages: l'hook di PyInstaller non deve
    # vedere il torch eventualmente installato nel venv.
    build_env = env.copy()
    stubs = os.pathsep.join(
        [str(ROOT / "scripts" / "torch_stub"), str(ROOT / "scripts" / "av_stub")]
    )
    build_env["PYTHONPATH"] = stubs + (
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

    dist = ROOT / "dist" / "voce"
    exe = dist / ("voce.exe" if IS_WIN else "voce")
    if not exe.exists():
        print("ERRORE: eseguibile non prodotto", file=sys.stderr)
        return 1

    if IS_WIN:
        models = () if args.no_model else tuple(fetch_models_names(args.models))
        write_portable_files(dist, models)
        print(f"portable: {dist / 'Avvia voce.bat'}")

    print(f"\nfatto: {exe}")
    if args.zip:
        archive = package(dist)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        sums = archive.parent / "SHA256SUMS.txt"
        sums.write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
        print(f"sha256: {digest}")
        print(f"checksum: {sums}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
