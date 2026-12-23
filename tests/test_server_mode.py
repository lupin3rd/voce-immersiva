"""Modalità di uscita (analisi / reattivo) e regole parola → evento, via HTTP.

La promessa della modalità reattiva è che il parziale arrivi *senza* analisi:
questi test la verificano sull'evento vero che esce dal WebSocket, non solo
sull'endpoint di configurazione.
"""

import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from app.pipeline import Config
from app.server import create_app


def _app(tmp_path, **kwargs):
    # settings, regole e routing in tmp: un test non scrive nella cartella utente
    return create_app(
        Config(), demo=True, routing_path=tmp_path / "routing.json", **kwargs
    )


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("VOCE_SETTINGS", str(tmp_path / "settings.json"))
    monkeypatch.setenv("VOCE_TRIGGERS", str(tmp_path / "triggers.json"))
    with TestClient(_app(tmp_path)) as c:
        yield c


@pytest.fixture()
def reactive_client(tmp_path, monkeypatch):
    """Già in reattivo all'avvio: nessun evento in volo dal modo precedente."""
    monkeypatch.setenv("VOCE_SETTINGS", str(tmp_path / "settings.json"))
    monkeypatch.setenv("VOCE_TRIGGERS", str(tmp_path / "triggers.json"))
    with TestClient(_app(tmp_path, output_mode="reattivo")) as c:
        yield c


def test_la_modalita_di_partenza_e_analisi(client: TestClient) -> None:
    body = client.get("/api/mode").json()
    assert body["ok"] is True
    assert body["mode"] == "analisi"
    assert body["modes"] == ["analisi", "reattivo"]


def test_cambio_modalita_a_caldo_e_salvato(client: TestClient, tmp_path) -> None:
    res = client.post("/api/mode", json={"mode": "reattivo"})
    assert res.status_code == 200
    assert res.json() == {"ok": True, "mode": "reattivo"}
    assert client.get("/api/mode").json()["mode"] == "reattivo"
    saved = json.loads((tmp_path / "settings.json").read_text("utf-8"))
    assert saved["output_mode"] == "reattivo"
    assert client.get("/health").json()["output_mode"] == "reattivo"


def test_modalita_sconosciuta_e_rifiutata(client: TestClient) -> None:
    res = client.post("/api/mode", json={"mode": "magia"})
    assert res.status_code == 400
    assert res.json()["ok"] is False
    assert client.get("/api/mode").json()["mode"] == "analisi"


def test_le_regole_di_partenza_sono_le_emozioni(client: TestClient) -> None:
    body = client.get("/api/triggers").json()
    assert body["ok"] is True
    assert body["enabled"] is True
    assert len(body["rules"]) == 8
    assert {r["id"] for r in body["rules"]} >= {"rabbia", "paura", "gioia"}


def test_salvare_una_regola_la_scrive_su_disco(client: TestClient, tmp_path) -> None:
    regola = {
        "id": "campana",
        "label": "campana",
        "words": ["campana", "campanello"],
        "action": {"kind": "cc", "channel": 2, "cc": 7, "value": 120},
        "cooldown_ms": 800,
    }
    res = client.put("/api/triggers", json={"enabled": True, "rules": [regola]})
    body = res.json()
    assert body["ok"] is True
    assert [r["id"] for r in body["rules"]] == ["campana"]
    assert body["rules"][0]["action"]["cc"] == 7
    saved = json.loads((tmp_path / "triggers.json").read_text("utf-8"))
    assert saved["rules"][0]["id"] == "campana"


def test_una_regola_senza_parole_non_viene_salvata(client: TestClient) -> None:
    body = client.put(
        "/api/triggers",
        json={"rules": [{"words": []}, {"words": ["ok"], "action": {"notes": [60]}}]},
    ).json()
    assert [r["words"] for r in body["rules"]] == [["ok"]]


def test_ripristinare_le_emozioni(client: TestClient) -> None:
    client.put("/api/triggers", json={"rules": [{"id": "x", "words": ["x"], "action": {"notes": [40]}}]})
    body = client.post("/api/triggers/reset").json()
    assert body["ok"] is True
    assert len(body["rules"]) == 8


def test_prova_di_una_regola_sconosciuta(client: TestClient) -> None:
    res = client.post("/api/triggers/test", json={"id": "non-esiste"})
    assert res.status_code == 404
    assert res.json()["ok"] is False


def test_prova_senza_porta_midi_lo_dice(client: TestClient) -> None:
    """In demo non c'è una porta MIDI aperta: la prova non deve fingere."""
    body = client.post("/api/triggers/test", json={"id": "rabbia"}).json()
    assert body["ok"] is False
    assert "MIDI" in body["error"]


def _first_partial(ws, predicate) -> dict | None:
    for _ in range(80):
        msg = ws.receive_json()
        if msg.get("type") == "partial" and predicate(msg):
            return msg
    return None


def test_in_reattivo_il_parziale_arriva_senza_analisi(reactive_client: TestClient) -> None:
    with reactive_client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "hello"
        partial = _first_partial(ws, lambda m: bool(m.get("text")))
        assert partial is not None, "nessun parziale in modalità reattivo"
        assert "signals" not in partial  # niente analisi: nessun valore instradabile
        assert partial["words"], "la GUI deve comunque mostrare il testo"
        assert partial["words"][0]["known"] is False  # nessun lessico consultato


def test_in_analisi_il_parziale_porta_i_segnali(client: TestClient) -> None:
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "hello"
        partial = _first_partial(ws, lambda m: bool(m.get("signals")))
        assert partial is not None, "nessun parziale con segnali in modalità analisi"
        assert partial["signals"]


def test_put_triggers_without_rules_is_refused(client: TestClient) -> None:
    """Un payload parziale non deve cancellare tutte le regole."""
    before = client.get("/api/triggers").json()
    res = client.put("/api/triggers", json={"enabled": False})
    assert res.status_code == 400
    assert res.json()["ok"] is False
    after = client.get("/api/triggers").json()
    assert after["rules"] == before["rules"]
    assert after["enabled"] is True


def test_websocket_refuses_a_foreign_origin(client: TestClient) -> None:
    """Una pagina web qualsiasi non deve poter leggere il trascritto."""
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect), client.websocket_connect(
        "/ws", headers={"origin": "http://evil.example"}
    ):
        pass


def test_websocket_accepts_the_gui_origin(client: TestClient) -> None:
    with client.websocket_connect("/ws", headers={"origin": "http://testserver"}) as ws:
        assert ws.receive_json()["type"] == "hello"


def test_consume_coalesces_stale_partials() -> None:
    """Se il consumer e' in ritardo, dei parziali superati resta solo l'ultimo."""
    import asyncio
    import contextlib

    from app.server import Hub, consume_events

    async def scenario():
        hub = Hub()
        hub.queue.put_nowait({"type": "partial", "text": "a"})
        hub.queue.put_nowait({"type": "partial", "text": "ab"})
        hub.queue.put_nowait({"type": "state", "state": "listening"})
        seen: list[tuple] = []

        async def handle(item: dict) -> None:
            seen.append((item.get("type"), item.get("text")))

        task = asyncio.create_task(consume_events(hub, handle))
        for _ in range(50):
            if len(seen) >= 2:
                break
            await asyncio.sleep(0.001)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        return seen

    seen = asyncio.run(scenario())
    assert seen == [("partial", "ab"), ("state", None)]
