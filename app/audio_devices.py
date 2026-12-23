"""Dispositivi di ingresso audio disponibili (PyAudio / PortAudio).

Serve alla GUI per scegliere il microfono giusto quando si attacca una scheda
USB: su Windows lo stesso dispositivo compare piu' volte (MME, DirectSound,
WASAPI), per cui l'host API fa parte dell'etichetta. L'indice e' quello che
``AudioToTextRecorder(input_device_index=...)`` si aspetta.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class InputDevice:
    index: int
    name: str
    channels: int
    sample_rate: int
    host_api: int
    host_api_name: str
    default: bool
    recommended: bool = True
    note: str = ""
    key: str = ""

    def as_dict(self) -> dict:
        return asdict(self)

    def label(self) -> str:
        """Etichetta per la GUI: nome, host API, canali e frequenza."""
        tag = f"{self.name} · {self.host_api_name}"
        if self.default:
            tag = f"{tag} (predefinito)"
        if self.note:
            tag = f"{tag} — {self.note}"
        return f"{tag} · {self.channels}ch {self.sample_rate} Hz"


def device_key(name: str, host_api_name: str) -> str:
    """Identificatore stabile: l'indice ALSA cambia, il nome no."""
    return f"{host_api_name}|{name}"


def _host_name(pa, info: dict) -> str:
    try:
        host = int(info.get("hostApi") or 0)
        return str(pa.get_host_api_info_by_index(host).get("name") or "")
    except Exception:
        return ""


def resolve_device(pa, key: str) -> int | None:
    """Trova l'indice corrente di un dispositivo dato il suo ``key``."""
    for index in range(pa.get_device_count()):
        info = pa.get_device_info_by_index(index)
        if int(info.get("maxInputChannels") or 0) < 1:
            continue
        if device_key(str(info.get("name") or ""), _host_name(pa, info)) == key:
            return index
    return None


def pipewire_active() -> bool:
    """True se PipeWire/PulseAudio sta gestendo l'audio (Linux).

    Sotto PipeWire le voci ALSA ``hw:`` sono già occupate dal mixer: aprirle
    direttamente si blocca o fallisce, e il recognizer ripiega sul default.
    """
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and (Path(runtime) / "pipewire-0").exists():
        return True
    return bool(os.environ.get("PULSE_SERVER"))


def list_input_devices(pyaudio_module=None) -> list[InputDevice]:
    """Elenca solo i dispositivi con almeno un canale di ingresso.

    Accetta un modulo PyAudio alternativo per i test (nessun hardware richiesto).
    Qualsiasi errore di PortAudio viene propagato: chi chiama decide se la GUI
    deve mostrare un messaggio invece di una lista vuota silenziosa.
    """
    if pyaudio_module is None:
        import pyaudio as pyaudio_module

    pa = pyaudio_module.PyAudio()
    try:
        try:
            default_index = int(pa.get_default_input_device_info()["index"])
        except Exception:  # nessun ingresso predefinito (o driver assente)
            default_index = -1

        pipewire = pipewire_active()
        devices: list[InputDevice] = []
        for index in range(pa.get_device_count()):
            info = pa.get_device_info_by_index(index)
            channels = int(info.get("maxInputChannels") or 0)
            if channels < 1:
                continue
            host_api = int(info.get("hostApi") or 0)
            try:
                host_name = str(pa.get_host_api_info_by_index(host_api).get("name") or "")
            except Exception:
                host_name = ""
            name = str(info.get("name") or f"dispositivo {index}")
            raw_hw = "hw:" in name
            base = name.split(":")[0].strip().lower()
            virtual = host_name == "ALSA" and (raw_hw or base in _VIRTUAL_ALSA)
            if pipewire and virtual:
                recommended = False
                note = (
                    "accesso diretto ALSA: sotto PipeWire può essere occupato o muto"
                    if raw_hw
                    else "plugin ALSA virtuale: sotto PipeWire spesso senza segnale"
                )
            else:
                recommended = True
                note = ""
            devices.append(
                InputDevice(
                    index=index,
                    name=name,
                    channels=channels,
                    sample_rate=int(info.get("defaultSampleRate") or 0),
                    host_api=host_api,
                    host_api_name=host_name,
                    default=index == default_index,
                    key=device_key(name, host_name),
                    recommended=recommended,
                    note=note,
                )
            )
        # i dispositivi consigliati (default/pulse) in cima alla lista della GUI
        devices.sort(key=lambda d: (not d.recommended, d.index))
        return devices
    finally:
        pa.terminate()


def describe(index: int | None, devices: list[InputDevice]) -> dict | None:
    """Trova il dispositivo selezionato (o ``None`` per il predefinito)."""
    if index is None:
        return None
    for device in devices:
        if device.index == index:
            return device.as_dict()
    return None


# ------------------------------------------------------------------ probe
@dataclass(frozen=True)
class ProbeAttempt:
    """Un tentativo di apertura: frequenza, canali, esito, livello."""

    rate: int
    channels: int
    ok: bool
    rms: float | None = None
    rms_channels: list[float] | None = None
    error: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Probe:
    index: int
    ok: bool
    attempts: list[ProbeAttempt]

    @property
    def best(self) -> ProbeAttempt | None:
        return next((a for a in self.attempts if a.ok), None)

    @property
    def mono_ok(self) -> bool:
        return any(a.ok and a.channels == 1 for a in self.attempts)

    @property
    def has_signal(self) -> bool:
        return any(a.ok and (a.rms or 0.0) > 1e-6 for a in self.attempts)

    def as_dict(self) -> dict:
        return {
            "index": self.index,
            "ok": self.ok,
            "mono_ok": self.mono_ok,
            "has_signal": self.has_signal,
            "best": self.best.as_dict() if self.best else None,
            "attempts": [a.as_dict() for a in self.attempts],
        }


