"""Dispositivi di ingresso audio disponibili (PyAudio / PortAudio).

Serve alla GUI per scegliere il microfono giusto quando si attacca una scheda
USB: su Windows lo stesso dispositivo compare piu' volte (MME, DirectSound,
WASAPI), per cui l'host API fa parte dell'etichetta. L'indice e' quello che
``AudioToTextRecorder(input_device_index=...)`` si aspetta.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class InputDevice:
    index: int
    name: str
    channels: int
    sample_rate: int
    host_api: int
    host_api_name: str
    default: bool

    def as_dict(self) -> dict:
        return asdict(self)

    def label(self) -> str:
        """Etichetta per la GUI: nome, host API, canali e frequenza."""
        tag = f"{self.name} · {self.host_api_name}"
        if self.default:
            tag = f"{tag} (predefinito)"
        return f"{tag} · {self.channels}ch {self.sample_rate} Hz"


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
            devices.append(
                InputDevice(
                    index=index,
                    name=str(info.get("name") or f"dispositivo {index}"),
                    channels=channels,
                    sample_rate=int(info.get("defaultSampleRate") or 0),
                    host_api=host_api,
                    host_api_name=host_name,
                    default=index == default_index,
                )
            )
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
