"""Captura: fallback mono→stereo, downmix, trim e livello.

Nessun microfono: si inietta un finto modulo PyAudio.
"""

import time

import pytest

from app.audio_capture import AudioCapture, dbfs


class FakeStream:
    def __init__(self, channels: int, rate: int) -> None:
        self.channels = channels
        self.rate = rate

    def read(self, frames: int, exception_on_overflow: bool = False) -> bytes:
        import numpy as np

        value = int(0.5 * 32767)
        return np.full(frames * self.channels, value, dtype=np.int16).tobytes()

    def stop_stream(self) -> None:
        pass

    def close(self) -> None:
        pass


class FakePyAudioModule:
    paInt16 = 8

    def __init__(self, ok_channels=(1, 2)) -> None:
        self.ok_channels = ok_channels

    def PyAudio(self):
        return self

    def get_device_count(self):
        return 1

    def get_host_api_info_by_index(self, index):
        return {"name": "ALSA"}

    def get_device_info_by_index(self, index):
        return {
            "name": "Fake",
            "maxInputChannels": 2,
            "defaultSampleRate": 48000.0,
            "hostApi": 0,
        }

    def open(self, **kwargs):
        channels = kwargs["channels"]
        if channels not in self.ok_channels:
            raise OSError(f"invalid number of channels {channels}")
        return FakeStream(channels, kwargs["rate"])

    def terminate(self) -> None:
        pass


def wait_until(predicate, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.005)
    raise AssertionError("condizione non raggiunta")


def test_capture_falls_back_to_stereo_and_downmixes() -> None:
    feeds: list = []
    capture = AudioCapture(
        lambda samples, rate: feeds.append(samples.copy()),
        pyaudio_module=FakePyAudioModule(ok_channels=(2,)),
    )
    assert capture.start("ALSA|Fake") is True
    wait_until(lambda: len(feeds) >= 3)
    status = capture.status()
    capture.stop()

    assert status["channels"] == 2
    assert status["level"] > 0.3
    assert capture.status()["state"] == "stopped"
    assert feeds and feeds[-1].ndim == 1  # downmix a mono


def test_capture_applies_trim_before_feeding() -> None:
    peaks: list = []

    def feed(samples, rate):
        peaks.append(float(samples.max()))

    capture = AudioCapture(feed, pyaudio_module=FakePyAudioModule(ok_channels=(1,)))
    capture.set_trim_db(-6.0)
    assert capture.start("ALSA|Fake") is True
    wait_until(lambda: len(peaks) >= 3)
    capture.stop()

    # 0.5 * 10^(-6/20) ≈ 0.251
    assert 0.2 < peaks[-1] < 0.3


def test_capture_reports_error_when_no_combination_opens() -> None:
    capture = AudioCapture(lambda s, r: None, pyaudio_module=FakePyAudioModule(ok_channels=()))
    assert capture.start("ALSA|Fake") is False
    status = capture.status()
    assert status["state"] == "error"
    assert "invalid number of channels" in status["error"]


def test_trim_is_clamped() -> None:
    capture = AudioCapture(lambda s, r: None)
    assert capture.set_trim_db(100) == 24.0
    assert capture.set_trim_db(-100) == -24.0
    assert capture.set_trim_db(-6) == -6.0


@pytest.mark.parametrize(("rms", "expected"), [(1.0, 0.0), (0.5, -6.0), (0.0, -60.0)])
def test_dbfs(rms: float, expected: float) -> None:
    assert dbfs(rms) == pytest.approx(expected, abs=0.1)


def test_start_timeout_returns_false_and_marks_error(monkeypatch) -> None:
    import threading

    capture = AudioCapture(lambda s, r: None, pyaudio_module=FakePyAudioModule())
    release = threading.Event()

    def slow_open(pa, module, device):
        release.wait(timeout=0.3)
        raise RuntimeError("mai aperto")

    monkeypatch.setattr(capture, "_open", slow_open)
    assert capture.start("ALSA|Fake", timeout=0.05) is False
    assert capture.status()["state"] == "error"
    release.set()


def test_old_generation_cannot_write_the_state() -> None:
    capture = AudioCapture(lambda s, r: None, pyaudio_module=FakePyAudioModule())
    capture._generation = 2
    assert capture._set(1, state="error", error="vecchio") is False
    assert capture.status()["state"] == "stopped"
    assert capture._set(2, state="running") is True
    assert capture.status()["state"] == "running"


def test_stream_is_closed_when_read_fails() -> None:
    class BrokenStream(FakeStream):
        def __init__(self, channels, rate) -> None:
            super().__init__(channels, rate)
            self.closed = False

        def read(self, frames, exception_on_overflow=False) -> bytes:
            raise OSError("device scollegato")

        def close(self) -> None:
            self.closed = True

    class BrokenReadPyAudio(FakePyAudioModule):
        def __init__(self) -> None:
            super().__init__(ok_channels=(1, 2))
            self.streams: list[BrokenStream] = []

        def open(self, **kwargs):
            stream = BrokenStream(kwargs["channels"], kwargs["rate"])
            self.streams.append(stream)
            return stream

    module = BrokenReadPyAudio()
    capture = AudioCapture(lambda s, r: None, pyaudio_module=module)
    assert capture.start("ALSA|Fake", timeout=1.0) is False
    assert capture.status()["state"] == "error"
    assert module.streams
    assert all(stream.closed for stream in module.streams)  # nessun device lasciato aperto
