#!/usr/bin/env python3
"""Diagnostica dell'ingresso audio: quali dispositivi si aprono davvero.

Perché esiste: RealtimeSTT apre il microfono a 16 kHz **mono** e, se il
dispositivo rifiuta, ripiega in silenzio sul predefinito. Questo script prova
le combinazioni (frequenza, canali) e mostra quale funziona, senza avviare
trascrizione né modello.

Uso:
    .venv/bin/python scripts/probe_audio.py              # elenca gli ingressi
    .venv/bin/python scripts/probe_audio.py 7            # prova il dispositivo 7
    .venv/bin/python scripts/probe_audio.py --all        # prova tutti
    .venv/bin/python scripts/probe_audio.py --all --quiet-errori

Sotto PipeWire/PulseAudio, se una voce `hw:` risulta occupata, scegli nella GUI
la voce `default` o `pulse`: passa dal mixer di sistema e accetta anche mono.
"""

from __future__ import annotations

import argparse
import sys

from app.audio_devices import list_input_devices, probe_input_device_safe


def _print_devices(devices) -> None:
    print(f"{'idx':>3}  {'ch':>2}  {'sr':>6}  {'host':<14} nome")
    for d in devices:
        mark = "*" if d.default else " "
        print(
            f"{mark}{d.index:>3}  {d.channels:>2}  {d.sample_rate:>6}  "
            f"{d.host_api_name[:14]:<14} {d.name[:46]}"
        )


def _probe(index: int, quiet_errors: bool, timeout: float = 6.0) -> bool:
    result = probe_input_device_safe(index, timeout=timeout)
    print(f"\n== dispositivo {index}")
    if not result.attempts:
        print("   nessun tentativo eseguito")
        return False
    for a in result.attempts:
        if a.ok:
            extra = ""
            if a.rms_channels:
                extra = "  L/R " + "/".join(str(v) for v in a.rms_channels)
                high, low = max(a.rms_channels), min(a.rms_channels)
                if high > 0 and low < high / 10:
                    extra += "  (un canale quasi muto: mic su A o B?)"
            print(f"   ok    {a.rate:>6} Hz  {a.channels}ch   rms {a.rms}{extra}")
        elif a.error and not quiet_errors:
            print(f"   FAIL  {a.rate:>6} Hz  {a.channels}ch   {a.error[:70]}")
    if result.ok:
        best = result.best
        print(f"   -> usabile: {best.rate} Hz, {best.channels}ch")
        if not result.mono_ok:
            print(
                "   ATTENZIONE: si apre solo con 2 canali. RealtimeSTT apre mono:\n"
                "   sotto PipeWire scegli la voce 'default' o 'pulse', che converte."
            )
    else:
        print("   -> NON apribile: dispositivo occupato o formato non supportato")
        print("      Se e' una voce 'hw:', PipeWire potrebbe tenerla in esclusiva.")
    return result.ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prova gli ingressi audio (PyAudio/PortAudio)")
    parser.add_argument("index", nargs="?", type=int, help="indice del dispositivo da provare")
    parser.add_argument("--all", action="store_true", help="prova tutti gli ingressi")
    parser.add_argument("--quiet-errori", action="store_true", help="non stampare gli errori dei tentativi")
    parser.add_argument("--timeout", type=float, default=6.0, help="secondi per dispositivo (default 6)")
    args = parser.parse_args(argv)

    try:
        devices = list_input_devices()
    except Exception as exc:
        print(f"impossibile elencare i dispositivi: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    if not devices:
        print("nessun ingresso audio trovato", file=sys.stderr)
        return 1

    _print_devices(devices)

    targets: list[int] = []
    if args.all:
        targets = [d.index for d in devices]
    elif args.index is not None:
        targets = [args.index]

    if not targets:
        print("\n(indica un indice o usa --all per provare ad aprirli)")
        return 0

    results = [_probe(index, args.quiet_errori, args.timeout) for index in targets]
    return 0 if any(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
