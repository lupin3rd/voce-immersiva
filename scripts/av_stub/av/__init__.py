"""Stub di PyAV per il bundle: faster-whisper lo importa ma non lo usa.

``faster_whisper/audio.py`` fa ``import av`` in testa e usa PyAV solo in
``decode_audio()``, chiamata **solo** quando si passa un percorso/bytes invece
di un array numpy. ``voce`` passa sempre array numpy (``WhisperExecutor``), quindi
PyAV non viene mai eseguito.

Includerlo costava ~126 MB di FFmpeg (``av`` + ``av.libs``). Se qualcuno prova a
decodificare un file, l'errore lo dice chiaramente invece di fallire in modo
criptico.
"""

from __future__ import annotations

__version__ = "0.0.0+voce-stub"


def __getattr__(name: str):
    raise RuntimeError(
        "PyAV non è incluso nel bundle: passa un array numpy a WhisperModel, "
        "non un percorso di file audio."
    )
