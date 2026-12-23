"""Enumerazione dei dispositivi di ingresso: filtro, default, etichetta.

Nessuna scheda audio richiesta: si inietta un finto modulo PyAudio.
"""

from app.audio_devices import InputDevice, describe, list_input_devices


class FakePyAudio:
    def __init__(self, devices, default_index=1, host_apis=None):
        self._devices = devices
        self._default = default_index
        self._hosts = host_apis or {0: "ALSA", 1: "PulseAudio"}
        self.terminated = False

    def PyAudio(self):
        return self

    def get_device_count(self):
        return len(self._devices)

    def get_device_info_by_index(self, index):
        return self._devices[index]

    def get_host_api_info_by_index(self, index):
        return {"name": self._hosts.get(index, "")}

    def get_default_input_device_info(self):
        if self._default is None:
            raise OSError("nessun ingresso")
        return self._devices[self._default]

    def terminate(self):
        self.terminated = True


DEVICES = [
    {"index": 0, "name": "Altoparlanti", "maxInputChannels": 0,
     "defaultSampleRate": 44100.0, "hostApi": 0},
    {"index": 1, "name": "Microfono interno", "maxInputChannels": 1,
     "defaultSampleRate": 48000.0, "hostApi": 0},
    {"index": 2, "name": "Scarlett 2i2 USB", "maxInputChannels": 2,
     "defaultSampleRate": 44100.0, "hostApi": 1},
]


def test_only_input_devices_listed() -> None:
    fake = FakePyAudio(DEVICES, default_index=1)
    devices = list_input_devices(fake)
    assert [d.name for d in devices] == ["Microfono interno", "Scarlett 2i2 USB"]


def test_default_is_marked_and_others_are_not() -> None:
    devices = list_input_devices(FakePyAudio(DEVICES, default_index=2))
    assert [d.default for d in devices] == [False, True]


def test_host_api_name_is_resolved() -> None:
    devices = list_input_devices(FakePyAudio(DEVICES, default_index=1))
    assert devices[1].host_api == 1
    assert devices[1].host_api_name == "PulseAudio"


def test_terminate_is_always_called() -> None:
    fake = FakePyAudio(DEVICES, default_index=1)
    list_input_devices(fake)
    assert fake.terminated is True


def test_missing_default_does_not_raise() -> None:
    devices = list_input_devices(FakePyAudio(DEVICES, default_index=None))
    assert all(not d.default for d in devices)
    assert len(devices) == 2


def test_label_contains_host_api_and_specs() -> None:
    device = InputDevice(2, "Scarlett 2i2 USB", 2, 44100, 1, "WASAPI", True)
    label = device.label()
    assert "Scarlett" in label and "WASAPI" in label
    assert "2ch" in label and "44100" in label and "predefinito" in label


def test_describe_none_and_unknown() -> None:
    devices = list_input_devices(FakePyAudio(DEVICES, default_index=1))
    assert describe(None, devices) is None
    assert describe(99, devices) is None
    assert describe(2, devices)["name"] == "Scarlett 2i2 USB"


# ------------------------------------------------------- annotazione hw/PipeWire
def test_hw_devices_are_not_recommended_under_pipewire(monkeypatch) -> None:
    import app.audio_devices as ad

    monkeypatch.setattr(ad, "pipewire_active", lambda: True)
    devices = [
        {"index": 0, "name": "FastTrack Pro: USB Audio (hw:2,1)", "maxInputChannels": 2,
         "defaultSampleRate": 44100.0, "hostApi": 0},
        {"index": 1, "name": "pulse", "maxInputChannels": 32,
         "defaultSampleRate": 44100.0, "hostApi": 0},
    ]
    out = ad.list_input_devices(FakePyAudio(devices, default_index=1))
    hw = next(d for d in out if "hw:" in d.name)
    pulse = next(d for d in out if d.name == "pulse")
    assert hw.recommended is False
    assert "PipeWire" in hw.note
    assert pulse.recommended is True and pulse.note == ""


def test_hw_devices_recommended_without_pipewire(monkeypatch) -> None:
    import app.audio_devices as ad

    monkeypatch.setattr(ad, "pipewire_active", lambda: False)
    devices = [
        {"index": 0, "name": "Scheda (hw:1,0)", "maxInputChannels": 2,
         "defaultSampleRate": 48000.0, "hostApi": 0},
    ]
    out = ad.list_input_devices(FakePyAudio(devices, default_index=0))
    assert out[0].recommended is True and out[0].note == ""


# ------------------------------------------------------------------- probe
class FakeStream:
    def __init__(self, channels: int) -> None:
        self.channels = channels

    def start_stream(self) -> None:
        pass

    def read(self, frames: int, exception_on_overflow: bool = False) -> bytes:
        return b"\x01\x00" * frames * self.channels

    def stop_stream(self) -> None:
        pass

    def close(self) -> None:
        pass


class FakeProbePyAudio:
    paInt16 = 8

    def __init__(self, ok_channels=(1,)) -> None:
        self.ok_channels = ok_channels
        self.device = {"maxInputChannels": 2, "defaultSampleRate": 48000.0}

    def PyAudio(self):
        return self

    def get_device_info_by_index(self, index):
        return self.device

    def open(self, **kwargs):
        channels = kwargs["channels"]
        if channels not in self.ok_channels:
            raise OSError(f"invalid number of channels {channels}")
        return FakeStream(channels)

    def terminate(self) -> None:
        pass


