from __future__ import annotations

import argparse
import logging
import sys
import threading
import webbrowser
from pathlib import Path

from . import __version__


def list_devices() -> int:
    from .audio_devices import list_input_devices

    try:
        devices = list_input_devices()
    except Exception as exc:
        print(f"impossibile elencare i dispositivi: {type(exc).__name__}: {exc}")
        return 1
    if not devices:
        print("nessun ingresso audio trovato")
        return 0
    print(f"{'idx':>3}  {'ch':>2}  {'sr':>6}  {'host':<16} nome")
    for device in devices:
        mark = "*" if device.default else " "
        print(
            f"{mark}{device.index:>3}  {device.channels:>2}  {device.sample_rate:>6}  "
            f"{device.host_api_name[:16]:<16} {device.name[:48]}"
        )
    return 0


def _first(*values) -> str:
    """Prima stringa non vuota: CLI > impostazioni salvate > default."""
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def list_models(current: str = "tiny", realtime: str = "tiny") -> int:
    """Cosa è a bordo, cosa si scarica: senza avviare microfono né modello."""
    from .models import bundled, catalogue

    models = catalogue()
    on_board = bundled()
    print(
        "modelli whisper a bordo (usabili offline): "
        + (", ".join(on_board) if on_board else "nessuno")
    )
    print(f"modello finale: {current} · anteprima: {realtime}")
    print()
    print(f"{'modello':<16} {'a bordo':<8} {'dimensione':>12}  nota")
    for item in models:
        if not item["bundled"]:
            size = "da scaricare"
        elif item["bytes"]:
            size = f"{item['bytes'] / 1e6:.0f} MB"
        else:
            size = "a bordo"
        mark = "si'" if item["bundled"] else "no"
        print(f"{item['id']:<16} {mark:<8} {size:>12}  {item['note']}")
    print()
    print("uso: voce --model small            # finale piu' preciso (offline)")
    print("     voce --realtime-model tiny     # anteprima sempre veloce")
    print("     voce --model large-v3-turbo    # non incluso: scarica al primo avvio")
    return 0


def _build_gate(args):
    """Preset + override espliciti da riga di comando."""
    from .asr import GATE_PRESETS, GateConfig

    if args.gate == "off":
        return GateConfig(enabled=False)
    params = dict(GATE_PRESETS.get(args.gate, {}))
    for key, value in (
        ("min_rms", args.min_rms),
        ("no_speech_prob", args.no_speech),
        ("logprob", args.logprob),
        ("compression_ratio", args.compression),
        ("max_unknown_ratio", args.unknown_ratio),
    ):
        if value is not None:
            params[key] = value
    return GateConfig(**params)


