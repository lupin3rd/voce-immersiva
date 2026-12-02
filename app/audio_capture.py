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
        self._ready = threading.Event()
        self._trim_db = 0.0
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

    # ---------------------------------------------------------------- ciclo
    def start(self, device: str | None, timeout: float = 4.0) -> bool:
        """Apre il dispositivo e parte. Attende che sia pronto (o in errore)."""
        self.stop()
        stop_event = threading.Event()
        self._stop = stop_event
        self._ready = threading.Event()
        with self._lock:
            self.state = "opening"
            self.error = None
            self.level = 0.0
            self.peak = 0.0
        self._thread = threading.Thread(
            target=self._run, args=(device, stop_event), name="capture", daemon=True
        )
        self._thread.start()
        self._ready.wait(timeout)
        return self.state == "running"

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
                    data = stream.read(CHUNK, exception_on_overflow=False)
                    samples = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
                    if channels > 1:
                        samples = samples.reshape(-1, channels).mean(axis=1)
                    rms = float(np.sqrt(np.mean(samples * samples))) if samples.size else 0.0
                    if rms > 1e-6:
                        for _, other, _, _ in opened:
                            try:
                                other.stop_stream()
                                other.close()
                            except Exception:
                                pass
                        return stream, rate, channels, report_index, report_name
                    opened.append((rms, stream, rate, channels))
                except Exception as exc:  # combinazione non supportata
                    errors.append(f"{rate}Hz/{channels}ch: {type(exc).__name__}: {exc}")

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

    def _run(self, device: str | None, stop_event: threading.Event) -> None:
        module = self._pa()
        pa = None
        stream = None
        try:
            pa = module.PyAudio()
            stream, rate, channels, device_index, device_name = self._open(pa, module, device)
            with self._lock:
                self.rate, self.channels = rate, channels
                self.device = device
                self.device_index = device_index
                self.device_name = device_name
                self.state = "running"
            self._ready.set()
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
                    # attacco immediato, rilascio morbido: il meter non "sfarfalla"
                    self.level = max(rms, self.level * 0.85)
                    self.peak = max(peak, self.peak * 0.98)
                    trim_db = self._trim_db

                if trim_db:
                    samples = np.clip(samples * (10.0 ** (trim_db / 20.0)), -1.0, 1.0)
                self._feed(samples, rate)

        except Exception as exc:  # dispositivo occupato, formato, feed chiuso
            log.warning("cattura interrotta: %s", exc)
            with self._lock:
                self.state = "error"
                self.error = f"{type(exc).__name__}: {exc}"
        finally:
            self._ready.set()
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
                if self.state != "error":
                    self.state = "stopped"
                self.level = 0.0
                self.peak = 0.0
