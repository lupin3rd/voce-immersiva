"""Console di regia: il blocco di stato, senza avviare un server vero."""

from __future__ import annotations

from app.console import Health, status_block
from app.pipeline import Config


class FakeState:
    def __init__(self, router=None, analyzer=None) -> None:
        self.router = router
        self.analyzer = analyzer


class FakeApp:
    def __init__(self, router=None, analyzer=None) -> None:
        self.state = FakeState(router, analyzer)


class FakeMidi:
    def __init__(self, available: bool = True, ready: bool = True) -> None:
        self.available = available
        self.ready = ready
        self.open_name = "Porta 1" if ready else None
        self.last_error = None


class FakeRouter:
    def __init__(self, midi: FakeMidi | None = None) -> None:
        self.globals = {"osc": {"host": "127.0.0.1", "port": 9000}}
        self.midi = midi or FakeMidi()


class FakeAnalyzer:
    model_name = "spacy:it_core_news_sm"


def health(**kwargs) -> Health:
    base = {
        "mode": "live",
        "state": "listening",
        "ready": True,
        "clients": 0,
        "lexicons": {"item": 100, "anew": 50, "subtlex_forms": 1000},
        "output_mode": "analisi",
        "model": "small",
        "realtime_model": "tiny",
    }
    base.update(kwargs)
    return Health(**base)


def render(config=None, router=None, analyzer=None, **health_kwargs) -> str:
    app = FakeApp(router, analyzer or FakeAnalyzer())
    return "\n".join(
        status_block(app, config or Config(), "127.0.0.1", 8848, health(**health_kwargs))
    )


def test_status_block_shows_the_live_model_not_the_startup_one() -> None:
    text = render(Config(model="tiny"), router=FakeRouter(), model="small", realtime_model="tiny")
    assert "small / tiny" in text
    assert "pronto" in text


def test_status_block_falls_back_to_the_startup_model() -> None:
    text = render(Config(model="tiny"), router=FakeRouter(), model="", realtime_model="")
    assert "tiny / tiny" in text


def test_status_block_reports_warming_and_error() -> None:
    warming = render(router=FakeRouter(), ready=False, state="loading")
    assert "riscaldamento" in warming
    broken = render(router=FakeRouter(), ready=False, state="error")
    assert "errore" in broken


def test_status_block_without_router() -> None:
    text = render(router=None)
    assert "OSC/MIDI disattivati" in text
    assert "Porta" not in text


def test_status_block_reports_missing_and_open_midi() -> None:
    no_mido = render(router=FakeRouter(FakeMidi(available=False, ready=False)))
    assert "mido non installato" in no_mido
    no_port = render(router=FakeRouter(FakeMidi(ready=False)))
    assert "nessuna porta" in no_port
    open_port = render(router=FakeRouter(FakeMidi()))
    assert "Porta 1" in open_port


def test_status_block_says_when_lexicons_are_missing() -> None:
    text = render(router=FakeRouter(), lexicons={})
    assert "non caricati" in text


def test_health_warming_flag() -> None:
    assert Health("live", "loading", False, 0, {}).warming is True
    assert Health("live", "error", False, 0, {}).warming is False
    assert Health("live", "listening", True, 0, {}).warming is False
