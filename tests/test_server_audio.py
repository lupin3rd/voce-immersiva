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


class _FakePipeline:
    """Sostituisce Pipeline per non aprire il microfono durante i test HTTP."""

    def __init__(self, config, emit, lexicon=None):
        self.config = config
        self.ready = True
        self.state = "listening"
        self.restarts: list[int | None] = []

    def start(self) -> None:
        pass

    def stop(self, timeout: float = 8.0) -> None:
        pass

    def restart_input(self, device: int | None, timeout: float = 8.0) -> None:
        self.restarts.append(device)


_DEVICES = [
    # (index, nome, canali, frequenza, host api)
    (0, "Microfono interno", 1, 48000, "ALSA"),
    (3, "Scarlett 2i2 USB", 2, 44100, "ALSA"),
]


def _fake_devices(monkeypatch) -> None:
    from app.audio_devices import InputDevice

    monkeypatch.setattr(
        "app.server.list_input_devices",
        lambda: [InputDevice(i, n, c, sr, 0, host, i == 0) for i, n, c, sr, host in _DEVICES],
    )


class _FakeProbe:
    """Sostituisce il preflight reale (che aprirebbe davvero il dispositivo)."""

    def __init__(self, ok: bool = True, mono_ok: bool = True, error: str | None = None) -> None:
        self.ok = ok
        self.mono_ok = mono_ok
        self.attempts = [type("Attempt", (), {"error": error})()]

    def as_dict(self) -> dict:
        return {
            "index": 3,
            "ok": self.ok,
            "mono_ok": self.mono_ok,
            "best": None,
            "attempts": [],
        }


def _fake_probe(monkeypatch, **kwargs) -> None:
    probe = _FakeProbe(**kwargs)
    monkeypatch.setattr("app.server.probe_input_device_safe", lambda *a, **k: probe)


def test_audio_switch_restarts_pipeline(monkeypatch) -> None:
    _fake_devices(monkeypatch)
    _fake_probe(monkeypatch)
    monkeypatch.setattr("app.server.Pipeline", _FakePipeline)
    app = create_app(Config(), demo=False, outbound=False)
    with TestClient(app) as client:
        res = client.post("/api/audio", json={"index": 3})
        assert res.status_code == 200
        body = res.json()
        assert body["ok"] is True and body["current"] == 3
        assert "probe" in body
        assert app.state.pipeline.restarts == [3]

        # null torna al predefinito di sistema
        assert client.post("/api/audio", json={"index": None}).status_code == 200
        assert app.state.pipeline.restarts == [3, None]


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


def test_audio_switch_warns_when_only_stereo(monkeypatch) -> None:
    _fake_devices(monkeypatch)
    _fake_probe(monkeypatch, ok=True, mono_ok=False)
    monkeypatch.setattr("app.server.Pipeline", _FakePipeline)
    app = create_app(Config(), demo=False, outbound=False)
    with TestClient(app) as client:
        res = client.post("/api/audio", json={"index": 3})
        assert res.status_code == 200
        assert "2 canali" in res.json()["warning"]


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