_VIRTUAL_ALSA = {
    "sysdefault", "lavrate", "samplerate", "speexrate", "speex",
    "upmix", "vdownmix", "dmix", "dsnoop", "null", "jack", "oss",
    "a52", "iec958", "hdmi", "modem", "phoneline",
}

PROBE_CHUNK = 1024


def _rms_int16(data: bytes) -> float:
    import numpy as np

    samples = np.frombuffer(data, dtype=np.int16)
    if samples.size == 0:
        return 0.0
    return round(float(np.sqrt(np.mean((samples / 32768.0) ** 2))), 5)


def _rms_channels_int16(data: bytes, channels: int) -> list[float]:
    """Livello per canale: serve a capire se il mic sta sull'ingresso A o B."""
    import numpy as np

    samples = np.frombuffer(data, dtype=np.int16)
    usable = (samples.size // channels) * channels
    if usable == 0:
        return [0.0] * channels
    frames = samples[:usable].reshape(-1, channels).astype(np.float32) / 32768.0
    return [round(float(np.sqrt(np.mean(frames[:, c] ** 2))), 5) for c in range(channels)]


def probe_input_device(target: int | str, pyaudio_module=None) -> Probe:
    """Prova ad aprire davvero il dispositivo, a varie frequenze e canali.

    Serve a scoprire **prima** di avviare il recognizer se la scheda USB accetta
    mono a 16 kHz (quello che RealtimeSTT apre) o solo, per esempio, stereo a
    48 kHz. Ogni combinazione legge un chunk: un dispositivo occupato da
    PipeWire fallisce qui invece di far ripiegare il recognizer sul default.
    """
    if pyaudio_module is None:
        import pyaudio as pyaudio_module

    pa = pyaudio_module.PyAudio()
    attempts: list[ProbeAttempt] = []
    try:
        if isinstance(target, str):
            index = resolve_device(pa, target)
            if index is None:
                return Probe(-1, False, [ProbeAttempt(0, 0, False, error=f"dispositivo non trovato: {target}")])
        else:
            index = target
        try:
            info = pa.get_device_info_by_index(index)
        except Exception as exc:
            return Probe(index, False, [ProbeAttempt(0, 0, False, error=str(exc))])

        max_channels = max(1, int(info.get("maxInputChannels") or 0))
        default_rate = int(info.get("defaultSampleRate") or 48000)
        rates = []
        for rate in (16000, default_rate, 48000, 44100):
            if rate and rate not in rates:
                rates.append(rate)
        channels = ([2] if max_channels >= 2 else []) + [1]

        for ch in channels:
            for rate in rates:
                try:
                    stream = pa.open(
                        format=pyaudio_module.paInt16,
                        channels=ch,
                        rate=rate,
                        input=True,
                        frames_per_buffer=PROBE_CHUNK,
                        input_device_index=index,
                        start=False,
                    )
                    stream.start_stream()
                    data = stream.read(PROBE_CHUNK, exception_on_overflow=False)
                    stream.stop_stream()
                    stream.close()
                    attempts.append(
                        ProbeAttempt(
                            rate,
                            ch,
                            bool(data),
                            rms=_rms_int16(data),
                            rms_channels=_rms_channels_int16(data, ch) if ch > 1 else None,
                        )
                    )
                except Exception as exc:
                    attempts.append(
                        ProbeAttempt(rate, ch, False, error=f"{type(exc).__name__}: {exc}")
                    )
        ok = any(a.ok for a in attempts)
        return Probe(index, ok, attempts)
    finally:
        pa.terminate()


def _probe_worker(target: int | str, queue) -> None:
    """Target del processo di probe: isola un'apertura che può bloccarsi."""
    try:
        queue.put(probe_input_device(target))
    except Exception as exc:
        queue.put(Probe(-1, False, [ProbeAttempt(0, 0, False, error=f"{type(exc).__name__}: {exc}")]))


def probe_input_device_safe(target: int | str, timeout: float = 6.0) -> Probe:
    """Come ``probe_input_device``, ma in un processo figlio uccidibile.

    Aprire una voce ALSA ``hw:`` occupata da PipeWire può bloccare dentro
    PortAudio: un timeout in un thread non basta (la C-call non si interrompe),
    quindi il probe gira in un processo separato che viene terminato.
    """
    import multiprocessing as mp

    ctx = mp.get_context("spawn")
    queue = ctx.Queue()
    proc = ctx.Process(target=_probe_worker, args=(target, queue), daemon=True)
    proc.start()
    proc.join(timeout)

    if proc.is_alive():
        proc.terminate()
        proc.join(1.0)
        if proc.is_alive():
            proc.kill()
            proc.join(1.0)
        return Probe(
            -1,
            False,
            [ProbeAttempt(0, 0, False, error=f"timeout dopo {timeout:.0f}s: dispositivo bloccato o occupato")],
        )

    try:
        # non get_nowait: dopo la join il feeder della coda puo' non aver
        # ancora consegnato il risultato (falso "probe terminato senza risultato")
        return queue.get(timeout=1.0)
    except Exception:
        return Probe(-1, False, [ProbeAttempt(0, 0, False, error="probe terminato senza risultato")])
