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

eed() { command -v "$1" >/dev/null 2>&1 || { echo "manca '$1'"; exit 1; }; }
need uv

# ---------------------------------------------------------------- portaudio
# PyAudio ha bisogno degli header e del .so di portaudio. Se non ci sono a
# livello di sistema, li estraiamo dal pacchetto .deb in una cartella locale.
# shellcheck disable=SC1091
. scripts/portaudio.sh
portaudio_env "$PWD" || exit 1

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
