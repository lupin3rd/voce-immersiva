"""Endpoint HTTP e WebSocket della GUI.

Gli handler leggono tutto da ``ServerState`` (pipeline, router, regole, lessici):
``server.py`` costruisce lo stato e la lifespan, qui c'e' solo la superficie HTTP.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import threading
import time
from urllib.parse import urlparse

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .audio_capture import TRIM_MAX_DB, TRIM_MIN_DB
from .audio_devices import list_input_devices, pipewire_active, probe_input_device_safe
from .events import Hub
from .lexicons import Analyzer, Lexicon
from .models import bundled as bundled_models
from .models import catalogue as model_catalogue
from .outbound import Router, extract
from .paths import static_dir, triggers_path
from .pipeline import Pipeline
from .protocol import Event
from .settings import update as update_settings
from .triggers import Engine as TriggerEngine
from .triggers import save_triggers

log = logging.getLogger("voce.server")
STATIC = static_dir()
# Come si produce l'uscita: `analisi` = il percorso completo (lessici, segnali,
# accordi sulla frase); `reattivo` = solo parole → evento, appena il parziale
# arriva. La differenza non è il modello, è l'attesa della fine della frase.
OUTPUT_MODES = ("analisi", "reattivo")


def _assets_version() -> int:
    """Impronta (mtime massimo) dei file statici, per invalidare la cache."""
    try:
        return int(max(path.stat().st_mtime * 1000 for path in STATIC.iterdir()))
    except (OSError, ValueError):
        return 0


def _same_origin(origin: str | None, host: str | None) -> bool:
    """La connessione arriva dalla stessa origine che ha servito la GUI?

    Senza controllo, qualsiasi pagina web aperta nel browser puo' collegarsi a
    ws://127.0.0.1:8848/ws e leggere il trascritto (il WebSocket non e'
    soggetto alla same-origin policy). I client non-browser non mandano
    `Origin` e restano ammessi.
    """
    if not origin:
        return True
    if not host:
        return False
    try:
        parsed = urlparse(origin)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    return parsed.netloc.lower() == host.lower()


class ServerState:
    """Tutto lo stato condiviso del server: pipeline, router, regole, lessici."""

    def __init__(
        self,
        config,
        *,
        demo: bool,
        router: Router | None,
        triggers: TriggerEngine,
        output_mode: str = "analisi",
    ) -> None:
        self.config = config
        self.demo = demo
        self.hub = Hub()
        self.lexicons = Lexicon()
        self.analyzer = Analyzer(self.lexicons)
        self.router = router
        self.triggers = triggers
        self.pipeline: Pipeline | None = None
        self.mode = "demo" if demo else "live"
        self.output_mode = output_mode if output_mode in OUTPUT_MODES else "analisi"

    def current_input(self) -> str | None:
        """Dispositivo in uso (config viva se il pipeline esiste)."""
        pipeline = self.pipeline
        return pipeline.config.input_device if pipeline is not None else self.config.input_device

    def current_trim(self) -> float:
        pipeline = self.pipeline
        capture = pipeline.capture if pipeline is not None else None
        return capture.trim_db if capture is not None else self.config.trim_db

    def config_payload(self) -> dict:
        """Config viva (pipeline) o di avvio (demo): la GUI la usa per il banner."""
        pipeline = self.pipeline
        cfg = pipeline.config if pipeline is not None else self.config
        return {
            "model": cfg.model,
            "realtime_model": cfg.realtime_model,
            "language": cfg.language,
            "device": cfg.device,
            "compute_type": cfg.compute_type,
            "input_device": self.current_input(),
            "trim_db": self.current_trim(),
        }


def collect_devices() -> tuple[list, str | None]:
    try:
        return list_input_devices(), None
    except Exception as exc:  # driver assente, PortAudio non inizializzabile
        return [], f"{type(exc).__name__}: {exc}"


class Processor:
    """Arricchisce gli eventi (spaCy + lessici) e li trasmette a tutti i browser."""

    def __init__(self, state: ServerState) -> None:
        self.state = state

    async def handle(self, event: Event) -> None:
        state = self.state
        h = state.hub
        an = state.analyzer
        router = state.router
        triggers = state.triggers
        kind = event.get("type")
        h.seq += 1
        event["seq"] = h.seq
        event["ts"] = round(time.time() * 1000)

        # Il modello si salva SOLO quando ha caricato davvero (model_ready) o
        # quando si e' tornati a quello che funzionava (model_fallback): un nome
        # sbagliato non deve finire in settings.json e impedire il riavvio.
        if kind in ("model_ready", "model_fallback"):
            if state.pipeline is not None:
                update_settings(
                    model=state.pipeline.config.model,
                    realtime_model=state.pipeline.config.realtime_model,
                )
            if kind == "model_fallback":
                await h.broadcast(
                    {
                        "type": "warning",
                        "message": event.get("message") or "modello non caricato",
                        "seq": h.seq,
                        "ts": event["ts"],
                    }
                )
            event = {
                "type": "config",
                "config": state.config_payload(),
                "seq": h.seq,
                "ts": event["ts"],
            }
            kind = "config"

        # fine di una frase (o nuovo attacco di voce): le regole tornano
        # disponibili, altrimenti la seconda "rabbia" della scena non parte
        if kind == "state" and event.get("state") == "recording":
            triggers.reset()

        if kind in ("partial", "final"):
            text = event.get("text", "")
            reactive = state.output_mode == "reattivo"
            # in reattivo l'analisi non serve a decidere niente: la si salta e
            # si tengono solo le parole per mostrare il testo (spaCy costa
            # ~30-60 ms a ogni parziale, ed è tutto ritardo sulla parola)
            if reactive:
                result = await asyncio.to_thread(an.quick, text, 60, event.get("timings"))
            else:
                result = await asyncio.to_thread(an.analyze, text, 60, event.get("timings"))
            event["words"] = result["words"]
            event["aggregate"] = result["aggregate"]
            if not reactive:
                # i valori instradabili viaggiano con l'evento: la GUI li mostra
                # nella riga di ogni segnale, il router li manda fuori
                event["signals"] = extract(event)
            # --- parola → evento: parte qui, senza aspettare la fine frase.
            # Va prima del reset: il finale ripete il testo del parziale, e la
            # memoria per frase evita di mandare due volte lo stesso evento.
            fired = triggers.feed(text)

            if kind == "final":
                h.history.append(event)
                # un finale chiude la frase: la GUI azzera il parziale
                event["close_partial"] = True
                triggers.reset()
            for rule in fired:
                if router is None:
                    break
                outcome = router.fire(rule, delay_ms=event.get("since_start_ms"))
                if not outcome.get("ok"):
                    log.warning("regola %s non partita: %s", rule["id"], outcome.get("error"))
            if fired and router is not None and router.last_trigger is not None:
                await h.broadcast({"type": "trigger", **router.last_trigger})
        elif kind == "rejected":
            h.last_reject = event
        if "signals" in event and router is not None:
            router.process(event)
            # un accordo è un evento: la GUI lo mostra quando parte davvero
            if router.note_seq != h.chord_seq:
                h.chord_seq = router.note_seq
                await h.broadcast({"type": "chord", **(router.last_note or {})})

        await h.broadcast(event)


def register_routes(app: FastAPI, state: ServerState) -> None:
    hub = state.hub
    router = state.router
    triggers = state.triggers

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
        cfg = state.config_payload()
        return JSONResponse(
            {
                "ok": True,
                "mode": state.mode,
                "output_mode": state.output_mode,
                "clients": len(hub.clients),
                "ready": state.pipeline.ready if state.pipeline is not None else True,
                "state": state.pipeline.state if state.pipeline is not None else "demo",
                "model": cfg["model"],
                "realtime_model": cfg["realtime_model"],
                "input_device": cfg["input_device"],
                "trim_db": cfg["trim_db"],
                "lexicons": state.lexicons.stats,
            }
        )

    @app.get("/api/mode")
    async def get_mode() -> JSONResponse:
        """Come si produce l'uscita: analisi completa o parole → evento."""
        return JSONResponse(
            {"ok": True, "mode": state.output_mode, "modes": list(OUTPUT_MODES)}
        )

    @app.post("/api/mode")
    async def set_mode(payload: dict) -> JSONResponse:
        """Cambio a caldo: in `reattivo` si salta l'analisi, non il modello."""
        mode = str(payload.get("mode") or "").strip()
        if mode not in OUTPUT_MODES:
            return JSONResponse(
                {"ok": False, "error": f"modalità sconosciuta: {mode or '—'}"}, 400
            )
        state.output_mode = mode
        app.state.output_mode = mode
        triggers.reset()
        update_settings(output_mode=mode)
        await hub.broadcast({"type": "mode", "mode": mode})
        return JSONResponse({"ok": True, "mode": mode})

    @app.get("/api/triggers")
    async def get_triggers() -> JSONResponse:
        """Regole parola → evento + l'ultima che è partita davvero."""
        last = router.last_trigger if router is not None else None
        return JSONResponse({"ok": True, **triggers.snapshot(), "last": last})

    @app.put("/api/triggers")
    async def put_triggers(payload: dict) -> JSONResponse:
        # una lista di regole vuota e' legittima; la chiave mancante no: senza,
        # un payload parziale cancellerebbe tutte le regole
        if "rules" not in payload:
            return JSONResponse(
                {"ok": False, "error": "serve 'rules' (anche una lista vuota)"}, 400
            )
        triggers.set_rules(payload)
        save_triggers(triggers_path(), triggers.snapshot())
        last = router.last_trigger if router is not None else None
        return JSONResponse({"ok": True, **triggers.snapshot(), "last": last})

    @app.post("/api/triggers/reset")
    async def reset_triggers() -> JSONResponse:
        """Rimette le otto regole delle emozioni (quelle del documento)."""
        from .triggers import default_config

        triggers.set_rules(default_config())
        save_triggers(triggers_path(), triggers.snapshot())
        last = router.last_trigger if router is not None else None
        return JSONResponse({"ok": True, **triggers.snapshot(), "last": last})

    @app.post("/api/triggers/test")
    async def test_trigger(payload: dict) -> JSONResponse:
        """Suona adesso l'azione di una regola: si prova il synth, non l'ASR."""
        rule_id = str(payload.get("id") or "").strip()
        rule = next((r for r in triggers.rules if r["id"] == rule_id), None)
        if rule is None:
            return JSONResponse({"ok": False, "error": f"regola sconosciuta: {rule_id}"}, 404)
        if router is None:
            return JSONResponse({"ok": False, "error": "uscita disattivata (--no-outbound)"}, 409)
        result = router.fire({**rule, "text": rule["words"][0]})
        if result.get("ok") and router.last_trigger is not None:
            await hub.broadcast({"type": "trigger", **router.last_trigger})
        return JSONResponse(result)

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

    @app.get("/api/routing/log")
    async def routing_log(since: int = 0) -> JSONResponse:
        """Cosa e' uscito davvero: OSC, CC, note on/off ed errori, in ordine.

        La GUI fa poll con `since = seq` e mostra solo il nastro nuovo: cosi' il
        pannello prova che un messaggio e' partito, non solo che un binding e'
        acceso. Con `--no-outbound` risponde `ok: false` e la GUI lo dice.
        """
        if router is None:
            return JSONResponse({"ok": False, "error": "uscita disattivata (--no-outbound)"})
        return JSONResponse({"ok": True, **router.tail(max(0, since))})

    @app.post("/api/routing/test")
    async def test_routing(payload: dict) -> JSONResponse:
        if router is None:
            return JSONResponse({"ok": False, "error": "uscita disattivata (--no-outbound)"}, 409)
        return JSONResponse(router.test(str(payload.get("signal") or "")))

    @app.post("/api/routing/notes")
    async def test_notes(payload: dict) -> JSONResponse:
        """Suona l'accordo di un'emozione: serve a provare il synth, non a suonare."""
        if router is None:
            return JSONResponse({"ok": False, "error": "uscita disattivata (--no-outbound)"}, 409)
        return JSONResponse(router.test_notes(str(payload.get("emotion") or "")))

    @app.get("/api/scenes")
    async def get_scenes() -> JSONResponse:
        if router is None:
            return JSONResponse({"ok": False, "error": "uscita disattivata (--no-outbound)"}, 409)
        return JSONResponse({"ok": True, **router.snapshot()})

    @app.post("/api/scenes")
    async def save_scene(payload: dict) -> JSONResponse:
        """Salva la configurazione accordi corrente (o quella inviata) come scena."""
        if router is None:
            return JSONResponse({"ok": False, "error": "uscita disattivata (--no-outbound)"}, 409)
        notes = payload.get("notes") if isinstance(payload.get("notes"), dict) else None
        result = router.save_scene(str(payload.get("name") or ""), notes)
        if result["ok"]:
            await hub.broadcast({"type": "scenes", **result})
        return JSONResponse(result, status_code=200 if result["ok"] else 400)

    @app.post("/api/scenes/apply")
    async def apply_scene(payload: dict) -> JSONResponse:
        """Cambia scena al volo: nessun riavvio, nessun modello ricaricato."""
        if router is None:
            return JSONResponse({"ok": False, "error": "uscita disattivata (--no-outbound)"}, 409)
        result = router.apply_scene(str(payload.get("name") or ""))
        if result["ok"]:
            await hub.broadcast({"type": "scenes", **result})
        return JSONResponse(result, status_code=200 if result["ok"] else 404)

    @app.post("/api/scenes/delete")
    async def delete_scene(payload: dict) -> JSONResponse:
        if router is None:
            return JSONResponse({"ok": False, "error": "uscita disattivata (--no-outbound)"}, 409)
        result = router.delete_scene(str(payload.get("name") or ""))
        if result["ok"]:
            await hub.broadcast({"type": "scenes", **result})
        return JSONResponse(result, status_code=200 if result["ok"] else 400)

    @app.post("/api/routing/notes/release")
    async def release_notes() -> JSONResponse:
        """Lascia subito le note premute (con overlap `latch` sono eterne)."""
        if router is None:
            return JSONResponse({"ok": False, "error": "uscita disattivata (--no-outbound)"}, 409)
        return JSONResponse(router.release_notes())

    @app.get("/api/model")
    async def get_model() -> JSONResponse:
        """Modelli proposti, quali sono a bordo e quali sono in uso."""
        return JSONResponse(
            {
                "ok": True,
                "mode": state.mode,
                "config": state.config_payload(),
                "models": model_catalogue(),
                "bundled": bundled_models(),
            }
        )

    @app.post("/api/model")
    async def set_model(payload: dict) -> JSONResponse:
        """Cambia modello a caldo: chiude il recognizer, ricarica, riapre il mic.

        L'attesa può durare secondi (o minuti se il modello va scaricato): si
        risponde subito e lo stato arriva dai messaggi `state`/`config`, così il
        browser non resta con una richiesta appesa.
        """
        if state.pipeline is None:
            return JSONResponse(
                {"ok": False, "error": "modalità demo: nessun modello da ricaricare"}, 409
            )
        new_model = str(payload.get("model") or "").strip()
        new_realtime = str(payload.get("realtime_model") or "").strip()
        if not new_model and not new_realtime:
            return JSONResponse({"ok": False, "error": "serve 'model' o 'realtime_model'"}, 400)
        for name in (new_model, new_realtime):
            if len(name) > 200:
                return JSONResponse({"ok": False, "error": "nome del modello troppo lungo"}, 400)

        previous = (state.pipeline.config.model, state.pipeline.config.realtime_model)
        if new_model:
            state.pipeline.config.model = new_model
        if new_realtime:
            state.pipeline.config.realtime_model = new_realtime
        # niente update_settings qui: il salvataggio arriva da `model_ready`
        # quando il recognizer ha caricato i pesi nuovi.

        def reload() -> None:
            try:
                state.pipeline.restart_model()
            except Exception as exc:  # modello sbagliato, download fallito, GPU piena
                log.exception("ricarica del modello fallita")
                state.pipeline.config.model, state.pipeline.config.realtime_model = previous
                hub.feed_threadsafe(
                    {"type": "error", "message": f"modello: {type(exc).__name__}: {exc}"}
                )
                hub.feed_threadsafe(
                    {
                        "type": "model_fallback",
                        "model": previous[0],
                        "realtime_model": previous[1],
                        "message": (
                            f"modello non caricato: torno a {previous[0]} / {previous[1]}"
                        ),
                    }
                )

        threading.Thread(target=reload, name="model-reload", daemon=True).start()
        await hub.broadcast({"type": "config", "config": state.config_payload()})

        note = "ricarico il modello…"
        if state.pipeline.config.model not in bundled_models():
            note = (
                "ricarico il modello… se non è in cache, il primo avvio lo scarica "
                "da Hugging Face (può volerci qualche minuto)"
            )
        return JSONResponse({"ok": True, "config": state.config_payload(), "note": note})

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
                "mode": state.mode,
                "current": state.current_input(),
                "trim_db": state.current_trim(),
                "devices": [{**d.as_dict(), "label": d.label()} for d in devices],
                "error": error,
            }
        )

    @app.post("/api/audio")
    async def set_audio(payload: dict) -> JSONResponse:
        """Cambia microfono a caldo.

        Accetta ``{"key": "ALSA|nome"}`` (identificatore stabile) oppure, per
        compatibilità, ``{"index": N}``. ``{"key": null}`` torna al predefinito.
        L'indice da solo non è affidabile: cambia tra un'enumerazione e l'altra.
        """
        if state.pipeline is None:
            return JSONResponse(
                {"ok": False, "error": "modalità demo: nessun ingresso audio da cambiare"}, 409
            )

        key = payload.get("key")
        if key in (None, "", "default"):
            key = None

        devices, error = await asyncio.to_thread(collect_devices)
        chosen = None
        raw_index = payload.get("index")
        if key is None and raw_index not in (None, "", "default"):
            try:
                wanted = int(raw_index)
            except (TypeError, ValueError):
                return JSONResponse({"ok": False, "error": f"indice non valido: {raw_index!r}"}, 400)
            chosen = next((d for d in devices if d.index == wanted), None)
            if chosen is None:
                detail = f" ({error})" if error else ""
                return JSONResponse(
                    {"ok": False, "error": f"dispositivo {wanted} non disponibile{detail}"}, 404
                )
            key = chosen.key
        elif key is not None:
            chosen = next((d for d in devices if d.key == key), None)
            if chosen is None:
                detail = f" ({error})" if error else ""
                return JSONResponse(
                    {"ok": False, "error": f"dispositivo non disponibile: {key}{detail}"}, 404
                )

        # Sotto PipeWire una voce "hw:" può aprirsi ma restare muta (il mixer
        # tiene l'hardware) e bloccare poi "pulse"/"default". Non la accettiamo.
        if chosen is not None and "hw:" in chosen.name and pipewire_active():
            return JSONResponse(
                {
                    "ok": False,
                    "error": (
                        f"'{chosen.name}' è in accesso diretto ALSA: sotto PipeWire "
                        "può aprirsi muto o bloccare il mixer. Scegli 'default' o 'pulse'."
                    ),
                },
                409,
            )

        # Preflight: apriamo prima noi il dispositivo (con timeout) e rifiutiamo
        # il cambio se non risponde, invece di ripiegare in silenzio.
        probe = None
        warning = None
        if key is not None and key != state.current_input():
            probe = await asyncio.to_thread(probe_input_device_safe, key, 6.0)
            if not probe.ok:
                reason = probe.attempts[0].error if probe.attempts else "apertura fallita"
                return JSONResponse(
                    {
                        "ok": False,
                        "error": (
                            f"dispositivo non apribile ({reason}). "
                            "Sotto PipeWire scegli 'default' o 'pulse'."
                        ),
                        "probe": probe.as_dict(),
                    },
                    409,
                )
            if not probe.has_signal:
                warning = (
                    "nessun segnale misurato: controlla il gain della scheda e che il "
                    "microfono sia sull'ingresso giusto (A o B)."
                )

        previous = state.pipeline.config.input_device
        try:
            started = await asyncio.to_thread(state.pipeline.restart_input, key)
        except Exception as exc:
            state.pipeline.config.input_device = previous
            return JSONResponse({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, 500)

        capture = state.pipeline.capture.status() if state.pipeline.capture is not None else None
        if capture is not None and capture["state"] == "error":
            # il dispositivo nuovo non ha aperto: si riparte da quello di prima,
            # altrimenti la config viva e quella salvata restano divergenti
            state.pipeline.config.input_device = previous
            with contextlib.suppress(Exception):
                await asyncio.to_thread(state.pipeline.restart_input, previous)
            return JSONResponse(
                {"ok": False, "error": f"cattura: {capture['error']}", "capture": capture}, 500
            )
        update_settings(input_device=key)

        response = {"ok": True, "current": key, "state": state.pipeline.state}
        if capture is not None:
            response["capture"] = capture
        if not started:
            response["note"] = "configurazione salvata: la cattura partirà a fine caricamento"
        if warning:
            response["warning"] = warning
        if probe is not None:
            response["probe"] = probe.as_dict()
        return JSONResponse(response)

    @app.get("/api/audio/level")
    async def audio_level() -> JSONResponse:
        """Livello RMS/picco della cattura, per il meter della GUI."""
        capture = state.pipeline.capture if state.pipeline is not None else None
        if capture is None:
            return JSONResponse(
                {
                    "state": "idle",
                    "error": None,
                    "level": 0.0,
                    "peak": 0.0,
                    "dbfs": -60.0,
                    "peak_dbfs": -60.0,
                    "rate": 0,
                    "channels": 0,
                    "trim_db": state.current_trim(),
                }
            )
        return JSONResponse(capture.status())

    @app.post("/api/audio/trim")
    async def set_trim(payload: dict) -> JSONResponse:
        """Guadagno d'ingresso in dB, applicato prima di VAD e ASR."""
        capture = state.pipeline.capture if state.pipeline is not None else None
        if capture is None:
            return JSONResponse({"ok": False, "error": "cattura non attiva"}, 409)
        try:
            db = float(payload.get("db"))
        except (TypeError, ValueError):
            return JSONResponse({"ok": False, "error": f"valore non valido: {payload.get('db')!r}"}, 400)
        db = max(TRIM_MIN_DB, min(TRIM_MAX_DB, db))
        value = capture.set_trim_db(db)
        state.pipeline.config.trim_db = value
        update_settings(trim_db=value)
        return JSONResponse({"ok": True, "trim_db": value})

    @app.post("/api/reset")
    async def reset() -> JSONResponse:
        hub.history.clear()
        hub.last_reject = None
        await hub.broadcast({"type": "reset"})
        return JSONResponse({"ok": True})

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        if not _same_origin(ws.headers.get("origin"), ws.headers.get("host")):
            await ws.close(code=1008)
            return
        await ws.accept()
        hub.clients.add(ws)
        await ws.send_text(
            json.dumps(
                {
                    "type": "hello",
                    "mode": state.mode,
                    "output_mode": state.output_mode,
                    "config": state.config_payload(),
                    "lexicons": state.lexicons.stats,
                    "analyzer": state.analyzer.model_name,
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

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
