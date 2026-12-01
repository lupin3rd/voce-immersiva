"""Server FastAPI: serve la GUI minimale e trasmette gli eventi via WebSocket.

Architettura: il recognizer vive in un thread (vedi pipeline.py), gli eventi
passano per una coda asyncio, vengono arricchiti qui (spaCy + lessici) e
trasmessi a tutti i browser collegati. Un solo processo, nessun polling.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections import deque
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .audio_devices import describe, list_input_devices, probe_input_device_safe
from .lexicons import Analyzer, Lexicon
from .outbound import Router, extract
from .outbound import default_path as default_routing_path
from .paths import static_dir
from .pipeline import Config, Pipeline, run_demo

log = logging.getLogger("voce.server")
STATIC = static_dir()
HISTORY_MAX = 200


def _assets_version() -> int:
    """Impronta (mtime massimo) dei file statici, per invalidare la cache."""
    try:
        return int(max(path.stat().st_mtime * 1000 for path in STATIC.iterdir()))
    except (OSError, ValueError):
        return 0


class Hub:
    """Stato condiviso: client connessi, cronologia, coda eventi."""

    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()
        self.history: deque[dict] = deque(maxlen=HISTORY_MAX)
        self.queue: asyncio.Queue[dict] = asyncio.Queue()
        self.seq = 0
        self.last_reject: dict | None = None
        self.loop: asyncio.AbstractEventLoop | None = None

    def feed_threadsafe(self, event: dict) -> None:
        """Chiamata dai thread del recognizer.

        Durante la chiusura il loop viene chiuso mentre un thread sta ancora
        emettendo: l'evento in ritardo si butta, non si stampa un traceback.
        """
        loop = self.loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self.queue.put_nowait, event)
        except RuntimeError:
            pass

    async def broadcast(self, payload: dict) -> None:
        if not self.clients:
            return
        message = json.dumps(payload, ensure_ascii=False)
        dead = []
        for ws in list(self.clients):
            try:
                await asyncio.wait_for(ws.send_text(message), timeout=1.0)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


def create_app(
    config: Config,
    *,
    demo: bool = False,
    routing_path: Path | None = None,
    outbound: bool = True,
) -> FastAPI:
    hub = Hub()
    lexicons = Lexicon()
    analyzer = Analyzer(lexicons)
    pipeline: Pipeline | None = None
    router: Router | None = Router(routing_path or default_routing_path()) if outbound else None

    def current_input() -> int | None:
        """Indice del dispositivo in uso (config viva se il pipeline esiste)."""
        return pipeline.config.input_device if pipeline is not None else config.input_device

    def collect_devices() -> tuple[list, str | None]:
        try:
            return list_input_devices(), None
        except Exception as exc:  # driver assente, PortAudio non inizializzabile
            return [], f"{type(exc).__name__}: {exc}"

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        nonlocal pipeline
        hub.loop = asyncio.get_running_loop()
        lexicons.load()
        log.info("lessici: %s", lexicons.stats)
        log.info("analizzatore: %s", analyzer.model_name)

        if demo:
            run_demo(hub.feed_threadsafe)
            app.state.mode = "demo"
        else:
            pipeline = Pipeline(config, hub.feed_threadsafe, lexicon=lexicons)
            pipeline.start()
            app.state.pipeline = pipeline
            app.state.mode = "live"

        consumer = asyncio.create_task(_consume(hub, analyzer))
        try:
            yield
        finally:
            consumer.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await consumer
            if pipeline is not None:
                pipeline.stop()
            if router is not None:
                router.close()

    app = FastAPI(title="voce immersiva", lifespan=lifespan)
    app.state.config = config
    app.state.hub = hub
    app.state.lexicons = lexicons
    app.state.analyzer = analyzer
    app.state.router = router
    app.state.mode = "demo" if demo else "live"

    async def _consume(h: Hub, an: Analyzer) -> None:
        while True:
            event = await h.queue.get()
            try:
                await _handle(h, an, event)
            except Exception:
                log.exception("errore nel ciclo eventi")

    async def _handle(h: Hub, an: Analyzer, event: dict) -> None:
        kind = event.get("type")
        h.seq += 1
        event["seq"] = h.seq
        event["ts"] = round(time.time() * 1000)

        if kind in ("partial", "final"):
            result = await asyncio.to_thread(
                an.analyze, event.get("text", ""), 60, event.get("timings")
            )
            event["words"] = result["words"]
            event["aggregate"] = result["aggregate"]
            # i valori instradabili viaggiano con l'evento: la GUI li mostra
            # nella riga di ogni segnale, il router li manda fuori
            event["signals"] = extract(event)
            if kind == "final":
                h.history.append(event)
                # un finale chiude la frase: la GUI azzera il parziale
                event["close_partial"] = True
        elif kind == "rejected":
            h.last_reject = event
        if "signals" in event and router is not None:
            router.process(event)

        await h.broadcast(event)

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        await ws.accept()
        hub.clients.add(ws)
        await ws.send_text(
            json.dumps(
                {
                    "type": "hello",
                    "mode": app.state.mode,
                    "config": {
                        "model": config.model,
                        "realtime_model": config.realtime_model,
                        "language": config.language,
                        "device": config.device,
                        "compute_type": config.compute_type,
                        "input_device": current_input(),
                    },
                    "lexicons": lexicons.stats,
                    "analyzer": analyzer.model_name,
                    "history": list(hub.history)[-30:],
                    "last_reject": hub.last_reject,
                },
                ensure_ascii=False,
            )
        )
        try:
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            hub.clients.discard(ws)

    @app.get("/")
    async def index() -> HTMLResponse:
        """Serve la GUI con gli asset versionati.

        Il browser, senza `Cache-Control`, riusa `index.html`/`app.js` in cache
        e sembra che una funzione nuova non esista. Qui l'HTML viene sempre
        rivalidato e i nomi degli asset cambiano quando cambiano i file.
        """
        html = (STATIC / "index.html").read_text("utf-8")
        version = _assets_version()
        for asset in ("app.js", "style.css"):
            html = html.replace(f"/static/{asset}", f"/static/{asset}?v={version}")
        return HTMLResponse(html, headers={"Cache-Control": "no-cache, must-revalidate"})

    @app.get("/health")
    async def health() -> JSONResponse:
        return JSONResponse(
            {
                "ok": True,
                "mode": app.state.mode,
                "clients": len(hub.clients),
                "ready": pipeline.ready if pipeline is not None else True,
                "state": pipeline.state if pipeline is not None else "demo",
                "input_device": current_input(),
                "lexicons": lexicons.stats,
            }
        )

    @app.get("/api/routing")
    async def get_routing() -> JSONResponse:
        if router is None:
            return JSONResponse({"ok": False, "error": "uscita disattivata (--no-outbound)"})
        return JSONResponse({"ok": True, **router.snapshot()})

    @app.put("/api/routing")
    async def put_routing(payload: dict) -> JSONResponse:
        if router is None:
            return JSONResponse({"ok": False, "error": "uscita disattivata (--no-outbound)"}, 409)
        snapshot = router.apply(payload)
        return JSONResponse({"ok": True, **snapshot})

    @app.post("/api/routing/test")
    async def test_routing(payload: dict) -> JSONResponse:
        if router is None:
            return JSONResponse({"ok": False, "error": "uscita disattivata (--no-outbound)"}, 409)
        return JSONResponse(router.test(str(payload.get("signal") or "")))

    @app.get("/api/audio")
    async def get_audio() -> JSONResponse:
        """Dispositivi di ingresso disponibili + quello in uso.

        L'enumerazione apre e chiude una sua istanza PyAudio: è veloce ma
        tocca il driver, quindi gira fuori dal loop asyncio.
        """
        devices, error = await asyncio.to_thread(collect_devices)
        return JSONResponse(
            {
                "ok": True,
                "mode": app.state.mode,
                "current": current_input(),
                "devices": [{**d.as_dict(), "label": d.label()} for d in devices],
                "error": error,
            }
        )

    @app.post("/api/audio")
    async def set_audio(payload: dict) -> JSONResponse:
        """Cambia microfono a caldo. Un `null` torna al dispositivo predefinito."""
        if pipeline is None:
            return JSONResponse(
                {"ok": False, "error": "modalità demo: nessun ingresso audio da cambiare"}, 409
            )

        raw = payload.get("index")
        if raw in (None, "", "default"):
            index: int | None = None
        else:
            try:
                index = int(raw)
            except (TypeError, ValueError):
                return JSONResponse({"ok": False, "error": f"indice non valido: {raw!r}"}, 400)

        devices, error = await asyncio.to_thread(collect_devices)
        if index is not None and describe(index, devices) is None:
            detail = f" ({error})" if error else ""
            return JSONResponse(
                {"ok": False, "error": f"dispositivo {index} non disponibile{detail}"}, 404
            )

        # Preflight: il worker di RealtimeSTT, se l'apertura fallisce, ripiega in
        # silenzio sul dispositivo predefinito. Apriamo prima noi il dispositivo
        # (in un processo con timeout) e rifiutiamo il cambio se non risponde.
        probe = None
        warning = None
        if index is not None and index != current_input():
            probe = await asyncio.to_thread(probe_input_device_safe, index, 6.0)
            if not probe.ok:
                reason = probe.attempts[0].error if probe.attempts else "apertura fallita"
                return JSONResponse(
                    {
                        "ok": False,
                        "error": (
                            f"dispositivo {index} non apribile ({reason}). "
                            "Se è una voce 'hw:', sotto PipeWire scegli 'default' o 'pulse'."
                        ),
                        "probe": probe.as_dict(),
                    },
                    409,
                )
            if not probe.mono_ok:
                warning = (
                    "questo dispositivo si apre solo a 2 canali: RealtimeSTT apre in mono "
                    "e potrebbe ripiegare sul predefinito. Sotto PipeWire usa 'default' o 'pulse'."
                )

        try:
            await asyncio.to_thread(pipeline.restart_input, index)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, 500)

        response = {"ok": True, "current": index, "state": pipeline.state}
        if warning:
            response["warning"] = warning
        if probe is not None:
            response["probe"] = probe.as_dict()
        return JSONResponse(response)

    @app.post("/api/reset")
    async def reset() -> JSONResponse:
        hub.history.clear()
        hub.last_reject = None
        await hub.broadcast({"type": "reset"})
        return JSONResponse({"ok": True})

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
