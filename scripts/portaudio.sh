#!/usr/bin/env bash
# Rende disponibili gli header di PortAudio senza root, per compilare PyAudio.
#
#   . scripts/portaudio.sh
#   portaudio_env "$PWD" || echo "portaudio non disponibile"
#
# Se /usr/include/portaudio.h esiste gia' non fa nulla. Altrimenti estrae il
# pacchetto .deb in .portaudio/ (come scripts/setup.sh) ed esporta CPATH e
# LIBRARY_PATH. Richiede apt-get/dpkg-deb (Debian/Ubuntu).
portaudio_env() {
  local root="${1:-.}"
  if [ -f /usr/include/portaudio.h ]; then
    return 0
  fi

  local dir="$root/.portaudio"
  if [ ! -f "$dir/usr/include/portaudio.h" ]; then
    echo "== portaudio: estraggo gli header in $dir"
    mkdir -p "$dir/deb"
    if ! ( cd "$dir/deb" && apt-get download portaudio19-dev >/dev/null 2>&1 ); then
      echo "portaudio: apt-get download fallito (serve portaudio19-dev)" >&2
      return 1
    fi
    dpkg-deb -x "$dir"/deb/*.deb "$dir" || return 1
  fi

  mkdir -p "$dir/lib"
  local so
  so=$(ls /usr/lib/*/libportaudio.so.2 2>/dev/null | head -1)
  if [ -z "$so" ]; then
    # il dev package non trascina la libreria runtime: la prendiamo a parte
    ( cd "$dir/deb" && apt-get download libportaudio2 >/dev/null 2>&1 ) || true
    dpkg-deb -x "$dir"/deb/*.deb "$dir" >/dev/null 2>&1 || true
    so=$(find "$dir" -name "libportaudio.so.2*" 2>/dev/null | head -1)
  fi
  if [ -n "$so" ]; then
    ln -sf "$so" "$dir/lib/libportaudio.so"
  fi

  export CPATH="$dir/usr/include${CPATH:+:$CPATH}"
  export LIBRARY_PATH="$dir/lib${LIBRARY_PATH:+:$LIBRARY_PATH}"
  return 0
}
