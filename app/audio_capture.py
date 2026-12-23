"""Captura audio nel processo principale: livello, trim, alimentazione del recognizer.

Perché non usare il microfono di RealtimeSTT: il suo worker apre sempre mono a
16 kHz, su qualsiasi errore ripiega in silenzio sul dispositivo predefinito e
non espone il livello. Qui:

- apriamo il dispositivo con fallback (16 kHz mono, frequenza nativa mono, poi
  stereo) e facciamo il downmix noi;
- applichiamo il **trim** (guadagno in dB) prima di alimentare VAD e ASR;
- calcoliamo il **livello** RMS/picco per il meter della GUI;
- cambiamo dispositivo riavviando solo questo thread, non il recognizer.

L'audio viene passato a ``recorder.feed_audio(samples, rate)`` (``use_microphone=False``).
"""

from __future__ import annotations

import logging
import math
import threading

import numpy as np

from .audio_devices import resolve_device

log = logging.getLogger("voce.capture")

CHUNK = 1024
TRIM_MIN_DB = -24.0
TRIM_MAX_DB = 24.0
_SILENCE = 1e-6


def dbfs(value: float) -> float:
    """Livello in dBFS, tagliato a -60 per non disegnare barre a -infinito."""
    return round(max(-60.0, 20.0 * math.log10(max(value, _SILENCE))), 1)


