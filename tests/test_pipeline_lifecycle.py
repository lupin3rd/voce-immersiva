"""Ciclo di vita del recorder: cambio dispositivo e stop durante il caricamento.

Nessun microfono e nessun modello: `_build_recorder` viene sostituito da un
finto recorder che blocca finché non gli si chiede la shutdown.
"""

import threading
import time

from app.pipeline import Config, Pipeline


class FakeRecorder:
    def __init__(self) -> None:
        self.text_entered = threading.Event()
        self.shutdown_called = threading.Event()

    def text(self, _callback) -> None:
        self.text_entered.set()
        self.shutdown_called.wait(timeout=5)

    def shutdown(self) -> None:
        self.shutdown_called.set()


def wait_until(predicate, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condizione non raggiunta entro il timeout")


def make_pipeline(monkeypatch, recorders: list[FakeRecorder]) -> Pipeline:
    def fake_build(self):
        recorder = FakeRecorder()
        recorders.append(recorder)
        return recorder

    monkeypatch.setattr(Pipeline, "_build_recorder", fake_build)
    return Pipeline(Config(), emit=lambda event: None)


def test_restart_input_switches_device_and_keeps_executor(monkeypatch) -> None:
    recorders: list[FakeRecorder] = []
    pipeline = make_pipeline(monkeypatch, recorders)
    executor = object()  # il modello già caldo
    pipeline._executor = executor

    pipeline.start()
    wait_until(lambda: pipeline.state == "listening")

    pipeline.restart_input(3)
    wait_until(lambda: pipeline.state == "listening")

    assert pipeline.config.input_device == 3
    assert len(recorders) == 2  # nuovo recorder...
    assert pipeline._executor is executor  # ...ma lo stesso modello
    assert recorders[0].shutdown_called.is_set()

    pipeline.stop()
    wait_until(lambda: not pipeline.ready)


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