def test_probe_reports_mono_ok() -> None:
    from app.audio_devices import probe_input_device

    result = probe_input_device(0, FakeProbePyAudio(ok_channels=(1,)))
    assert result.ok is True
    assert result.mono_ok is True
    assert result.best is not None and result.best.channels == 1
    # i tentativi stereo devono risultare falliti, non ignorati
    assert any(not a.ok and a.channels == 2 for a in result.attempts)


def test_probe_detects_stereo_only_device() -> None:
    from app.audio_devices import probe_input_device

    result = probe_input_device(0, FakeProbePyAudio(ok_channels=(2,)))
    assert result.ok is True
    assert result.mono_ok is False
    assert result.best is not None and result.best.channels == 2
    assert result.best.rms_channels is not None and len(result.best.rms_channels) == 2


def test_probe_reports_unusable_device() -> None:
    from app.audio_devices import probe_input_device

    result = probe_input_device(0, FakeProbePyAudio(ok_channels=()))
    assert result.ok is False
    assert result.best is None
    assert result.attempts and all(not a.ok for a in result.attempts)


# ------------------------------------------------------- chiave stabile
def test_devices_expose_stable_key() -> None:
    devices = list_input_devices(FakePyAudio(DEVICES, default_index=1))
    assert devices[1].key == "PulseAudio|Scarlett 2i2 USB"


def test_resolve_device_by_key() -> None:
    from app.audio_devices import device_key, resolve_device

    pa = FakePyAudio(DEVICES, default_index=1).PyAudio()
    assert resolve_device(pa, device_key("Scarlett 2i2 USB", "PulseAudio")) == 2
    assert resolve_device(pa, device_key("Microfono interno", "ALSA")) == 1
    assert resolve_device(pa, "ALSA|inesistente") is None


def test_virtual_alsa_plugins_not_recommended_under_pipewire(monkeypatch) -> None:
    import app.audio_devices as ad

    monkeypatch.setattr(ad, "pipewire_active", lambda: True)
    devices = [
        {"index": 0, "name": "sysdefault", "maxInputChannels": 32,
         "defaultSampleRate": 48000.0, "hostApi": 0},
        {"index": 1, "name": "lavrate", "maxInputChannels": 128,
         "defaultSampleRate": 44100.0, "hostApi": 0},
        {"index": 2, "name": "pulse", "maxInputChannels": 32,
         "defaultSampleRate": 44100.0, "hostApi": 0},
        {"index": 3, "name": "default", "maxInputChannels": 32,
         "defaultSampleRate": 44100.0, "hostApi": 0},
    ]
    out = ad.list_input_devices(FakePyAudio(devices, default_index=3))
    # i consigliati stanno in cima
    assert [d.name for d in out[:2]] == ["pulse", "default"]
    sysdef = next(d for d in out if d.name == "sysdefault")
    assert sysdef.recommended is False
    assert "virtuale" in sysdef.note
    assert next(d for d in out if d.name == "pulse").recommended is True


def test_probe_safe_reads_the_result_even_if_the_queue_is_slow(monkeypatch) -> None:
    """Regression: dopo la join il feeder puo' consegnare in ritardo.

    Con `get_nowait()` il probe tornava "terminato senza risultato"; il wrapper
    ora aspetta il risultato con un timeout.
    """
    import multiprocessing
    import queue
    import threading
    import time

    from app.audio_devices import Probe, ProbeAttempt, probe_input_device_safe

    result = Probe(0, True, [ProbeAttempt(16000, 1, True, rms=0.05)])

    class SlowQueue:
        def __init__(self) -> None:
            self._value = None
            self._ready_at = 0.0

        def put(self, item) -> None:
            self._value = item
            self._ready_at = time.monotonic() + 0.05

        def get_nowait(self):
            raise queue.Empty

        def get(self, timeout=None):
            deadline = time.monotonic() + (timeout if timeout is not None else 60.0)
            while time.monotonic() < deadline:
                if self._value is not None and time.monotonic() >= self._ready_at:
                    return self._value
                time.sleep(0.005)
            raise queue.Empty

    q = SlowQueue()

    class FakeProcess:
        def __init__(self, target=None, args=(), daemon=None) -> None:
            self._args = args
            self._thread: threading.Thread | None = None

        def start(self) -> None:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

        def _run(self) -> None:
            self._args[1].put(result)  # il worker e' finto: nessun device vero

        def join(self, timeout=None) -> None:
            if self._thread is not None:
                self._thread.join(timeout)

        def is_alive(self) -> bool:
            return bool(self._thread and self._thread.is_alive())

        def terminate(self) -> None:
            pass

        def kill(self) -> None:
            pass

    class FakeContext:
        def Queue(self):
            return q

        def Process(self, target=None, args=(), daemon=None):
            return FakeProcess(target, args, daemon)

    monkeypatch.setattr(multiprocessing, "get_context", lambda name: FakeContext())
    probe = probe_input_device_safe(0, timeout=2.0)
    assert probe.ok is True
    assert probe.best is not None and probe.best.rms == 0.05
