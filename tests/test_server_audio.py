"""Endpoints HTTP di ingresso audio (modalità demo: nessun microfono).

Richiede fastapi + httpx; se mancano i test vengono saltati invece di fallire.
"""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from app.pipeline import Config
from app.server import create_app


@pytest.fixture()
def demo_client():
    app = create_app(Config(), demo=True, outbound=False)
    with TestClient(app) as client:
        yield client


def test_audio_listing_never_500s(demo_client: TestClient) -> None:
    res = demo_client.get("/api/audio")
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["mode"] == "demo"
    assert isinstance(body["devices"], list)
    # se il driver audio non c'è, l'errore viaggia nel campo dedicato
    assert body["error"] is None or isinstance(body["error"], str)


def test_audio_switch_refused_in_demo(demo_client: TestClient) -> None:
    res = demo_client.post("/api/audio", json={"index": 0})
    assert res.status_code == 409
    assert res.json()["ok"] is False


def test_health_reports_input_device(demo_client: TestClient) -> None:
    body = demo_client.get("/health").json()
    assert body["ok"] is True
    assert "input_device" in body
    assert body["state"] == "demo"


def test_index_serves_audio_ui_with_versioned_assets(demo_client: TestClient) -> None:
    """Regression: la GUI deve sempre mostrare l'ultimo HTML, non quello in cache."""
    res = demo_client.get("/")
    assert res.status_code == 200
    assert "no-cache" in res.headers["cache-control"]
    assert 'id="audioDevice"' in res.text
    assert 'id="audioRefresh"' in res.text
    # gli asset cambiano URL quando cambiano i file: niente app.js vecchio
    assert "app.js?v=" in res.text
    assert "style.css?v=" in res.text


def test_audio_rejects_non_numeric_index(demo_client: TestClient, monkeypatch) -> None:
    """In modalità live un indice non numerico è 400, non un crash."""
    monkeypatch.setattr("app.server.Pipeline", _FakePipeline)
    app = create_app(Config(), demo=False, outbound=False)
    with TestClient(app) as client:
        res = client.post("/api/audio", json={"index": "non-un-numero"})
        assert res.status_code == 400


class _FakeCapture:
    def __init__(self) -> None:
        self.trim_db = 0.0
        self.state = "running"
        self.error = None

    def set_trim_db(self, db: float) -> float:
        self.trim_db = db
        return db

    def start(self, device, timeout: float = 4.0) -> bool:
        return True

    def stop(self, timeout: float = 2.0) -> None:
        pass

    def status(self) -> dict:
        return {
            "state": self.state,
            "error": self.error,
            "level": 0.0,
            "peak": 0.0,
            "dbfs": -60.0,
            "peak_dbfs": -60.0,
            "rate": 16000,
            "channels": 1,
            "trim_db": self.trim_db,
        }


class _FakePipeline:
    """Sostituisce Pipeline per non aprire il microfono durante i test HTTP."""

    def __init__(self, config, emit, lexicon=None):
        self.config = config
        self.ready = True
        self.state = "listening"
        self.restarts: list[int | None] = []
        self.capture = _FakeCapture()

    def start(self) -> None:
        pass

    def stop(self, timeout: float = 8.0) -> None:
        pass

    def restart_input(self, device: int | None, timeout: float = 8.0) -> bool:
        self.restarts.append(device)
        return True


_DEVICES = [
    # (index, nome, canali, frequenza, host api)
    (0, "Microfono interno", 1, 48000, "ALSA"),
    (3, "Scarlett 2i2 USB", 2, 44100, "ALSA"),
]


def _fake_devices(monkeypatch) -> None:
    from app.audio_devices import InputDevice

    monkeypatch.setattr(
        "app.api.list_input_devices",
        lambda: [
            InputDevice(i, n, c, sr, 0, host, i == 0, key=f"{host}|{n}")
            for i, n, c, sr, host in _DEVICES
        ],
    )


