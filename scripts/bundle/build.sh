#!/usr/bin/env bash
# Costruisce il bundle onedir (dist/voce) SENZA torch.
#
#   ./scripts/bundle/build.sh
#
# Crea un virtualenv dedicato (.bundle-venv) per non toccare .venv: la build
# deve partire da zero, altrimenti PyInstaller può raccogliere per errore il
# torch vero. Su Linux compila PyAudio una sola volta (header PortAudio
# estratti senza root da scripts/portaudio.sh).
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT=$PWD

PY=3.12
VENV=.bundle-venv
PYBIN="$VENV/bin/python"

need() { command -v "$1" >/dev/null 2>&1 || { echo "manca '$1'"; exit 1; }; }
need uv
need dpkg-deb

# ------------------------------------------------------------------ venv
echo "== virtualenv di build ($VENV)"
[ -d "$VENV" ] || uv venv --python "$PY" "$VENV"
uv pip install --python "$PYBIN" "pyinstaller>=6"

# -------------------------------------------------------------- portaudio
if [ "$(uname -s)" = "Linux" ]; then
  # shellcheck disable=SC1091
  . scripts/portaudio.sh
  portaudio_env "$ROOT" || exit 1
fi

# ---------------------------------------------------------------- deps
# RealtimeSTT e silero-vad dichiarano torch come dipendenza: --no-deps +
# elenco esplicito, così torch non entra mai nel bundle.
echo "== dipendenze runtime (senza torch)"
uv pip install --python "$PYBIN" --no-deps \
  "RealtimeSTT[faster-whisper,silero-onnx-cpu]==1.2.0"
uv pip install --python "$PYBIN" --no-deps "silero-vad[onnx-cpu]>=6.2.1"
uv pip install --python "$PYBIN" \
  "faster-whisper==1.2.1" \
  "onnxruntime>=1.16.1" \
  "packaging" \
  "webrtcvad-wheels==2.0.14" \
  "halo==0.0.31" \
  "colorama==0.4.6" \
  "scipy==1.17.1" \
  "websockets==16.0" \
  "websocket-client==1.9.0" \
  "soundfile==0.13.1" \
  "fastapi>=0.115" \
  "uvicorn[standard]>=0.30" \
  "spacy>=3.8" \
  "platformdirs>=4.0" \
  "mido>=1.3" \
  "python-rtmidi>=1.5" \
  "openpyxl>=3.1" \
  "huggingface_hub"

# PyAudio va compilato qui contro il PortAudio trovato: un wheel in cache
# costruito altrove può non dichiarare NEEDED libportaudio.so.2 e rompere
# l'audio nel bundle. --no-binary forza la compilazione dall'sdist.
echo "== PyAudio compilato contro PortAudio"
uv pip install --python "$PYBIN" --no-binary pyaudio --reinstall-package pyaudio \
  "PyAudio==0.2.14"

# --------------------------------------------------------- modello spaCy
if ! "$PYBIN" -c "import it_core_news_sm" 2>/dev/null; then
  echo "== modello spaCy it_core_news_sm"
  uv pip install --python "$PYBIN" \
    "https://github.com/explosion/spacy-models/releases/download/it_core_news_sm-3.8.0/it_core_news_sm-3.8.0-py3-none-any.whl"
fi

# ------------------------------------------------------- lessici e whisper
echo "== lessici (ItEM, ANEW-It, SUBTLEX-IT)"
"$PYBIN" scripts/fetch_resources.py
echo "== modello whisper tiny incluso nel bundle"
"$PYBIN" scripts/bundle/fetch_models.py

# ----------------------------------------------------------------- build
echo "== PyInstaller (torch ombreggiato dallo stub)"
rm -rf build dist
PYTHONPATH=scripts/torch_stub "$PYBIN" -m PyInstaller --clean --noconfirm scripts/bundle/voce.spec

echo
echo "fatto: $ROOT/dist/voce/voce"
du -sh "$ROOT/dist/voce"
