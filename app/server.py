"""Composizione del server FastAPI.

Qui vive solo il cablaggio: ``ServerState`` (api.py) tiene lo stato condiviso,
``register_routes`` definisce gli endpoint, ``events.py`` il fan-out degli
eventi. La lifespan carica i lessici, avvia la pipeline (o la demo) e chiude
tutto in ordine.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .api import OUTPUT_MODES, Processor, ServerState, register_routes
from .events import Hub, consume_events
from .outbound import Router
from .outbound import default_path as default_routing_path
from .paths import scenes_path, static_dir, triggers_path
from .pipeline import Config, Pipeline, run_demo
from .triggers import Engine as TriggerEngine
from .triggers import load_triggers, save_triggers

log = logging.getLogger("voce.server")

# nomi storici: test e script importano da qui
__all__ = [
    "OUTPUT_MODES",
    "Hub",
    "consume_events",
    "create_app",
    "load_triggers",
    "save_triggers",
]


def create_app(
    config: Config,
    *,
    demo: bool = False,
    routing_path: Path | None = None,
    outbound: bool = True,
    output_mode: str = "analisi",
) -> FastAPI:
    router: Router | None = (
        Router(routing_path or default_routing_path(), scenes_path=scenes_path())
        if outbound
        else None
    )
    triggers = TriggerEngine(load_triggers(triggers_path()))
    state = ServerState(
        config,
        demo=demo,
        router=router,
        triggers=triggers,
        output_mode=output_mode,
    )
    processor = Processor(state)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        state.hub.loop = asyncio.get_running_loop()
        state.lexicons.load()
        log.info("lessici: %s", state.lexicons.stats)
        log.info("analizzatore: %s", state.analyzer.model_name)

        if demo:
            run_demo(state.hub.feed_threadsafe)
        else:
            state.pipeline = Pipeline(config, state.hub.feed_threadsafe, lexicon=state.lexicons)
            state.pipeline.start()
            app.state.pipeline = state.pipeline

        consumer = asyncio.create_task(consume_events(state.hub, processor.handle))
        try:
            yield
        finally:
            consumer.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await consumer
            if state.pipeline is not None:
                state.pipeline.stop()
            if router is not None:
                router.close()

    app = FastAPI(title="voce immersiva", lifespan=lifespan)
    app.state.config = config
    app.state.hub = state.hub
    app.state.lexicons = state.lexicons
    app.state.analyzer = state.analyzer
    app.state.router = router
    app.state.mode = state.mode
    app.state.output_mode = state.output_mode
    app.state.state = state

    register_routes(app, state)
    app.mount("/static", StaticFiles(directory=static_dir()), name="static")
    return app
