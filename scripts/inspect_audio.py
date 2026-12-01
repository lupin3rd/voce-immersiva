#!/usr/bin/env python3
"""Ascolta un file audio e stampa esattamente quello che vede il sistema.

Serve a capire *perché* una frase è stata scartata, senza tirare a indovinare
davanti al microfono:

    .venv/bin/python scripts/inspect_audio.py prova.wav
    .venv/bin/python scripts/inspect_audio.py prova.wav --model small --gate loose

Accetta qualunque wav leggibile da soundfile/librosa (mono o stereo, 8-48 kHz):
mixa, ricampiona a 16 kHz e passa il buffer allo stesso executor usato in live.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.asr import GATE_PRESETS, GateConfig, WhisperExecutor, judge, unknown_ratio
from app.lexicons import Lexicon


def load_wav(path: str) -> np.ndarray:
    data, rate = sf.read(path, dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    if rate != 16000:
        mono = resample_poly(mono, 16000, rate).astype(np.float32)
    return mono


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("audio", help="file wav")
    parser.add_argument("--model", default="tiny")
    parser.add_argument("--language", default="it")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--compute-type", default="int8")
    parser.add_argument("--gate", default="normal", help="normal | strict | loose")
    parser.add_argument("--no-gate", action="store_true")
    args = parser.parse_args()

    audio = load_wav(args.audio)
    print(f"file   {args.audio}  ({len(audio) / 16000:.2f} s, 16 kHz)")

    executor = WhisperExecutor(
        model=args.model,
        device=args.device,
        compute_type=args.compute_type,
        language=args.language,
    )
    result = executor.transcribe(audio, language=args.language)
    meta = result.metadata

    lexicon = Lexicon().load()
    gate = GateConfig(**GATE_PRESETS.get(args.gate, {}))
    if args.no_gate:
        gate = GateConfig(enabled=False)
    unknown = unknown_ratio(result.text, lexicon, gate.unknown_zipf)
    ok, reason = judge(result.text, meta, gate, unknown)

    print(f"testo  {result.text or '(vuoto)'}")
    print(
        "metri  "
        f"lp {meta['avg_logprob']} · p_ns {meta['no_speech_prob']} · "
        f"cr {meta['compression_ratio']} · rms {meta['rms']} · voc {unknown}"
    )
    print(f"gate   {'PASSA' if ok else 'SCARTA'}  {reason or ''}  (preset: {args.gate})")

    words = meta.get("words") or []
    if words:
        print("parole")
        for word in words:
            print(
                f"  {word['start']:5.2f}-{word['end']:5.2f}s  p={word['p']:.2f}  {word['w']}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
