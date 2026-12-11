"""Endpoint del modello e della configurazione degli accordi.

Il cambio modello non deve mai lasciare la GUI appesa: si risponde subito e lo
stato arriva dai messaggi `state`/`config`.
"""

import time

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


@pytest.fixture()
def routing_client(tmp_path, monkeypatch):
    # scene e routing in tmp: un test non deve scrivere nella cartella utente
    monkeypatch.setenv("VOCE_SCENES", str(tmp_path / "scenes.json"))
    app = create_app(Config(), demo=True, routing_path=tmp_path / "routing.json")
    with TestClient(app) as client:
        yield client


def test_model_listing_flags_what_is_on_board(demo_client: TestClient) -> None:
    body = demo_client.get("/api/model").json()
    assert body["ok"] is True
    ids = [item["id"] for item in body["models"]]
    assert "tiny" in ids and "small" in ids
    assert all(isinstance(item["bundled"], bool) for item in body["models"])
    assert body["config"]["model"] == "tiny"
    assert body["config"]["realtime_model"] == "tiny"
    # in demo il modello non è caricato: la GUI deve poterlo dire
    assert body["mode"] == "demo"


def test_model_switch_is_refused_in_demo(demo_client: TestClient) -> None:
    res = demo_client.post("/api/model", json={"model": "small"})
    assert res.status_code == 409
    assert res.json()["ok"] is False


def test_model_switch_needs_a_name(demo_client: TestClient) -> None:
    res = demo_client.post("/api/model", json={})
    assert res.status_code in (400, 409)


def test_routing_snapshot_carries_the_note_programs(routing_client: TestClient) -> None:
    body = routing_client.get("/api/routing").json()
    assert body["ok"] is True
    notes = body["notes"]
    assert notes["enabled"] is False
    assert notes["source"] == "sentence"
    assert notes["channel"] == 1
    assert len(notes["programs"]["rabbia"]["notes"]) >= 1
    assert body["last_note"] is None


def test_routing_saves_note_programs(routing_client: TestClient, tmp_path) -> None:
    res = routing_client.put(
        "/api/routing",
        json={
            "notes": {
                "enabled": True,
                "channel": 5,
                "duration_ms": 900,
                "programs": {"rabbia": [48, 54, 55, 61], "gioia": {"on": False, "notes": [60, 64]}},
            }
        },
    )
    body = res.json()
    assert body["ok"] is True
    assert body["notes"]["enabled"] is True
    assert body["notes"]["channel"] == 5
    assert body["notes"]["programs"]["rabbia"]["notes"] == [48, 54, 55, 61]
    assert body["notes"]["programs"]["gioia"]["on"] is False
    saved = (tmp_path / "routing.json").read_text("utf-8")
    assert "notes" in saved and "duration_ms" in saved


def test_notes_test_endpoint_never_500s(routing_client: TestClient) -> None:
    body = routing_client.post("/api/routing/notes", json={"emotion": "rabbia"}).json()
    assert body["ok"] is False  # nessuna porta MIDI aperta in un test
    assert isinstance(body["error"], str)


def test_notes_test_endpoint_rejects_unknown_emotion(routing_client: TestClient) -> None:
    body = routing_client.post("/api/routing/notes", json={"emotion": "invidia"}).json()
    assert body["ok"] is False
    assert "invidia" in body["error"]


# ------------------------------------------------------------------- scene
def test_routing_snapshot_carries_the_scenes(routing_client: TestClient) -> None:
    body = routing_client.get("/api/routing").json()
    assert set(body["scenes"]) == {"accordi", "singole"}
    assert body["active_scene"] in body["scenes"]


def test_scenes_endpoint_lists_them(routing_client: TestClient) -> None:
    body = routing_client.get("/api/scenes").json()
    assert body["ok"] is True
    assert len(body["scenes"]) == 2


def test_apply_scene_switches_the_channel(routing_client: TestClient) -> None:
    res = routing_client.post("/api/scenes/apply", json={"name": "accordi"})
    body = res.json()
    assert body["ok"] is True
    assert body["notes"]["channel"] == 3
    assert body["notes"]["enabled"] is True
    assert body["active_scene"] == "accordi"
    assert body["notes"]["programs"]["rabbia"]["notes"] == [37, 44, 50, 53]


def test_apply_unknown_scene_is_404(routing_client: TestClient) -> None:
    res = routing_client.post("/api/scenes/apply", json={"name": "boh"})
    assert res.status_code == 404
    assert res.json()["ok"] is False


def test_save_and_delete_scene_over_http(routing_client: TestClient) -> None:
    saved = routing_client.post("/api/scenes", json={"name": "mia"}).json()
    assert saved["ok"] is True
    assert "mia" in saved["scenes"]
    assert saved["active_scene"] == "mia"

    gone = routing_client.post("/api/scenes/delete", json={"name": "mia"}).json()
    assert gone["ok"] is True
    assert "mia" not in gone["scenes"]


def test_delete_last_scene_is_refused(routing_client: TestClient) -> None:
    routing_client.post("/api/scenes/delete", json={"name": "accordi"})
    res = routing_client.post("/api/scenes/delete", json={"name": "singole"})
    assert res.status_code == 400
    assert res.json()["ok"] is False


# ------------------------------------------------- monitor dell'uscita
def test_routing_log_endpoint_is_empty_before_anything_leaves(
    routing_client: TestClient,
) -> None:
    body = routing_client.get("/api/routing/log").json()
    assert body["ok"] is True
    assert body["entries"] == []  # nessun canale acceso: nessun messaggio
    assert body["seq"] == 0
    assert body["totals"] == {"osc": 0, "midi": 0}
    assert isinstance(body["rate"], (int, float))


def test_routing_log_is_refused_without_outbound(demo_client: TestClient) -> None:
    body = demo_client.get("/api/routing/log").json()
    assert body["ok"] is False
    assert "disattivata" in body["error"]


def test_routing_log_shows_the_probe_that_left(routing_client: TestClient) -> None:
    """Giro completo: accendo OSC, mando la prova, il nastro la mostra.

    Il datagramma va su un UDP locale senza listener: quello che conta e' che
    l'invio sia riuscito e finito nel nastro, non che qualcuno ascolti.
    """
    snap = routing_client.get("/api/routing").json()
    binding = snap["bindings"]["sentence.valence"]
    binding["osc"]["on"] = True
    res = routing_client.put("/api/routing", json={"bindings": {"sentence.valence": binding}})
    assert res.json()["ok"] is True

    probe = routing_client.post("/api/routing/test", json={"signal": "sentence.valence"}).json()
    assert probe["ok"] is True and probe["sent"] >= 1

    entries = []
    for _ in range(50):
        body = routing_client.get("/api/routing/log").json()
        entries = [e for e in body["entries"] if e["kind"] == "osc"]
        if entries:
            break
        time.sleep(0.02)
    assert entries, "il messaggio OSC non e' comparso nel nastro"
    assert entries[-1]["address"] == "/voce/sentence/valence"
    assert entries[-1]["port"] == 9000
    assert routing_client.get("/api/routing/log?since=0").json()["totals"]["osc"] >= 1