class _FakeProbe:
    """Sostituisce il preflight reale (che aprirebbe davvero il dispositivo)."""

    def __init__(
        self,
        ok: bool = True,
        mono_ok: bool = True,
        has_signal: bool = True,
        error: str | None = None,
    ) -> None:
        self.ok = ok
        self.mono_ok = mono_ok
        self.has_signal = has_signal
        self.attempts = [type("Attempt", (), {"error": error})()]

    def as_dict(self) -> dict:
        return {
            "index": 3,
            "ok": self.ok,
            "mono_ok": self.mono_ok,
            "has_signal": self.has_signal,
            "best": None,
            "attempts": [],
        }


def _fake_probe(monkeypatch, **kwargs) -> None:
    probe = _FakeProbe(**kwargs)
    monkeypatch.setattr("app.api.probe_input_device_safe", lambda *a, **k: probe)


def test_audio_switch_restarts_pipeline(monkeypatch) -> None:
    _fake_devices(monkeypatch)
    _fake_probe(monkeypatch)
    monkeypatch.setattr("app.server.Pipeline", _FakePipeline)
    app = create_app(Config(), demo=False, outbound=False)
    with TestClient(app) as client:
        res = client.post("/api/audio", json={"index": 3})
        assert res.status_code == 200
        body = res.json()
        key = "ALSA|Scarlett 2i2 USB"
        assert body["ok"] is True and body["current"] == key
        assert "probe" in body
        assert app.state.pipeline.restarts == [key]

        # null torna al predefinito di sistema
        assert client.post("/api/audio", json={"index": None}).status_code == 200
        assert app.state.pipeline.restarts == [key, None]


def test_audio_switch_refused_when_device_cannot_open(monkeypatch) -> None:
    """Se il dispositivo non si apre, non si riavvia e non si ripiega in silenzio."""
    _fake_devices(monkeypatch)
    _fake_probe(monkeypatch, ok=False, mono_ok=False, error="timeout dopo 6s")
    monkeypatch.setattr("app.server.Pipeline", _FakePipeline)
    app = create_app(Config(), demo=False, outbound=False)
    with TestClient(app) as client:
        res = client.post("/api/audio", json={"index": 3})
        assert res.status_code == 409
        assert "non apribile" in res.json()["error"]
        assert app.state.pipeline.restarts == []


def test_audio_switch_warns_when_no_signal(monkeypatch) -> None:
    _fake_devices(monkeypatch)
    _fake_probe(monkeypatch, ok=True, has_signal=False)
    monkeypatch.setattr("app.server.Pipeline", _FakePipeline)
    app = create_app(Config(), demo=False, outbound=False)
    with TestClient(app) as client:
        res = client.post("/api/audio", json={"index": 3})
        assert res.status_code == 200
        assert "nessun segnale" in res.json()["warning"]


def test_audio_switch_rejects_unknown_device(monkeypatch) -> None:
    _fake_devices(monkeypatch)
    monkeypatch.setattr("app.server.Pipeline", _FakePipeline)
    app = create_app(Config(), demo=False, outbound=False)
    with TestClient(app) as client:
        res = client.post("/api/audio", json={"index": 99})
        assert res.status_code == 404
        assert "non disponibile" in res.json()["error"]
        assert app.state.pipeline.restarts == []


def test_audio_listing_marks_label(monkeypatch) -> None:
    _fake_devices(monkeypatch)
    monkeypatch.setattr("app.server.Pipeline", _FakePipeline)
    app = create_app(Config(), demo=False, outbound=False)
    with TestClient(app) as client:
        body = client.get("/api/audio").json()
        assert [d["index"] for d in body["devices"]] == [0, 3]
        assert "Scarlett" in body["devices"][1]["label"]
        assert body["current"] is None


def test_audio_level_endpoint(monkeypatch) -> None:
    _fake_devices(monkeypatch)
    monkeypatch.setattr("app.server.Pipeline", _FakePipeline)
    app = create_app(Config(), demo=False, outbound=False)
    with TestClient(app) as client:
        body = client.get("/api/audio/level").json()
        assert body["state"] == "running"
        assert body["dbfs"] == -60.0
        assert body["trim_db"] == 0.0


