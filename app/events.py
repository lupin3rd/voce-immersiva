"""Fan-out degli eventi: client WebSocket, cronologia, coda asyncio.

La coda e' l'unico punto di passaggio tra i thread del recognizer (che
chiamano ``feed_threadsafe``) e il loop asyncio che arricchisce e trasmette.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections import deque
from collections.abc import Awaitable, Callable

from fastapi import WebSocket

from .protocol import Event

log = logging.getLogger("voce.server")
HISTORY_MAX = 200


class Hub:
    """Stato condiviso: client connessi, cronologia, coda eventi."""

    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()
        self.history: deque[dict] = deque(maxlen=HISTORY_MAX)
        self.queue: asyncio.Queue[dict] = asyncio.Queue()
        self.seq = 0
        self.last_reject: dict | None = None
        self.chord_seq = 0
        self.loop: asyncio.AbstractEventLoop | None = None

    def feed_threadsafe(self, event: Event) -> None:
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

    async def broadcast(self, payload: Event | dict) -> None:
        """Manda a tutti i client in parallelo: uno lento non blocca gli altri."""
        if not self.clients:
            return
        message = json.dumps(payload, ensure_ascii=False)
        clients = list(self.clients)
        results = await asyncio.gather(
            *(self._send(ws, message) for ws in clients), return_exceptions=True
        )
        for ws, ok in zip(clients, results):
            if ok is not True:
                self.clients.discard(ws)

    @staticmethod
    async def _send(ws: WebSocket, message: str) -> bool:
        try:
            await asyncio.wait_for(ws.send_text(message), timeout=0.5)
            return True
        except Exception:
            return False


async def consume_events(h: Hub, handle: Callable[[Event], Awaitable[None]]) -> None:
    """Ciclo unico degli eventi.

    Se il consumer e' in ritardo, i parziali superati non servono: si tiene
    l'ultimo (la GUI mostra comunque lo stato corrente) senza perdere gli
    eventi discreti (finale, stato, rifiuto) che restano in ordine.
    """
    while True:
        event = await h.queue.get()
        batch = [event]
        # dei parziali consecutivi gia' in coda basta l'ultimo: gli eventi
        # discreti restano al loro posto e non si perdono
        while batch[-1].get("type") == "partial":
            try:
                nxt = h.queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            if nxt.get("type") == "partial":
                batch[-1] = nxt
            else:
                batch.append(nxt)
        for item in batch:
            try:
                await handle(item)
            except Exception:
                log.exception("errore nel ciclo eventi")
