"""Il contratto degli eventi: TypedDict e payload veri della pipeline."""

from __future__ import annotations

from app import protocol
from app.pipeline import Config, Pipeline


def _required(name: str) -> set[str]:
    return set(getattr(protocol, name).__required_keys__)


def test_required_keys_cover_what_the_gui_reads() -> None:
    assert {"type", "text", "since_start_ms", "metrics"} <= _required("PartialEvent")
    assert {"type", "text", "timings", "quality", "words", "metrics"} <= _required("FinalEvent")
    assert {"type", "text", "reason", "metric", "metrics"} <= _required("RejectedEvent")
    assert {"type", "state"} <= _required("StateEvent")
    assert {"type", "message"} <= _required("WarningEvent")
    assert {"type", "message"} <= _required("ErrorEvent")
    assert {"type", "model", "realtime_model"} <= _required("ModelReadyEvent")
    assert {"type", "model", "realtime_model", "message"} <= _required("ModelFallbackEvent")
    assert {"type", "seq", "id", "label", "text", "detail"} <= _required("TriggerEvent")


def test_pipeline_events_carry_the_required_keys() -> None:
    events: list[dict] = []
    pipeline = Pipeline(Config(), emit=events.append)
    pipeline._on_vad_start()
    pipeline._on_vad_stop()
    pipeline._on_partial("ciao")
    pipeline._on_final("ciao mondo.")

    schemas = {
        "state": protocol.StateEvent,
        "partial": protocol.PartialEvent,
        "final": protocol.FinalEvent,
        "rejected": protocol.RejectedEvent,
    }
    assert events
    for event in events:
        schema = schemas.get(event.get("type"))
        assert schema is not None, f"evento senza schema: {event.get('type')}"
        missing = set(schema.__required_keys__) - set(event)
        assert not missing, (event["type"], missing)
