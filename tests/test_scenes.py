"""Scene MIDI: due possibilità salvate e richiamate al volo durante il live.

La scena è una `notes` completa (canale, accordi, comportamento): applicarla
non deve toccare modello né microfono, e non deve lasciare note appese.
"""

import json
import time

import pytest

from app.outbound import (
    DOCX_CHORDS,
    DOCX_SINGLE,
    EMOTIONS,
    SCENE_CHORDS,
    SCENE_SINGLE,
    Router,
    default_scenes,
)


class FakeMidi:
    available = True
    ready = True
    open_name = "fake"
    last_error = None

    def __init__(self) -> None:
        self.ons: list[tuple[int, int, int]] = []
        self.offs: list[tuple[int, int]] = []
        self.ccs: list[tuple[int, int, int]] = []
        self.sent = 0

    def send_note_on(self, channel: int, note: int, velocity: int) -> None:
        self.ons.append((channel, note, velocity))

    def send_note_off(self, channel: int, note: int) -> None:
        self.offs.append((channel, note))

    def send_cc(self, channel: int, cc: int, value: int) -> None:
        self.ccs.append((channel, cc, value))

    def open(self, name) -> None:
        return None

    def ports(self) -> list[str]:
        return ["fake"]

    def close(self) -> None:
        return None


