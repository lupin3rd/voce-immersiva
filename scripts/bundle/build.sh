#!/usr/bin/env bash
# Build del bundle su Linux: prepara PortAudio (senza root) e delega a build.py.
#
#   ./scripts/bundle/build.sh
#
# Su Windows si lancia direttamente: python scripts/bundle/build.py
set -euo pipefail
cd "$(dirname "$0")/../.."

if [ "$(uname -s)" = "Linux" ]; then
  # shellcheck disable=SC1091
  . scripts/portaudio.sh
  portaudio_env "$PWD" || exit 1
fi

PY=${PYTHON:-python3}
command -v "$PY" >/dev/null 2>&1 || PY=python
exec "$PY" scripts/bundle/build.py "$@"
