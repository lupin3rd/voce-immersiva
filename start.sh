#!/usr/bin/env bash
# Avvia voce immersiva dal repository, con il Python del venv locale.
#
#   ./start.sh                  # microfono, modello e impostazioni salvate
#   ./start.sh --demo           # GUI con trascrizione simulata (nessun mic)
#   ./start.sh --model small    # qualsiasi argomento va a `voce`:
#                               #   ./start.sh --help per la lista completa
#
# Primo avvio su una macchina nuova: ./scripts/setup.sh
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

VENV=".venv"
VOICE="$VENV/bin/voce"
DEFAULT_PORT=8848

die() { printf '\033[1;31m%s\033[0m\n' "$*" >&2; exit 1; }
info() { printf '\033[1;34m%s\033[0m\n' "$*"; }

# ------------------------------------------------------------------ controlli
[ -d "$VENV" ] || die "manca $VENV — esegui: ./scripts/setup.sh"
[ -x "$VOICE" ] || die "manca $VOICE — esegui: uv pip install -e \".[data,io]\" (poi ./scripts/setup.sh)"

# porta: --port N se presente, altrimenti il default dell'app
PORT="$DEFAULT_PORT"
prev=""
INFORMATIVO=0
for arg in "$@"; do
  case "$arg" in
    --port=*) PORT="${arg#--port=}" ;;
    --version|--help|-h|--list-models|--list-devices) INFORMATIVO=1 ;;
  esac
  [ "$prev" = "--port" ] && PORT="$arg"
  prev="$arg"
done

# una sola istanza per porta: uvicorn fallirebbe con un errore poco leggibile
# (i comandi che stampano ed escono non aprono il server, quindi non li blocchiamo)
if [ "$INFORMATIVO" = 0 ] && command -v ss >/dev/null 2>&1 && ss -ltn 2>/dev/null | grep -q ":$PORT "; then
  info "porta $PORT gia' occupata: probabilmente l'app e' gia' aperta su http://127.0.0.1:$PORT"
  die "chiudi l'altra istanza, oppure avvia con: ./start.sh --port 8849"
fi

# ---------------------------------------------------------------- avvio
exec "$VOICE" "$@"
