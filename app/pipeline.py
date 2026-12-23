"""Ponte tra RealtimeSTT e la GUI.

Il recorder gira in un thread dedicato (multiprocessing interno per i modelli),
gli eventi escono da un solo punto: ``emit(event: dict)``. Il server passa una
funzione che li rimette nel loop asyncio con ``call_soon_threadsafe``.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from .asr import GateConfig, WhisperExecutor, judge, unknown_ratio
from .audio_capture import AudioCapture
from .protocol import Event

log = logging.getLogger("voce.pipeline")


@dataclass
class Config:
    model: str = "tiny"
    realtime_model: str = "tiny"
    language: str = "it"
    device: str = "cpu"
    compute_type: str = "int8"
    beam_size: int = 3
    realtime_beam_size: int = 1
    realtime_pause: float = 0.2
    post_speech_silence: float = 0.6
    min_recording: float = 0.3
    vad_sensitivity: float = 0.4
    input_device: str | None = None
    trim_db: float = 0.0
    initial_prompt: str | None = None
    realtime: bool = True
    gate: GateConfig = field(default_factory=GateConfig)


@dataclass
class Stats:
    partial_ms: deque = field(default_factory=lambda: deque(maxlen=20))
    final_ms: deque = field(default_factory=lambda: deque(maxlen=20))
    speech_ms: deque = field(default_factory=lambda: deque(maxlen=20))
    rejected: int = 0

    def add_final(self, final_ms: float, speech_ms: float) -> None:
        self.final_ms.append(final_ms)
        self.speech_ms.append(speech_ms)

    def payload(self) -> dict:
        def avg(values: deque) -> float | None:
            return round(sum(values) / len(values), 1) if values else None

        return {
            "rejected": self.rejected,
            "partial_ms": round(self.partial_ms[-1], 1) if self.partial_ms else None,
            "final_ms": round(self.final_ms[-1], 1) if self.final_ms else None,
            "final_ms_avg": avg(self.final_ms),
            "speech_ms_avg": avg(self.speech_ms),
            # real time factor: quanto tempo di calcolo per secondo di parlato
            "rtf_avg": round((avg(self.final_ms) or 0) / (avg(self.speech_ms) or 1), 2)
            if self.final_ms
            else None,
            "utterances": len(self.final_ms),
        }


def _clean(text: str) -> str:
    return " ".join((text or "").split()).strip()


def _resolve_model(name: str) -> str:
    """Modello incluso nel bundle? Allora usa il percorso locale, offline.

    faster-whisper accetta sia un nome (che scarica da Hugging Face) sia una
    cartella con ``model.bin``. Nel bundle le cartelle di ``tiny`` e ``small``
    ci sono già: cosi' il primo avvio non dipende dalla rete. Per gli altri
    nomi il download al primo avvio è voluto, ma lo si dice invece di lasciare
    l'utente davanti a un avvio lento senza spiegazione.
    """
    from .paths import whisper_model_dir

    if not name:
        return name
    local = whisper_model_dir(name)
    if (local / "model.bin").exists():
        log.info("modello whisper %s dal bundle (%s)", name, local)
        return str(local)
    log.info("modello whisper %s non incluso nel bundle: lo scarico da Hugging Face", name)
    return name


def _quality(meta: dict, unknown: float | None = None) -> dict:
    """I numeri che dicono se credere al testo (li mostra la GUI)."""
    return {
        "no_speech_prob": meta.get("no_speech_prob"),
        "avg_logprob": meta.get("avg_logprob"),
        "compression_ratio": meta.get("compression_ratio"),
        "rms": meta.get("rms"),
        "unknown_ratio": unknown,
    }


def _timings(meta: dict, final_ms: float | None) -> list[dict]:
    """Ritardo di comparsa di ogni parola, in ms dall'inizio della frase.

    Il testo finale arriva tutto insieme alla fine dell'utterance: quindi la
    prima parola di una frase di 5 s compare ~5 s dopo essere stata pronunciata.
    E' il numero che dice se un ASR a blocchi puo' comandare un'immagine.
    """
    words = meta.get("words") or []
    if not words or final_ms is None:
        return []
    audio_s = float(meta.get("audio_seconds") or 0.0)
    out: list[dict] = []
    for w in words:
        start = float(w.get("start") or 0.0)
        end = float(w.get("end") or start)
        delay = final_ms + max(0.0, audio_s - start) * 1000.0
        out.append(
            {
                "w": w.get("w", ""),
                "start": round(start, 3),
                "end": round(end, 3),
                "dur": round(max(0.0, end - start), 3),
                "p": w.get("p"),
                "delay_ms": round(delay, 1),
            }
        )
    return out


class Pipeline:
    """Ciclo di ascolto continuo con callback parziali e finali."""

    def __init__(self, config: Config, emit, lexicon=None, capture_factory=AudioCapture) -> None:
        self.config = config
        self.emit = emit
        self.lexicon = lexicon
        self.capture = None
        self._capture_factory = capture_factory
        self.stats = Stats()
        self.state = "starting"
        self.ready = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._generation = 0
        self._model_lock = threading.Lock()
        self._recorder = None
        self._executor = None
        self._last_partial = ""
        self._last_final = ""
        self._t_start = 0.0
        self._t_stop = 0.0
        self._partial_seen = False
        # ultima coppia di modelli che ha davvero caricato: se il cambio
        # fallisce si torna qui invece di restare in errore per sempre
        self._last_good_models: tuple[str, str] | None = None
        self._model_change_pending = False

    # ------------------------------------------------------------ lifecycle
    def start(self) -> None:
        stop_event, generation = self._next_generation()
        self._thread = threading.Thread(
            target=self._run, args=(stop_event, generation), name="stt", daemon=True
        )
        self._thread.start()

    def _next_generation(self) -> tuple[threading.Event, int]:
        """Nuovo evento di stop + numero di generazione per il thread.

        La generazione serve a non farsi sovrascrivere lo stato da un thread
        vecchio che non e' riuscito a uscire entro il timeout di stop().
        L'evento e' nuovo a ogni generazione, altrimenti un riavvio (cambio
        modello) partirebbe con l'evento gia' settato dallo stop precedente.
        """
        self._generation += 1
        self._stop = threading.Event()
        return self._stop, self._generation

    def stop(self, timeout: float = 8.0) -> None:
        """Chiude il recorder e aspetta che il thread di trascrizione esca.

        Il thread gira su `recorder.text(...)`: la shutdown del recorder lo
        sblocca. Se dopo `timeout` è ancora vivo lo diciamo, invece di fingersi
        chiusi (il thread è daemon, quindi non tiene in vita il processo). La
        chiusura del recorder avviene comunque nel `finally` di `_run`, cosi'
        copre anche lo stop durante il caricamento del modello.
        """
        self._stop.set()
        if self.capture is not None:
            self.capture.stop()
        if self._recorder is not None:
            # RealtimeSTT registra come ERROR (con traceback) il fatto che il suo
            # motore faster-whisper non abbia un close(): e' un difetto noto della
            # libreria, non un guasto nostro, e sporca la chiusura in console.
            # Resta visibile con --verbose, e il livello si ripristina dopo.
            realtime_log = logging.getLogger("realtimestt")
            saved_level = realtime_log.level
            if not logging.getLogger("voce").isEnabledFor(logging.DEBUG):
                realtime_log.setLevel(logging.CRITICAL)
            try:
                self._recorder.shutdown()
            except Exception:
                pass
            finally:
                realtime_log.setLevel(saved_level)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)
            if self._thread.is_alive():
                log.warning("il thread di trascrizione non si e' chiuso entro %.0fs", timeout)
        self._thread = None

    def restart_input(self, device: str | None) -> bool:
        """Cambia dispositivo riavviando solo la cattura, non il recognizer.

        Con ``use_microphone=False`` il modello e il VAD restano vivi: si ferma
        e riparte solo il thread che legge il microfono e alimenta
        ``feed_audio``. E' un cambio quasi istantaneo.

        Ritorna True se la nuova cattura è partita davvero.
        """
        self.config.input_device = device
        self._last_partial = ""
        self._last_final = ""
        self._t_start = 0.0
        self._t_stop = 0.0
        self._partial_seen = False

        capture = self.capture
        if capture is None or self._recorder is None:
            return False  # ancora in caricamento: la userà _run

        try:
            self._recorder.abort()
        except Exception:
            pass
        started = capture.start(device)
        if started:
            self._set_state("listening")
        else:
            status = capture.status()
            self._emit({"type": "error", "message": f"cattura: {status.get('error') or 'non avviata'}"})
            self._set_state("error")
        return started

    def _close_executor(self) -> None:
        """Libera il modello vecchio: CTranslate2 tiene la RAM finche' vive."""
        executor = self._executor
        self._executor = None
        close = getattr(executor, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                log.debug("chiusura dell'executor fallita", exc_info=True)

    def restart_model(self, model: str | None = None, realtime_model: str | None = None) -> None:
        """Ricarica il recognizer con un altro modello whisper.

        E' piu' pesante del cambio microfono: il modello vive dentro il
        recognizer (e nel nostro executor), quindi si chiude tutto e si riapre.
        Il browser resta connesso e vede lo stato `loading` finche' il modello
        nuovo non e' caldo: nessun "sembra bloccato".

        Il lock serializza due cambi ravvicinati (due POST /api/model): senza,
        due thread potrebbero fermare e riavviare la pipeline a incrocio.
        """
        with self._model_lock:
            if model:
                self.config.model = model
            if realtime_model:
                self.config.realtime_model = realtime_model
            self._model_change_pending = True
            self._set_state("loading")
            self.stop()
            self._recorder = None
            self._close_executor()  # obbliga _build_recorder a ricostruirlo
            self._last_partial = ""
            self._last_final = ""
            self._t_start = 0.0
            self._t_stop = 0.0
            self._partial_seen = False
            self.ready = False
            self.start()

    def _emit(self, event: Event) -> None:
        try:
            self.emit(event)
        except Exception:  # pragma: no cover
            log.exception("emit fallito")

    def _set_state(self, state: str) -> None:
        self.state = state
        self._emit({"type": "state", "state": state})

    # ------------------------------------------------------------- recorder
    def _build_recorder(self):
        from RealtimeSTT import AudioToTextRecorder

        cfg = self.config
        model = _resolve_model(cfg.model)
        realtime_model = _resolve_model(cfg.realtime_model)
        # il nostro executor gira in un thread del processo principale: carica il
        # modello e lo riscalda prima di aprire il microfono
        if self._executor is None:
            self._executor = WhisperExecutor(
                model=model,
                device=cfg.device,
                compute_type=cfg.compute_type,
                beam_size=cfg.beam_size,
                language=cfg.language,
                initial_prompt=cfg.initial_prompt,
            )
            self._executor.warmup()

        kwargs = {
            "model": model,
            "realtime_model_type": realtime_model,
            "language": cfg.language,
            "enable_realtime_transcription": cfg.realtime,
            "use_main_model_for_realtime": False,
            "realtime_processing_pause": cfg.realtime_pause,
            "device": cfg.device,
            "compute_type": cfg.compute_type,
            "beam_size": cfg.beam_size,
            "beam_size_realtime": cfg.realtime_beam_size,
            "silero_sensitivity": cfg.vad_sensitivity,
            "post_speech_silence_duration": cfg.post_speech_silence,
            "min_length_of_recording": cfg.min_recording,
            "use_microphone": False,
            "level": logging.WARNING,
            "no_log_file": True,
            "spinner": False,
            "ensure_sentence_starting_uppercase": True,
            "ensure_sentence_ends_with_period": False,
            "transcription_executor": self._executor,
            "final_transcription_word_timestamps": True,
            "on_vad_start": self._on_vad_start,
            "on_vad_stop": self._on_vad_stop,
            "on_realtime_transcription_update": self._on_partial,
            "on_realtime_transcription_stabilized": self._on_stable,
        }
        if cfg.initial_prompt:
            kwargs["initial_prompt"] = cfg.initial_prompt
        return AudioToTextRecorder(**kwargs)

    def _run(self, stop_event: threading.Event, generation: int) -> None:
        recorder = None
        capture = None
        try:
            self._set_state("loading")
            recorder = self._build_recorder()
            if stop_event.is_set() or generation != self._generation:
                return  # stop (o riavvio) richiesto durante il caricamento
            self._last_good_models = (self.config.model, self.config.realtime_model)
            if self._model_change_pending:
                # il modello nuovo e' caricato: solo ora la scelta si puo' salvare
                self._model_change_pending = False
                self._emit(
                    {
                        "type": "model_ready",
                        "model": self.config.model,
                        "realtime_model": self.config.realtime_model,
                    }
                )
            self._recorder = recorder
            capture = self._capture_factory(recorder.feed_audio)
            self.capture = capture
            capture.set_trim_db(self.config.trim_db)
            started = capture.start(self.config.input_device)
            if not started and self.config.input_device is not None:
                # il dispositivo salvato non c'è più (scheda scollegata): meglio
                # partire dal predefinito che restare in errore
                failed = self.config.input_device
                status = capture.status()
                log.warning(
                    "dispositivo salvato non disponibile (%s: %s); uso il predefinito",
                    failed,
                    status.get("error"),
                )
                self._emit(
                    {
                        "type": "warning",
                        "message": (
                            f"dispositivo non disponibile ({failed}): uso il predefinito. "
                            "Scegline un altro nel pannello audio."
                        ),
                    }
                )
                self.config.input_device = None
                started = capture.start(None)
            self.ready = True
            if started:
                self._set_state("listening")
            else:
                status = capture.status()
                self._emit(
                    {"type": "error", "message": f"cattura: {status.get('error') or 'non avviata'}"}
                )
                self._set_state("error")
            while not stop_event.is_set():
                recorder.text(self._on_final)
        except Exception as exc:  # pragma: no cover - dipende dall'hardware
            log.exception("pipeline interrotta")
            if generation == self._generation:
                self._emit({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
                if self._fallback_model(type(exc).__name__, str(exc)):
                    self.start()  # riparte col modello che funzionava
                else:
                    self._model_change_pending = False
                    self._set_state("error")
        finally:
            if capture is not None:
                capture.stop()
                if self.capture is capture:
                    self.capture = None
            # il recorder appartiene a questo thread: chiuderlo qui copre anche
            # lo stop durante il caricamento, quando `_recorder` non era ancora
            # assegnato e stop() non poteva sbloccarlo
            if generation == self._generation:
                self.ready = False
                if self._recorder is recorder:
                    self._recorder = None
            if recorder is not None:
                try:
                    recorder.shutdown()
                except Exception:
                    pass

    def _fallback_model(self, error_name: str, error_text: str) -> bool:
        """Il modello nuovo non carica: si torna all'ultima coppia che funzionava."""
        good = self._last_good_models
        if not self._model_change_pending or good is None:
            return False
        if (self.config.model, self.config.realtime_model) == good:
            return False
        self.config.model, self.config.realtime_model = good
        self._close_executor()  # butta via l'eventuale executor a meta'
        self._emit(
            {
                "type": "model_fallback",
                "model": good[0],
                "realtime_model": good[1],
                "message": (
                    f"modello non caricato ({error_name}: {error_text}): "
                    f"torno a {good[0]} / {good[1]}"
                ),
            }
        )
        return True

    # ------------------------------------------------------------ callbacks
    def _on_vad_start(self) -> None:
        self._t_start = time.monotonic()
        self._partial_seen = False
        self._last_partial = ""
        # frase nuova: la stessa frase detta due volte deve uscire due volte
        self._last_final = ""
        self._set_state("recording")

    def _on_vad_stop(self) -> None:
        self._t_stop = time.monotonic()
        self._set_state("transcribing")

    def _on_partial(self, text: str) -> None:
        text = _clean(text)
        if not text or text == self._last_partial:
            return
        self._last_partial = text
        elapsed = (time.monotonic() - self._t_start) * 1000 if self._t_start else None
        # metrica utile: quanto ci mette il PRIMO testo a comparire, non
        # quanto e' passato dall'inizio della frase all'ultimo aggiornamento
        if elapsed is not None and not self._partial_seen:
            self._partial_seen = True
            self.stats.partial_ms.append(elapsed)
        self._emit(
            {
                "type": "partial",
                "text": text,
                "since_start_ms": round(elapsed, 1) if elapsed else None,
                "metrics": self.stats.payload(),
            }
        )

    def _on_stable(self, text: str) -> None:
        text = _clean(text)
        if text and text != self._last_partial:
            self._last_partial = text
            self._emit(
                {"type": "partial", "text": text, "stabilized": True, "metrics": self.stats.payload()}
            )

    def _on_final(self, text: str) -> None:
        text = _clean(text)
        meta = getattr(self._recorder, "last_transcription_metadata", None) or {}
        now = time.monotonic()
        final_ms = (now - self._t_stop) * 1000 if self._t_stop else None
        speech_ms = (self._t_stop - self._t_start) * 1000 if self._t_stop and self._t_start else None

        unknown = None
        if self.lexicon is not None and text:
            unknown = unknown_ratio(text, self.lexicon, self.config.gate.unknown_zipf)
        ok, reason = judge(text, meta, self.config.gate, unknown)
        if not ok:
            self.stats.rejected += 1
            self._emit(
                {
                    "type": "rejected",
                    "text": text,
                    "reason": reason,
                    "metric": _quality(meta, unknown),
                    "metrics": self.stats.payload(),
                }
            )
            self._set_state("listening")
            return

        if not text or text == self._last_final:
            self._set_state("listening")
            return
        self._last_final = text

        if final_ms is not None and speech_ms is not None:
            self.stats.add_final(final_ms, speech_ms)
        timings = _timings(meta, final_ms)
        self._emit(
            {
                "type": "final",
                "text": text,
                "final_ms": round(final_ms, 1) if final_ms is not None else None,
                "speech_ms": round(speech_ms, 1) if speech_ms is not None else None,
                "timings": timings,
                "quality": _quality(meta, unknown),
                "words": [],
                "metrics": self.stats.payload(),
            }
        )
        self._set_state("listening")


# --------------------------------------------------------------------- demo
DEMO_SCRIPT = """
La notte era fredda e il tavolo di legno scricchiolava sotto il peso dei bicchieri.
Ho paura, non voglio restare qui da sola con questa luce addosso.
I bambini correvano felici verso il fuoco, gridando il nome di mia madre.
Nessuno sapeva che il treno sarebbe arrivato alle tre del mattino.
""".strip()


def run_demo(emit, script: str = DEMO_SCRIPT, delay: float = 0.18, loop: bool = True) -> None:
    """Simula il flusso del recognizer (per sviluppare la GUI senza microfono)."""

    def runner() -> None:
        stats = Stats()
        sentences = [s.strip() for s in script.split(".") if s.strip()]
        while True:
            for index, sentence in enumerate(sentences):
                words = sentence.split()
                partial: list[str] = []
                emit({"type": "state", "state": "recording"})
                for word in words:
                    partial.append(word)
                    since_start = len(partial) * delay * 1000
                    if len(partial) == 1:
                        stats.partial_ms.append(since_start)
                    emit(
                        {
                            "type": "partial",
                            "text": " ".join(partial),
                            "since_start_ms": since_start,
                            "metrics": stats.payload(),
                        }
                    )
                    time.sleep(delay)
                speech_ms = len(words) * delay * 1000
                final_ms = 480 + 26 * len(words)

                # ogni tanto simula uno scarto del filtro: serve a vedere la GUI
                if index % 4 == 3:
                    stats.rejected += 1
                    emit(
                        {
                            "type": "rejected",
                            "text": "sottotitoli a cura di",
                            "reason": "probabile silenzio (p_no_speech 0.88)",
                            "metric": {
                                "no_speech_prob": 0.88,
                                "avg_logprob": -0.74,
                                "compression_ratio": 1.1,
                                "rms": 0.0021,
                            },
                            "metrics": stats.payload(),
                        }
                    )
                    time.sleep(0.6)
                    continue

                stats.add_final(final_ms, speech_ms)
                timings = []
                for i, word in enumerate(words):
                    start = i * delay
                    timings.append(
                        {
                            "w": word,
                            "start": round(start, 3),
                            "end": round(start + delay, 3),
                            "dur": round(delay, 3),
                            "p": 0.9,
                            "delay_ms": round(final_ms + max(0.0, speech_ms / 1000 - start) * 1000, 1),
                        }
                    )
                emit(
                    {
                        "type": "final",
                        "text": " ".join(partial) + ".",
                        "final_ms": final_ms,
                        "speech_ms": speech_ms,
                        "timings": timings,
                        "quality": {
                            "no_speech_prob": 0.02,
                            "avg_logprob": -0.31,
                            "compression_ratio": 1.4,
                            "rms": 0.06,
                        },
                        "words": [],
                        "metrics": stats.payload(),
                    }
                )
                emit({"type": "state", "state": "listening"})
                time.sleep(1.2)
            if not loop:
                return

    threading.Thread(target=runner, name="demo", daemon=True).start()
