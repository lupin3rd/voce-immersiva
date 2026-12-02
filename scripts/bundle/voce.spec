# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec — bundle *onedir* di voce immersiva (Linux/Windows).

Perché onedir e non onefile: il bundle pesa centinaia di MB (spaCy, onnxruntime,
ctranslate2, modello whisper); ``onefile`` li riestrae in una cartella temporanea
a ogni avvio, con secondi di attesa e spazio doppio.

Perché è leggero: ``pathex`` mette gli stub in ``scripts/`` davanti ai pacchetti
installati, così l'analisi importa gli stub invece di torch (764 MB) e PyAV
(126 MB), che l'app non usa (ASR su array numpy, VAD su ONNX).
"""

from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_all,
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

SPEC_DIR = Path(SPECPATH).resolve()
ROOT = SPEC_DIR.parent.parent
STUB_TORCH = ROOT / "scripts" / "torch_stub"
STUB_AV = ROOT / "scripts" / "av_stub"

# ---------------------------------------------------------------- risorse fisse
datas = [
    (str(ROOT / "app" / "static"), "app/static"),
    (str(ROOT / "data" / "lexicons"), "data/lexicons"),
]
models = ROOT / "models"
if models.is_dir():
    datas.append((str(models), "models"))

binaries: list = []

# Import pigri (dentro funzioni): l'analisi statica non li vede.
hiddenimports = [
    "RealtimeSTT",
    "pyaudio",
    "faster_whisper",
    "spacy",
    "spacy.lang.it",
    "it_core_news_sm",
    "mido",
    "rtmidi",
    "onnxruntime",
    "onnxruntime.capi._pybind_state",
    "ctranslate2",
    "numpy",
    "uvicorn.logging",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.http.httptools_impl",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan.on",
]

# Pacchetti con codice nativo o dati che PyInstaller non deduce da solo.
# silero_vad è escluso da collect_all: dichiara torch come dipendenza e non deve
# essere importato durante la build. Serve solo il suo .onnx, che RealtimeSTT
# legge per nome file (find_spec non esegue il modulo).
for package in ("it_core_news_sm", "ctranslate2", "faster_whisper"):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

hiddenimports.append("silero_vad")

for package in ("RealtimeSTT", "uvicorn"):
    hiddenimports += collect_submodules(package)
# RealtimeSTT legge un wav di riscaldamento da RealtimeSTT/assets/.
datas += collect_data_files("RealtimeSTT")

# ONNX Runtime carica la sua libreria nativa a runtime.
binaries += collect_dynamic_libs("onnxruntime")
# Il modello VAD viaggia insieme al pacchetto silero_vad.
datas += collect_data_files("silero_vad", includes=["data/*.onnx"])

a = Analysis(  # noqa: F821 - fornito da PyInstaller
    [str(SPEC_DIR / "entry.py")],
    pathex=[str(ROOT), str(STUB_TORCH), str(STUB_AV)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    # torchaudio/torchvision non sono importati (RealtimeSTT usa solo ONNX);
    # transformers/datasets/pandas sarebbero peso morto.
    excludes=[
        "torchaudio",
        "torchvision",
        "transformers",
        "datasets",
        "matplotlib",
        "pandas",
        # uvicorn usa uvloop solo se c'è; con il loop asyncio si risparmiano 16 MB
        "uvloop",
        # zavorra stdlib che non serve a runtime
        "tkinter",
        "test",
        "idlelib",
        "lib2to3",
        "ensurepip",
        "pip",
        "pydoc_data",
        "pytest",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)  # noqa: F821

exe_cli = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="voce",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)

# Stesso programma senza finestra console: è quello che aprono i collegamenti
# di Windows (doppio clic -> GUI nel browser). Su Linux è equivalente a voce.
exe_gui = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="vocew",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)

coll = COLLECT(  # noqa: F821
    exe_cli,
    exe_gui,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="voce",
)
