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
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .lexicons import Analyzer, Lexicon
from .outbound import Router, extract
from .outbound import default_path as default_routing_path
from .pipeline import Config, Pipeline, run_demo

log = logging.getLogger("voce.server")
STATIC = Path(__file__).resolve().parent / "static"
HISTORY_MAX = 200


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
    async def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/health")
    async def health() -> JSONResponse:
        return JSONResponse(
            {
                "ok": True,
                "mode": app.state.mode,
                "clients": len(hub.clients),
                "ready": pipeline.ready if pipeline is not None else True,
                "state": pipeline.state if pipeline is not None else "demo",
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

    @app.post("/api/reset")
    async def reset() -> JSONResponse:
        hub.history.clear()
        hub.last_reject = None
        await hub.broadcast({"type": "reset"})
        return JSONResponse({"ok": True})

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