def wait_for(predicate, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condizione non raggiunta entro il timeout")


@pytest.fixture()
def router(tmp_path):
    out = Router(path=tmp_path / "routing.json", scenes_path=tmp_path / "scenes.json")
    fake = FakeMidi()
    out.midi = fake
    yield out, fake, tmp_path
    out.close()


def final(emotion: str, score: float = 0.8) -> dict:
    return {
        "type": "final",
        "aggregate": {"emotion": {"name": emotion, "score": score}},
        "words": [],
        "signals": {},
    }


# ------------------------------------------------------------- le due possibilità
def test_default_scenes_are_the_two_from_the_mapping() -> None:
    scenes = default_scenes()
    assert list(scenes) == [SCENE_CHORDS, SCENE_SINGLE]

    chords = scenes[SCENE_CHORDS]
    assert chords["channel"] == 3
    assert chords["enabled"] is True
    for name in EMOTIONS:
        assert chords["programs"][name]["notes"] == list(DOCX_CHORDS[name])
        assert len(chords["programs"][name]["notes"]) == 4

    single = scenes[SCENE_SINGLE]
    assert single["channel"] == 4
    for name in EMOTIONS:
        assert single["programs"][name]["notes"] == list(DOCX_SINGLE[name])
        assert len(single["programs"][name]["notes"]) == 1


def test_scene_values_match_the_docx_notes() -> None:
    scenes = default_scenes()
    assert scenes[SCENE_CHORDS]["programs"]["rabbia"]["notes"] == [37, 44, 50, 53]
    assert scenes[SCENE_CHORDS]["programs"]["sorpresa"]["notes"] == [69, 73, 76, 80]
    assert scenes[SCENE_SINGLE]["programs"]["fiducia"]["notes"] == [83]
    assert scenes[SCENE_SINGLE]["programs"]["rabbia"]["notes"] == [39]


def test_scene_is_armed_and_replaces_by_default() -> None:
    for scene in default_scenes().values():
        assert scene["enabled"] is True
        assert scene["overlap"] == "replace"
        assert scene["retrigger"] is False


# ------------------------------------------------------------------ applicare
def test_apply_scene_switches_channel_and_notes(router) -> None:
    out, fake, _tmp = router
    result = out.apply_scene(SCENE_CHORDS)
    assert result["ok"] is True
    assert out.notes["channel"] == 3
    assert out.active_scene == SCENE_CHORDS

    out.process(final("rabbia"))
    wait_for(lambda: len(fake.ons) == 4)
    assert fake.ons[0] == (2, 37, 100)  # canale 3 -> indice 2, accordo del docx


def test_apply_scene_releases_notes_of_the_previous_scene(router) -> None:
    out, fake, _tmp = router
    out.notes["overlap"] = "latch"
    out.notes["enabled"] = True
    out.process(final("rabbia"))
    wait_for(lambda: len(fake.ons) == 4)

    out.apply_scene(SCENE_SINGLE)
    wait_for(lambda: len(fake.offs) == 4)  # niente accordo appeso dalla scena vecchia
    out.process(final("rabbia"))
    wait_for(lambda: len(fake.ons) == 5)
    assert fake.ons[-1] == (3, 39, 90)  # canale 4, nota singola


def test_apply_scene_allows_the_same_emotion_again(router) -> None:
    """Cambiare scena azzera la memoria del trigger: la stessa emozione risuona."""
    out, fake, _tmp = router
    out.apply_scene(SCENE_CHORDS)
    out.process(final("rabbia"))
    wait_for(lambda: len(fake.ons) == 4)
    out.process(final("rabbia"))
    time.sleep(0.1)
    assert len(fake.ons) == 4  # nessun retrigger senza cambio

    out.apply_scene(SCENE_CHORDS)
    out.process(final("rabbia"))
    wait_for(lambda: len(fake.ons) == 8)


def test_apply_unknown_scene_leaves_everything_alone(router) -> None:
    out, _fake, _tmp = router
    before = json.dumps(out.notes, sort_keys=True)
    result = out.apply_scene("non esiste")
    assert result["ok"] is False
    assert json.dumps(out.notes, sort_keys=True) == before


# ------------------------------------------------------------- salvare e togliere
def test_save_scene_snapshots_the_current_notes(router) -> None:
    out, _fake, tmp_path = router
    out.notes["channel"] = 7
    out.notes["programs"]["rabbia"] = {"on": True, "notes": [70, 71]}
    result = out.save_scene("prova")
    assert result["ok"] is True
    assert out.scenes["prova"]["channel"] == 7
    assert out.scenes["prova"]["programs"]["rabbia"]["notes"] == [70, 71]
    assert out.active_scene == "prova"

    saved = json.loads((tmp_path / "scenes.json").read_text("utf-8"))
    assert saved["active"] == "prova"
    assert saved["scenes"]["prova"]["channel"] == 7


def test_save_scene_rejects_empty_name(router) -> None:
    out, _fake, _tmp = router
    assert out.save_scene("  ")["ok"] is False


def test_delete_scene_keeps_at_least_one(router) -> None:
    out, _fake, _tmp = router
    assert out.delete_scene(SCENE_SINGLE)["ok"] is True
    assert SCENE_SINGLE not in out.scenes
    assert out.delete_scene(SCENE_CHORDS)["ok"] is False
    assert SCENE_CHORDS in out.scenes


def test_scenes_survive_a_restart(tmp_path) -> None:
    path = tmp_path / "routing.json"
    scenes = tmp_path / "scenes.json"
    first = Router(path=path, scenes_path=scenes)
    first.midi = FakeMidi()
    first.notes["channel"] = 6
    first.save_scene("seconda")
    first.apply_scene("seconda")
    first.close()

    second = Router(path=path, scenes_path=scenes)
    second.midi = FakeMidi()
    try:
        assert "seconda" in second.scenes
        assert second.active_scene == "seconda"
        assert second.notes["channel"] == 6
    finally:
        second.close()


def test_broken_scenes_file_falls_back_to_the_defaults(tmp_path) -> None:
    scenes = tmp_path / "scenes.json"
    scenes.write_text("{ questo non e' json", encoding="utf-8")
    out = Router(path=None, scenes_path=scenes)
    out.midi = FakeMidi()
    try:
        assert set(out.scenes) == {SCENE_CHORDS, SCENE_SINGLE}
    finally:
        out.close()


def test_scene_file_is_sanitized(tmp_path) -> None:
    scenes = tmp_path / "scenes.json"
    scenes.write_text(
        json.dumps(
            {
                "active": "x",
                "scenes": {
                    "x": {"channel": 99, "programs": {"rabbia": [400, 40, 41]}},
                    " ": {"channel": 1},
                },
            }
        ),
        encoding="utf-8",
    )
    out = Router(path=None, scenes_path=scenes)
    out.midi = FakeMidi()
    try:
        assert list(out.scenes) == ["x"]  # nome vuoto scartato
        assert out.notes["channel"] == 16
        assert out.notes["programs"]["rabbia"]["notes"] == [40, 41]
    finally:
        out.close()


# --------------------------------------------------------------- modifiche a mano
def test_editing_notes_by_hand_leaves_the_scene(router) -> None:
    out, _fake, _tmp = router
    out.apply_scene(SCENE_CHORDS)
    assert out.active_scene == SCENE_CHORDS
    out.apply({"notes": {**out.notes, "channel": 9}})
    assert out.active_scene is None


def test_snapshot_carries_scenes_for_the_gui(router) -> None:
    out, _fake, _tmp = router
    snap = out.snapshot()
    assert set(snap["scenes"]) == {SCENE_CHORDS, SCENE_SINGLE}
    assert snap["active_scene"] in snap["scenes"]


def test_scene_names_are_short(router) -> None:
    out, _fake, _tmp = router
    assert len(SCENE_CHORDS) <= 8 and len(SCENE_SINGLE) <= 8
    result = out.save_scene("nome-lunghissimo")
    assert result["ok"] is False
    assert "8" in result["error"]
    assert "nome-lunghissimo" not in out.scenes


def test_scene_name_of_eight_characters_is_accepted(router) -> None:
    out, _fake, _tmp = router
    assert out.save_scene("12345678")["ok"] is True


# --------------------------------------------------- persistenza senza perdite
def test_edited_notes_survive_a_restart_without_saving_a_scene(tmp_path) -> None:
    """Regression: le note modificate a mano venivano sovrascritte dalla scena.

    `apply_scene` scriveva `active` in scenes.json; poi una modifica alle note
    finiva solo in routing.json. Al riavvio la scena vecchia vinceva e la
    modifica spariva.
    """
    path, scenes = tmp_path / "routing.json", tmp_path / "scenes.json"
    first = Router(path=path, scenes_path=scenes)
    first.midi = FakeMidi()
    try:
        first.apply_scene(SCENE_CHORDS)
        edited = {**first.notes, "channel": 7, "enabled": True}
        first.apply({"notes": edited})
        assert first.active_scene is None
        assert first.notes["channel"] == 7
    finally:
        first.close()

    second = Router(path=path, scenes_path=scenes)
    second.midi = FakeMidi()
    try:
        assert second.notes["channel"] == 7
        assert second.notes["enabled"] is True
        assert second.active_scene is None
    finally:
        second.close()


def test_applied_scene_stays_active_after_a_restart(tmp_path) -> None:
    path, scenes = tmp_path / "routing.json", tmp_path / "scenes.json"
    first = Router(path=path, scenes_path=scenes)
    first.midi = FakeMidi()
    try:
        first.apply_scene(SCENE_SINGLE)
    finally:
        first.close()

    second = Router(path=path, scenes_path=scenes)
    second.midi = FakeMidi()
    try:
        assert second.active_scene == SCENE_SINGLE
        assert second.notes == second.scenes[SCENE_SINGLE]
        assert second.notes["channel"] == 4
    finally:
        second.close()


def test_updating_bindings_does_not_touch_notes_or_globals(router) -> None:
    out, _fake, _tmp = router
    out.notes["channel"] = 5
    out.notes["enabled"] = True
    out.globals["osc"]["port"] = 9100
    binding = out.bindings["word.salience"]
    binding["osc"]["on"] = True

    out.apply({"bindings": {"word.salience": binding}})

    assert out.notes["channel"] == 5
    assert out.notes["enabled"] is True
    assert out.globals["osc"]["port"] == 9100
    assert out.bindings["word.salience"]["osc"]["on"] is True


def test_malformed_sections_do_not_crash_apply(router) -> None:
    """Il JSON arriva dall'esterno: una sezione del tipo sbagliato non deve 500."""
    out, _fake, _tmp = router
    before_notes = json.dumps(out.notes, sort_keys=True)
    before_globals = json.dumps(out.globals, sort_keys=True)

    for payload in ({"osc": "x"}, {"midi": 5}, {"bindings": "x"}, {"notes": 3}):
        result = out.apply(payload)
        assert isinstance(result, dict) and "bindings" in result  # nessuna eccezione

    assert json.dumps(out.globals, sort_keys=True) == before_globals
    assert json.dumps(out.notes, sort_keys=True) == before_notes


def test_editing_only_notes_keeps_bindings(router) -> None:
    out, _fake, _tmp = router
    out.bindings["word.salience"]["midi"]["on"] = True
    out.apply({"notes": {**out.notes, "channel": 6}})
    assert out.bindings["word.salience"]["midi"]["on"] is True
    assert out.notes["channel"] == 6