def main(argv: list[str] | None = None) -> int:
    # RealtimeSTT avvia il recorder con multiprocessing in modalità "spawn".
    # Dentro un eseguibile congelato (PyInstaller) senza questa riga il processo
    # figlio rilancia l'app e si moltiplica: deve essere la prima cosa di main().
    import multiprocessing

    multiprocessing.freeze_support()

    parser = argparse.ArgumentParser(
        prog="voce",
        description="Trascrizione italiana in tempo reale con profilo lessicale delle parole.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--model",
        default=None,
        help="modello finale faster-whisper (default: tiny, o l'ultimo scelto nella GUI)",
    )
    parser.add_argument(
        "--realtime-model",
        default=None,
        help="modello per l'anteprima in tempo reale (default: tiny)",
    )
    parser.add_argument(
        "--list-models",
        action="store_true",
        help="elenca i modelli whisper disponibili (a bordo e scaricabili) ed esce",
    )
    parser.add_argument("--language", default="it", help="codice lingua (default: it)")
    parser.add_argument("--device", default="cpu", choices=["cpu", "cuda"], help="default: cpu")
    parser.add_argument("--compute-type", default=None, help="int8 / float16 / float32 (auto per device)")
    parser.add_argument("--beam-size", type=int, default=3)
    parser.add_argument("--realtime-beam-size", type=int, default=1)
    parser.add_argument("--vad-sensitivity", type=float, default=0.4, help="0..1, default 0.4")
    parser.add_argument("--silence", type=float, default=0.6, help="silenzio finale in secondi (default 0.6)")
    parser.add_argument("--mic", type=int, default=None, help="indice del dispositivo di input")
    parser.add_argument("--list-devices", action="store_true", help="elenca i microfoni e esce")
    parser.add_argument("--demo", action="store_true", help="simula la trascrizione senza microfono")
    parser.add_argument(
        "--gate",
        choices=["normal", "strict", "loose", "off"],
        default="normal",
        help="filtro anti-allucinazione (default: normal)",
    )
    parser.add_argument("--min-rms", type=float, default=None, help="energia minima del segnale")
    parser.add_argument("--no-speech", type=float, default=None, help="soglia P(non parlato)")
    parser.add_argument("--logprob", type=float, default=None, help="log-prob minimo del decoder")
    parser.add_argument("--compression", type=float, default=None, help="soglia di testo ripetitivo")
    parser.add_argument("--unknown-ratio", type=float, default=None, help="quota massima di parole fuori vocabolario")
    parser.add_argument("--no-realtime", action="store_true", help="solo trascrizione finale (meno CPU)")
    parser.add_argument(
        "--mode",
        choices=["analisi", "reattivo"],
        default=None,
        help=(
            "come produrre l'uscita: 'analisi' = lessici e segnali (default), "
            "'reattivo' = parole → evento appena arrivano (minimo ritardo)"
        ),
    )
    parser.add_argument(
        "--no-outbound",
        action="store_true",
        help="disattiva l'uscita OSC/MIDI (resta solo la GUI)",
    )
    parser.add_argument(
        "--routing",
        default=None,
        metavar="FILE",
        help="file di configurazione OSC/MIDI (default: data/routing.json)",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8848)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument(
        "--no-console",
        action="store_true",
        help="avvia senza console interattiva (per systemd, docker, pipe)",
    )
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s  %(levelname)-7s %(name)-14s %(message)s",
        datefmt="%H:%M:%S",
    )
    # le librerie audio/modello sono molto verbose: restano silenziose
    for noisy in ("RealtimeSTT", "realtimestt", "faster_whisper", "onnxruntime",
                  "urllib3", "httpx", "httpx2"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    if args.list_devices:
        return list_devices()

    from .settings import load as load_settings

    saved = load_settings()
    # la GUI salva la scelta: al riavvio si riparte da lì, non da tiny
    model = _first(args.model, saved.get("model"), "tiny")
    realtime_model = _first(args.realtime_model, saved.get("realtime_model"), "tiny")
    output_mode = args.mode or (
        saved.get("output_mode") if saved.get("output_mode") in ("analisi", "reattivo") else "analisi"
    )

    if args.list_models:
        return list_models(model, realtime_model)

    from .pipeline import Config
    from .server import create_app

    input_device = saved.get("input_device")
    if args.mic is not None:
        # l'indice vale solo per la singola enumerazione: si salva la key stabile
        try:
            from .audio_devices import list_input_devices

            found = next((d for d in list_input_devices() if d.index == args.mic), None)
            if found is not None:
                input_device = found.key
            else:
                print(f"attenzione: nessun dispositivo con indice {args.mic}; uso il predefinito")
                input_device = None
        except Exception as exc:  # driver assente: si parte col predefinito
            print(f"attenzione: impossibile elencare i dispositivi ({exc}); uso il predefinito")
            input_device = None
    try:
        trim_db = float(saved.get("trim_db", 0.0))
    except (TypeError, ValueError):
        trim_db = 0.0

    compute_type = args.compute_type or ("float16" if args.device == "cuda" else "int8")
    config = Config(
        model=model,
        realtime_model=realtime_model,
        language=args.language,
        device=args.device,
        compute_type=compute_type,
        beam_size=args.beam_size,
        realtime_beam_size=args.realtime_beam_size,
        vad_sensitivity=args.vad_sensitivity,
        post_speech_silence=args.silence,
        input_device=input_device,
        trim_db=trim_db,
        realtime=not args.no_realtime,
        gate=_build_gate(args),
    )

    routing_path = Path(args.routing).expanduser() if args.routing else None
    app = create_app(
        config,
        demo=args.demo,
        routing_path=routing_path,
        outbound=not args.no_outbound,
        output_mode=output_mode,
    )
    url = f"http://{args.host}:{args.port}"
    banner = [
        f"  voce immersiva · {'demo' if args.demo else 'microfono'}",
        f"  GUI        {url}",
        (
            f"  modello    {config.model} (anteprima: {config.realtime_model or 'off'})"
            f" · {config.device} · {config.compute_type}"
        ),
        f"  lingua     {config.language}",
        (
            f"  modalita'  {output_mode}"
            + ("  (parole → evento, nessuna analisi)" if output_mode == "reattivo" else "  (lessici e segnali)")
        ),
        (
            f"  uscita     {'disattivata' if args.no_outbound else (routing_path or 'data/routing.json')}"
            f"  (OSC/MIDI si configurano dalla GUI)"
        ),
    ]
    if config.gate.enabled:
        banner.append(
            f"  filtro     rms>{config.gate.min_rms} · p_no_speech<{config.gate.no_speech_prob}"
            f" · logprob>{config.gate.logprob} · compressione<{config.gate.compression_ratio}"
        )
    else:
        banner.append("  filtro     disattivato")

    # la console serve solo con un terminale vero: in pipe/systemd/docker si
    # torna al comportamento classico (bloccante, segnali gestiti da uvicorn)
    interactive = not args.no_console and sys.stdin is not None and sys.stdin.isatty()
    if interactive:
        from .console import run as run_console

        return run_console(
            app, config, args.host, args.port, banner, open_browser=not args.no_browser
        )

    print()
    for line in banner:
        print(line)
    print()
    sys.stdout.flush()
    if not args.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()

    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
