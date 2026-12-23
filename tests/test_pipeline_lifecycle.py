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
    def __init__(self, feed, ok_devices=None) -> None:
        self.feed = feed
        self.ok_devices = ok_devices  # None = accetta tutto
        self.starts: list = []
        self.stops = 0
        self.trim_db = 0.0
        self.state = "running"
        self.error: str | None = None

    def set_trim_db(self, db: float) -> float:
        self.trim_db = db
        return db

    def start(self, device, timeout: float = 4.0) -> bool:
        self.starts.append(device)
        ok = self.ok_devices is None or device in self.ok_devices
        self.state = "running" if ok else "error"
        self.error = None if ok else f"dispositivo non trovato: {device}"
        return ok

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


def make_pipeline(
    monkeypatch, recorders: list[FakeRecorder], ok_devices=None
) -> tuple[Pipeline, list[FakeCapture]]:
    def fake_build(self):
        recorder = FakeRecorder()
        recorders.append(recorder)
        return recorder

    monkeypatch.setattr(Pipeline, "_build_recorder", fake_build)
    captures: list[FakeCapture] = []

    def factory(feed):
        capture = FakeCapture(feed, ok_devices=ok_devices)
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


def test_missing_saved_device_falls_back_to_default(monkeypatch) -> None:
    recorders: list[FakeRecorder] = []
    pipeline, captures = make_pipeline(monkeypatch, recorders, ok_devices={None})
    events: list[dict] = []
    pipeline.emit = events.append
    pipeline.config.input_device = "ALSA|Scarlett 2i2 USB"

    pipeline.start()
    wait_until(lambda: pipeline.state == "listening")

    # prova il salvato, poi ripiega sul predefinito
    assert captures[0].starts == ["ALSA|Scarlett 2i2 USB", None]
    assert pipeline.config.input_device is None
    assert any(event.get("type") == "warning" for event in events)
    pipeline.stop()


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


def test_restart_model_rebuilds_recorder_and_executor(monkeypatch) -> None:
    """Cambio modello = nuovo recognizer: il vecchio non si può riusare."""
    recorders: list[FakeRecorder] = []
    pipeline, captures = make_pipeline(monkeypatch, recorders)
    pipeline._executor = object()  # modello vecchio, caldo

    pipeline.start()
    wait_until(lambda: pipeline.state == "listening")

    pipeline.restart_model("small", "tiny")
    wait_until(lambda: len(recorders) == 2)
    wait_until(lambda: pipeline.state == "listening" and pipeline.ready)

    assert pipeline.config.model == "small"
    assert pipeline.config.realtime_model == "tiny"
    # l'executor vecchio non deve sopravvivere: il nuovo lo costruisce _build_recorder
    assert pipeline._executor is None
    assert recorders[0].shutdown_called.is_set()
    assert len(captures) == 2
    assert captures[1].starts == [None]
    pipeline.stop()


def test_restart_model_keeps_the_microphone_choice(monkeypatch) -> None:
    recorders: list[FakeRecorder] = []
    pipeline, captures = make_pipeline(monkeypatch, recorders, ok_devices={"ALSA|Scarlett 2i2 USB"})
    pipeline.config.input_device = "ALSA|Scarlett 2i2 USB"
    pipeline.start()
    wait_until(lambda: pipeline.state == "listening")
    assert captures[0].starts == ["ALSA|Scarlett 2i2 USB"]

    pipeline.restart_model("small")
    wait_until(lambda: len(recorders) == 2)
    wait_until(lambda: pipeline.state == "listening")
    assert pipeline.config.input_device == "ALSA|Scarlett 2i2 USB"
    assert captures[1].starts == ["ALSA|Scarlett 2i2 USB"]
    pipeline.stop()


def test_failed_model_reload_falls_back_to_the_last_good(monkeypatch) -> None:
    """Un modello nuovo che non carica non deve lasciare l'app in errore."""
    recorders: list[FakeRecorder] = []
    pipeline, _captures = make_pipeline(monkeypatch, recorders)
    pipeline.start()
    wait_until(lambda: pipeline.state == "listening" and pipeline.ready)

    def flaky_build(self):
        if self.config.model == "rotto":
            raise RuntimeError("modello inesistente")
        recorder = FakeRecorder()
        recorders.append(recorder)
        return recorder

    monkeypatch.setattr(Pipeline, "_build_recorder", flaky_build)
    events: list[dict] = []
    pipeline.emit = events.append

    pipeline.restart_model("rotto")
    wait_until(lambda: pipeline.state == "listening" and pipeline.ready)

    assert pipeline.config.model == "tiny"
    assert pipeline.config.realtime_model == "tiny"
    assert len(recorders) == 2  # originale + ripartenza col modello buono
    types = [e["type"] for e in events]
    assert "error" in types
    assert "model_fallback" in types
    ready = [e for e in events if e["type"] == "model_ready"]
    assert ready and ready[-1]["model"] == "tiny"
    pipeline.stop()


def test_restart_model_closes_the_old_executor(monkeypatch) -> None:
    recorders: list[FakeRecorder] = []
    pipeline, _captures = make_pipeline(monkeypatch, recorders)

    class Executor:
        def __init__(self) -> None:
            self.closed = 0

        def close(self) -> None:
            self.closed += 1

    old = Executor()
    pipeline._executor = old
    pipeline.start()
    wait_until(lambda: pipeline.state == "listening" and pipeline.ready)

    pipeline.restart_model("small")
    wait_until(lambda: len(recorders) == 2)
    wait_until(lambda: pipeline.state == "listening")

    assert old.closed == 1
    assert pipeline._executor is None
    pipeline.stop()
