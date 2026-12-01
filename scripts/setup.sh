#!/usr/bin/env bash
# Installa tutto il necessario in un venv locale, senza root.
#
#   ./scripts/setup.sh
#
# Se portaudio19-dev e' gia' installato nel sistema (serve root), lo step
# ".portaudio" viene saltato automaticamente.
set -euo pipefail
cd "$(dirname "$0")/.."

PY=3.12
DEB_DIR=.portaudio

need() { command -v "$1" >/dev/null 2>&1 || { echo "manca '$1'"; exit 1; }; }
need uv
need dpkg-deb

# ---------------------------------------------------------------- portaudio
# PyAudio ha bisogno degli header e del .so di portaudio. Se non ci sono a
# livello di sistema, li estraiamo dal pacchetto .deb in una cartella locale.
if [ ! -f "$DEB_DIR/usr/include/portaudio.h" ]; then
  echo "== portaudio: estraggo gli header in $DEB_DIR"
  mkdir -p "$DEB_DIR/deb"
  ( cd "$DEB_DIR/deb" && apt-get download portaudio19-dev >/dev/null 2>&1 ) || {
    echo "apt-get download fallito: installa a mano portaudio19-dev (serve root)."; exit 1; }
  dpkg-deb -x "$DEB_DIR"/deb/*.deb "$DEB_DIR"
fi
mkdir -p "$DEB_DIR/lib"
ln -sf /usr/lib/x86_64-linux-gnu/libportaudio.so.2 "$DEB_DIR/lib/libportaudio.so"

export CPATH="$PWD/$DEB_DIR/usr/include"
export LIBRARY_PATH="$PWD/$DEB_DIR/lib"

# ------------------------------------------------------------------ python
echo "== python $PY + venv"
uv python install "$PY"
[ -d .venv ] || uv venv --python "$PY" .venv

echo "== torch CPU (CTranslate2 non lo usa, ma RealtimeSTT lo richiede)"
uv pip install --python .venv/bin/python torch torchaudio \
  --index-url https://download.pytorch.org/whl/cpu

echo "== dipendenze del progetto"
uv pip install --python .venv/bin/python -e ".[data,io]"

echo "== modello spaCy italiano (lemma + parte del discorso)"
.venv/bin/python -m spacy download it_core_news_sm

echo "== lessici (ItEM, ANEW-It, SUBTLEX-IT)"
.venv/bin/python scripts/fetch_resources.py

cat <<'EOF'

fatto.

  .venv/bin/voce --demo        # GUI con trascrizione simulata
  .venv/bin/voce               # microfono, modello tiny su CPU
  .venv/bin/voce --list-devices
EOF
