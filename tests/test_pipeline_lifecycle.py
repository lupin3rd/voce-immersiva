"""Ciclo di vita: cambio dispositivo senza ricostruire il recognizer.

Con ``use_microphone=False`` l'audio arriva da ``AudioCapture`` e il recognizer
resta vivo: il cambio device deve riavviare solo la cattura.
"""

import threading
import time

from app.pipeline import Config, Pipeline


class FakeRecorder:
    def __init__(self) -> None:
        self.text_entered = threading.Event()
        self.shutdown_called = threading.Event()
        self.aborted = 0

    def feed_audio(self, samples, rate=16000) -> None:
        pass

    def abort(self) -> None:
        self.aborted += 1

    def text(self, _callback) -> None:
        self.text_entered.set()
        self.shutdown_called.wait(timeout=5)

    def shutdown(self) -> None:
        self.shutdown_called.set()


class FakeCapture:
    def __init__(self, feed) -> None:
        self.feed = feed
        self.starts: list[int | None] = []
        self.stops = 0
        self.trim_db = 0.0
        self.state = "running"
        self.error: str | None = None

    def set_trim_db(self, db: float) -> float:
        self.trim_db = db
        return db

    def start(self, device, timeout: float = 4.0) -> bool:
        self.starts.append(device)
        self.state = "running"
        return True

    def stop(self, timeout: float = 2.0) -> None:
        self.stops += 1
        self.state = "stopped"

    def status(self) -> dict:
        return {
            "state": self.state,
            "error": self.error,
            "level": 0.0,
            "peak": 0.0,
            "dbfs": -60.0,
            "rate": 16000,
            "channels": 1,
            "trim_db": self.trim_db,
        }


def wait_until(predicate, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condizione non raggiunta entro il timeout")


def make_pipeline(monkeypatch, recorders: list[FakeRecorder]) -> tuple[Pipeline, list[FakeCapture]]:
    def fake_build(self):
        recorder = FakeRecorder()
        recorders.append(recorder)
        return recorder

    monkeypatch.setattr(Pipeline, "_build_recorder", fake_build)
    captures: list[FakeCapture] = []

    def factory(feed):
        capture = FakeCapture(feed)
        captures.append(capture)
        return capture

    pipeline = Pipeline(Config(), emit=lambda event: None, capture_factory=factory)
    return pipeline, captures


def test_start_opens_capture_and_restart_keeps_recorder(monkeypatch) -> None:
    recorders: list[FakeRecorder] = []
    pipeline, captures = make_pipeline(monkeypatch, recorders)
    executor = object()  # il modello già caldo
    pipeline._executor = executor

    pipeline.start()
    wait_until(lambda: pipeline.state == "listening")
    assert len(captures) == 1
    assert captures[0].starts == [None]

    assert pipeline.restart_input("k3") is True
    assert pipeline.config.input_device == "k3"
    assert captures[0].starts == [None, "k3"]
    # il recognizer NON viene ricostruito e il modello resta lo stesso
    assert len(recorders) == 1
    assert pipeline._executor is executor
    assert recorders[0].aborted == 1

    pipeline.stop()
    wait_until(lambda: not pipeline.ready)
    assert captures[0].stops >= 1


def test_restart_before_ready_only_updates_config(monkeypatch) -> None:
    recorders: list[FakeRecorder] = []
    pipeline, _captures = make_pipeline(monkeypatch, recorders)
    # nessuna cattura ancora: deve limitarsi a ricordare il dispositivo
    assert pipeline.restart_input("k5") is False
    assert pipeline.config.input_device == "k5"


def test_stop_during_model_load_shuts_recorder_down(monkeypatch) -> None:
    release = threading.Event()
    recorders: list[FakeRecorder] = []

    def slow_build(self):
        release.wait(timeout=5)  # simula il caricamento del modello
        recorder = FakeRecorder()
        recorders.append(recorder)
        return recorder

    monkeypatch.setattr(Pipeline, "_build_recorder", slow_build)
    pipeline = Pipeline(Config(), emit=lambda event: None)
    pipeline.start()

    pipeline.stop(timeout=0.05)  # stop mentre è ancora dentro _build_recorder
    release.set()

    wait_until(lambda: len(recorders) == 1)
    wait_until(lambda: recorders[0].shutdown_called.is_set())
    assert pipeline.ready is False