def test_trim_endpoint_persists(monkeypatch, tmp_path) -> None:
    _fake_devices(monkeypatch)
    monkeypatch.setattr("app.server.Pipeline", _FakePipeline)
    monkeypatch.setenv("VOCE_DATA", str(tmp_path))
    app = create_app(Config(), demo=False, outbound=False)
    with TestClient(app) as client:
        res = client.post("/api/audio/trim", json={"db": -6})
        assert res.status_code == 200
        assert res.json() == {"ok": True, "trim_db": -6.0}
        assert app.state.pipeline.capture.trim_db == -6.0
        assert (tmp_path / "settings.json").exists()


def test_trim_endpoint_clamps(monkeypatch, tmp_path) -> None:
    _fake_devices(monkeypatch)
    monkeypatch.setattr("app.server.Pipeline", _FakePipeline)
    monkeypatch.setenv("VOCE_DATA", str(tmp_path))
    app = create_app(Config(), demo=False, outbound=False)
    with TestClient(app) as client:
        assert client.post("/api/audio/trim", json={"db": 100}).json()["trim_db"] == 24.0
        assert client.post("/api/audio/trim", json={"db": -100}).json()["trim_db"] == -24.0


def test_trim_endpoint_rejects_invalid(monkeypatch) -> None:
    _fake_devices(monkeypatch)
    monkeypatch.setattr("app.server.Pipeline", _FakePipeline)
    app = create_app(Config(), demo=False, outbound=False)
    with TestClient(app) as client:
        assert client.post("/api/audio/trim", json={"db": "x"}).status_code == 400


def test_hw_device_refused_under_pipewire(monkeypatch) -> None:
    from app.audio_devices import InputDevice

    monkeypatch.setattr(
        "app.api.list_input_devices",
        lambda: [
            InputDevice(0, "FastTrack (hw:2,1)", 2, 44100, 0, "ALSA", False,
                        key="ALSA|FastTrack (hw:2,1)"),
            InputDevice(1, "default", 32, 44100, 0, "ALSA", True, key="ALSA|default"),
        ],
    )
    monkeypatch.setattr("app.api.pipewire_active", lambda: True)
    _fake_probe(monkeypatch)
    monkeypatch.setattr("app.server.Pipeline", _FakePipeline)
    app = create_app(Config(), demo=False, outbound=False)
    with TestClient(app) as client:
        res = client.post("/api/audio", json={"index": 0})
        assert res.status_code == 409
        assert "accesso diretto ALSA" in res.json()["error"]
        assert app.state.pipeline.restarts == []


def test_audio_switch_failure_restores_the_previous_device(monkeypatch) -> None:
    """Se il dispositivo nuovo non apre, la config torna a quello di prima."""
    _fake_devices(monkeypatch)
    _fake_probe(monkeypatch)
    monkeypatch.setattr("app.server.Pipeline", _FakePipeline)
    app = create_app(Config(), demo=False, outbound=False)
    with TestClient(app) as client:
        pipeline = app.state.pipeline
        pipeline.config.input_device = "ALSA|Microfono interno"
        pipeline.capture.state = "error"
        pipeline.capture.error = "occupato"

        res = client.post("/api/audio", json={"index": 3})
        assert res.status_code == 500
        assert pipeline.config.input_device == "ALSA|Microfono interno"
        # dopo il fallimento si riprova il dispositivo precedente
        assert pipeline.restarts[-1] == "ALSA|Microfono interno"


def test_health_reports_the_live_model(demo_client: TestClient) -> None:
    body = demo_client.get("/health").json()
    assert body["model"] == "tiny"
    assert body["realtime_model"] == "tiny"


def test_gui_is_served_as_module_and_logic_is_reachable(demo_client: TestClient) -> None:
    """Il browser deve poter caricare app.js come modulo ES e importare logic.js."""
    page = demo_client.get("/")
    assert 'type="module"' in page.text
    logic = demo_client.get("/static/logic.js")
    assert logic.status_code == 200
    assert "export" in logic.text