class AudioCapture:
    """Legge il microfono in un thread e lo consegna a ``feed``."""

    def __init__(self, feed, pyaudio_module=None) -> None:
        self._feed = feed
        self._pa_module = pyaudio_module
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._trim_db = 0.0
        # ogni start() e' una generazione: il thread vecchio non deve poter
        # scrivere lo stato (o azzerare il livello) di quello nuovo
        self._generation = 0
        self.state = "stopped"  # stopped | opening | running | error
        self.error: str | None = None
        self.device: str | None = None
        self.device_index: int | None = None
        self.device_name: str | None = None
        self.rate = 0
        self.channels = 0
        self.level = 0.0
        self.peak = 0.0

    # ------------------------------------------------------------ controllo
    def set_trim_db(self, db: float) -> float:
        value = max(TRIM_MIN_DB, min(TRIM_MAX_DB, float(db)))
        with self._lock:
            self._trim_db = value
        return value

    @property
    def trim_db(self) -> float:
        with self._lock:
            return self._trim_db

    def status(self) -> dict:
        with self._lock:
            return {
                "state": self.state,
                "error": self.error,
                "level": round(self.level, 5),
                "peak": round(self.peak, 5),
                "dbfs": dbfs(self.level),
                "peak_dbfs": dbfs(self.peak),
                "rate": self.rate,
                "channels": self.channels,
                "device": self.device,
                "device_index": self.device_index,
                "device_name": self.device_name,
                "trim_db": self._trim_db,
            }

    def _set(self, generation: int, **fields) -> bool:
        """Aggiorna i campi solo se questo thread e' ancora quello corrente."""
        with self._lock:
            if generation != self._generation:
                return False
            for key, value in fields.items():
                setattr(self, key, value)
            return True

    # ---------------------------------------------------------------- ciclo
    def start(self, device: str | None, timeout: float = 4.0) -> bool:
        """Apre il dispositivo e parte. Attende che sia pronto (o in errore)."""
        self.stop()
        stop_event = threading.Event()
        ready = threading.Event()
        self._stop = stop_event
        self._generation += 1
        generation = self._generation
        with self._lock:
            self.state = "opening"
            self.error = None
            self.level = 0.0
            self.peak = 0.0
        thread = threading.Thread(
            target=self._run,
            args=(device, stop_event, ready, generation),
            name="capture",
            daemon=True,
        )
        self._thread = thread
        thread.start()
        was_ready = ready.wait(timeout)
        if was_ready and self.status()["state"] == "running":
            return True
        if not was_ready:
            # timeout: non lasciare un thread che apre il device a sorpresa
            stop_event.set()
            thread.join(timeout=1.0)
            with self._lock:
                if generation == self._generation and self.state == "opening":
                    self.state = "error"
                    self.error = f"timeout: dispositivo non pronto entro {timeout:.0f}s"
        return False

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
            if thread.is_alive():
                log.warning("thread di cattura non fermato entro %.0fs", timeout)
        self._thread = None
        with self._lock:
            if self.state != "error":
                self.state = "stopped"
            self.level = 0.0
            self.peak = 0.0

    # ------------------------------------------------------------- interno
    def _pa(self):
        if self._pa_module is None:
            import pyaudio as module

            return module
        return self._pa_module

    def _open(self, pa, module, device: str | None):
        """Sceglie la combinazione che *produce segnale*, non solo che si apre.

        Molte schede USB aprono un PCM mono a 16 kHz che restituisce solo zeri:
        se ci si ferma alla prima apertura si registra silenzio. Si preferisce
        lo stereo (downmix) e si scartano le combinazioni mute.
        """
        index = None
        info = None
        if device:
            index = resolve_device(pa, device)
            if index is None:
                raise RuntimeError(f"dispositivo non trovato: {device}")
            info = pa.get_device_info_by_index(index)
        else:
            try:
                info = pa.get_default_input_device_info()
            except Exception:
                info = None
        report_index = int(info["index"]) if info and info.get("index") is not None else index
        report_name = str(info.get("name") or "") if info else ""
        max_channels = max(1, int(info.get("maxInputChannels") or 0)) if info else 1
        default_rate = int(info.get("defaultSampleRate") or 48000) if info else 48000

        rates: list[int] = []
        for rate in (16000, default_rate, 48000, 44100):
            if rate and rate not in rates:
                rates.append(rate)
        # stereo prima del mono: le schede USB spesso hanno il mono rotto
        channels_list = ([2] if max_channels >= 2 else []) + [1]

        errors: list[str] = []
        opened: list[tuple[float, object, int, int]] = []
        for channels in channels_list:
            for rate in rates:
                try:
                    stream = pa.open(
                        format=module.paInt16,
                        channels=channels,
                        rate=rate,
                        input=True,
                        frames_per_buffer=CHUNK,
                        input_device_index=index,
                    )
                except Exception as exc:  # combinazione non supportata
                    errors.append(f"{rate}Hz/{channels}ch: {type(exc).__name__}: {exc}")
                    continue
                try:
                    data = stream.read(CHUNK, exception_on_overflow=False)
                    samples = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
                    if channels > 1:
                        samples = samples.reshape(-1, channels).mean(axis=1)
                    rms = float(np.sqrt(np.mean(samples * samples))) if samples.size else 0.0
                except Exception as exc:  # stream aperto ma non leggibile: chiuderlo
                    try:
                        stream.stop_stream()
                        stream.close()
                    except Exception:
                        pass
                    errors.append(f"{rate}Hz/{channels}ch: {type(exc).__name__}: {exc}")
                    continue
                if rms > 1e-6:
                    for _, other, _, _ in opened:
                        try:
                            other.stop_stream()
                            other.close()
                        except Exception:
                            pass
                    return stream, rate, channels, report_index, report_name
                opened.append((rms, stream, rate, channels))

        if opened:
            # stanza silenziosa (o ingresso muto): usa la prima combinazione
            # aperta, che con l'ordine stereo-first è la più affidabile.
            rms, stream, rate, channels = opened[0]
            log.warning(
                "nessuna combinazione con segnale (rms max %.5f); uso %s Hz %sch",
                max(o[0] for o in opened), rate, channels,
            )
            for _, other, _, _ in opened[1:]:
                try:
                    other.stop_stream()
                    other.close()
                except Exception:
                    pass
            return stream, rate, channels, report_index, report_name
        raise RuntimeError("; ".join(errors[:4]) or "nessuna combinazione apribile")

    def _run(
        self,
        device: str | None,
        stop_event: threading.Event,
        ready: threading.Event,
        generation: int,
    ) -> None:
        pa = None
        stream = None
        try:
            module = self._pa()
            pa = module.PyAudio()
            stream, rate, channels, device_index, device_name = self._open(pa, module, device)
            if not self._set(
                generation,
                rate=rate,
                channels=channels,
                device=device,
                device_index=device_index,
                device_name=device_name,
                state="running",
            ):
                return  # una cattura piu' nuova ha gia' preso il posto
            ready.set()
            log.info(
                "cattura: %s (indice %s) a %s Hz, %sch",
                device_name or device or "predefinito",
                device_index,
                rate,
                channels,
            )

            while not stop_event.is_set():
                data = stream.read(CHUNK, exception_on_overflow=False)
                samples = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
                if channels > 1:
                    samples = samples.reshape(-1, channels).mean(axis=1)

                rms = float(np.sqrt(np.mean(samples * samples))) if samples.size else 0.0
                peak = float(np.max(np.abs(samples))) if samples.size else 0.0
                with self._lock:
                    if generation == self._generation:
                        # attacco immediato, rilascio morbido: il meter non "sfarfalla"
                        self.level = max(rms, self.level * 0.85)
                        self.peak = max(peak, self.peak * 0.98)
                    trim_db = self._trim_db

                if trim_db:
                    samples = np.clip(samples * (10.0 ** (trim_db / 20.0)), -1.0, 1.0)
                self._feed(samples, rate)

        except Exception as exc:  # dispositivo occupato, formato, feed chiuso
            log.warning("cattura interrotta: %s", exc)
            self._set(generation, state="error", error=f"{type(exc).__name__}: {exc}")
        finally:
            ready.set()
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            if pa is not None:
                try:
                    pa.terminate()
                except Exception:
                    pass
            with self._lock:
                if generation == self._generation:
                    if self.state != "error":
                        self.state = "stopped"
                    self.level = 0.0
                    self.peak = 0.0
