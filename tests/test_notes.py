"""Accordi MIDI per emozione: la sensazione prevalente diventa un evento.

Il punto delicato non è mandare le note (quello è mido), è *quando* mandarle:
al cambio di emozione dominante, non a ogni aggiornamento del parziale.
"""

import time

import pytest

from app.outbound import (
    EMOTIONS,
    Router,
    _sanitize_notes,
    default_notes,
    default_programs,
)


class FakeMidi:
    """Sostituto di MidiOut: registra note e CC senza aprire porte vere."""

    available = True
    ready = True
    open_name = "fake"
    last_error = None

    def __init__(self) -> None:
        self.ons: list[tuple[int, int, int]] = []
        self.offs: list[tuple[int, int]] = []
        self.ccs: list[tuple[int, int, int]] = []
        # istante di arrivo di ogni note_on, per verificare l'arpeggio
        self.on_times: list[float] = []
        self.sent = 0

    def send_note_on(self, channel: int, note: int, velocity: int) -> None:
        self.ons.append((channel, note, velocity))
        self.on_times.append(time.monotonic())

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


@pytest.fixture()
def router():
    out = Router(path=None)
    fake = FakeMidi()
    out.midi = fake
    out.notes = default_notes()
    out.notes["enabled"] = True
    out.notes["min_interval_ms"] = 0
    yield out, fake
    out.close()


def wait_for(predicate, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condizione non raggiunta entro il timeout")


def final(emotion: str, score: float = 0.8, **extra) -> dict:
    return {
        "type": "final",
        "aggregate": {"emotion": {"name": emotion, "score": score}},
        "words": [],
        "signals": {},
        **extra,
    }


def test_default_programs_cover_every_emotion_with_four_notes() -> None:
    programs = default_programs()
    assert set(programs) == set(EMOTIONS)
    for name, program in programs.items():
        assert program["on"] is True
        assert 1 <= len(program["notes"]) <= 8, name
        assert all(0 <= note <= 127 for note in program["notes"]), name


def test_notes_are_off_by_default() -> None:
    cfg = default_notes()
    assert cfg["enabled"] is False
    assert cfg["source"] == "sentence"
    assert cfg["duration_ms"] > 0


def test_chord_fires_as_a_chord_on_the_configured_channel(router) -> None:
    out, fake = router
    out.notes["programs"]["rabbia"] = {"on": True, "notes": [48, 54, 55, 61]}
    out.notes["channel"] = 3

    out.process(final("rabbia"))
    wait_for(lambda: len(fake.ons) == 4)
    assert fake.ons == [(2, 48, 100), (2, 54, 100), (2, 55, 100), (2, 61, 100)]


def test_same_emotion_twice_does_not_retrigger(router) -> None:
    out, fake = router
    out.process(final("rabbia"))
    wait_for(lambda: len(fake.ons) == 4)
    out.process(final("rabbia"))
    out.process(final("rabbia"))
    time.sleep(0.1)
    assert len(fake.ons) == 4  # un solo accordo


def test_new_dominant_emotion_triggers_again(router) -> None:
    out, fake = router
    out.process(final("rabbia"))
    wait_for(lambda: len(fake.ons) == 4)
    out.process(final("gioia"))
    wait_for(lambda: len(fake.ons) == 8)


def test_retrigger_option_resends_the_same_emotion(router) -> None:
    out, fake = router
    out.notes["retrigger"] = True
    out.process(final("paura"))
    wait_for(lambda: len(fake.ons) == 4)
    out.process(final("paura"))
    wait_for(lambda: len(fake.ons) == 8)


def test_threshold_skips_faint_emotions(router) -> None:
    out, fake = router
    out.notes["threshold"] = 0.6
    out.process(final("rabbia", score=0.4))
    time.sleep(0.1)
    assert fake.ons == []
    out.process(final("rabbia", score=0.7))
    wait_for(lambda: len(fake.ons) == 4)


def test_disabled_program_is_silent(router) -> None:
    out, fake = router
    out.notes["programs"]["rabbia"]["on"] = False
    out.process(final("rabbia"))
    time.sleep(0.1)
    assert fake.ons == []


def test_empty_notes_list_is_silent(router) -> None:
    out, fake = router
    out.notes["programs"]["rabbia"]["notes"] = []
    out.process(final("rabbia"))
    time.sleep(0.1)
    assert fake.ons == []


def test_master_switch_off_is_silent(router) -> None:
    out, fake = router
    out.notes["enabled"] = False
    out.process(final("rabbia"))
    time.sleep(0.1)
    assert fake.ons == []


def test_min_interval_blocks_a_second_chord(router) -> None:
    out, fake = router
    out.notes["min_interval_ms"] = 5000
    out.process(final("rabbia"))
    wait_for(lambda: len(fake.ons) == 4)
    out.process(final("gioia"))  # emozione diversa, ma troppo presto
    time.sleep(0.1)
    assert len(fake.ons) == 4


def test_partials_do_not_fire_sentence_chords(router) -> None:
    out, fake = router
    partial = final("rabbia")
    partial["type"] = "partial"
    out.process(partial)
    time.sleep(0.1)
    assert fake.ons == []


def test_word_source_reads_the_last_word_with_emotions(router) -> None:
    out, fake = router
    out.notes["source"] = "word"
    out.notes["programs"]["tristezza"] = {"on": True, "notes": [57, 60, 64]}
    event = final("gioia")
    event["type"] = "partial"
    event["words"] = [
        {"emotions": {"gioia": 0.9}},
        {"emotions": {"tristezza": 0.8, "gioia": 0.1}},
    ]
    out.process(event)
    wait_for(lambda: len(fake.ons) == 3)
    assert [note for _, note, _ in fake.ons] == [57, 60, 64]


def test_no_emotion_means_no_chord(router) -> None:
    out, fake = router
    out.process({"type": "final", "aggregate": {"emotion": None}, "words": [], "signals": {}})
    time.sleep(0.1)
    assert fake.ons == []


def test_notes_are_released_after_the_duration(router) -> None:
    out, fake = router
    out.notes["duration_ms"] = 60
    out.process(final("rabbia"))
    wait_for(lambda: len(fake.ons) == 4)
    wait_for(lambda: len(fake.offs) == 4)
    assert sorted(note for _, note in fake.offs) == sorted(note for _, note, _ in fake.ons)


def test_velocity_can_follow_the_intensity(router) -> None:
    out, fake = router
    out.notes["velocity_mode"] = "score"
    out.notes["velocity"] = 120
    out.process(final("rabbia", score=1.0))
    wait_for(lambda: len(fake.ons) == 4)
    assert all(velocity == 120 for _, _, velocity in fake.ons)


def test_close_releases_notes_still_pressed() -> None:
    out = Router(path=None)
    fake = FakeMidi()
    out.midi = fake
    out.notes = default_notes()
    out.notes.update({"enabled": True, "min_interval_ms": 0, "duration_ms": 5000})
    out.process(final("rabbia"))
    wait_for(lambda: len(fake.ons) == 4)
    out.close()  # la chiusura non deve lasciare note appese nel synth
    assert len(fake.offs) == 4


def test_test_notes_sends_even_when_disabled(router) -> None:
    out, fake = router
    out.notes["enabled"] = False
    result = out.test_notes("gioia")
    assert result["ok"] is True
    wait_for(lambda: len(fake.ons) == 4)


def test_test_notes_reports_unknown_emotion(router) -> None:
    out, _fake = router
    assert out.test_notes("invidia")["ok"] is False


def test_test_notes_needs_an_open_port(router) -> None:
    out, fake = router
    fake.ready = False
    result = out.test_notes("gioia")
    assert result["ok"] is False
    assert "porta" in result["error"]


def test_catalog_and_note_cc_coexist(router) -> None:
    """Un accordo e un CC continuo possono uscire insieme sullo stesso canale."""
    out, fake = router
    binding = out.bindings["sentence.valence"]
    binding["midi"].update({"on": True, "channel": 1, "cc": 11, "min": 1, "max": 127})
    event = final("rabbia")
    event["signals"] = {"sentence.valence": 9.0}
    out.process(event)
    wait_for(lambda: len(fake.ons) == 4 and fake.ccs)
    assert fake.ccs[0][1] == 11


# ------------------------------------------------------------------ sanificare
def test_sanitize_notes_clamps_and_completes() -> None:
    cfg = _sanitize_notes(
        {
            "enabled": "yes",
            "channel": 99,
            "velocity": 1000,
            "duration_ms": 1,
            "min_interval_ms": -5,
            "threshold": 4,
            "source": "boh",
            "velocity_mode": "boh",
            "programs": {"rabbia": {"on": False, "notes": [400, 60, 60, 61.4]}},
        }
    )
    assert cfg["enabled"] is True
    assert cfg["channel"] == 16
    assert cfg["velocity"] == 127
    assert cfg["duration_ms"] == 20
    assert cfg["min_interval_ms"] == 0
    assert cfg["threshold"] == 1.0
    assert cfg["source"] == "sentence"
    assert cfg["velocity_mode"] == "fixed"
    # note fuori range scartate, duplicate tolte, float arrotondati
    assert cfg["programs"]["rabbia"] == {"on": False, "notes": [60, 61]}
    # le emozioni non nominate restano ai default
    assert cfg["programs"]["gioia"]["notes"] == list(default_programs()["gioia"]["notes"])


def test_sanitize_notes_accepts_short_form_and_strings() -> None:
    cfg = _sanitize_notes({"programs": {"rabbia": [48, 54, 55, 61], "paura": "49 52 55"}})
    assert cfg["programs"]["rabbia"]["notes"] == [48, 54, 55, 61]
    assert cfg["programs"]["paura"]["notes"] == [49, 52, 55]


def test_sanitize_notes_caps_the_chord_size() -> None:
    cfg = _sanitize_notes({"programs": {"rabbia": {"notes": list(range(40, 60))}}})
    assert len(cfg["programs"]["rabbia"]["notes"]) == 8


def test_sanitize_notes_survives_garbage() -> None:
    assert _sanitize_notes(None) == default_notes()
    assert _sanitize_notes({"programs": "niente"})["programs"] == default_programs()


def test_word_source_respects_the_partials_switch(router) -> None:
    out, fake = router
    out.notes["source"] = "word"
    out.globals["send_partials"] = False
    event = final("rabbia")
    event["type"] = "partial"
    event["words"] = [{"emotions": {"rabbia": 0.9}}]
    out.process(event)
    time.sleep(0.1)
    assert fake.ons == []
    event["type"] = "final"  # il finale passa comunque
    out.process(event)
    wait_for(lambda: len(fake.ons) == 4)


# --------------------------------------------------- comportamento degli accordi
def test_replace_cuts_the_previous_chord(router) -> None:
    out, fake = router
    out.notes["duration_ms"] = 2000  # lungo: se non lo si taglia, resta appeso
    out.process(final("rabbia"))
    wait_for(lambda: len(fake.ons) == 4)
    out.process(final("gioia"))
    wait_for(lambda: len(fake.ons) == 8)
    # il vecchio accordo e' stato spento subito, non dopo 2 s
    wait_for(lambda: len(fake.offs) == 4)
    assert sorted(note for _, note in fake.offs) == [48, 54, 55, 61]


def test_add_lets_the_previous_chord_decay(router) -> None:
    out, fake = router
    out.notes["overlap"] = "add"
    out.notes["duration_ms"] = 200
    out.process(final("rabbia"))
    wait_for(lambda: len(fake.ons) == 4)
    out.process(final("gioia"))
    wait_for(lambda: len(fake.ons) == 8)
    time.sleep(0.05)
    assert fake.offs == []  # il primo accordo sta ancora morendo da solo
    wait_for(lambda: len(fake.offs) == 8, timeout=3.0)


def test_latch_holds_the_chord_until_the_next_one(router) -> None:
    out, fake = router
    out.notes["overlap"] = "latch"
    out.notes["duration_ms"] = 60
    out.process(final("rabbia"))
    wait_for(lambda: len(fake.ons) == 4)
    time.sleep(0.25)  # molto oltre la durata: con latch non deve spegnersi
    assert fake.offs == []
    out.process(final("gioia"))
    wait_for(lambda: len(fake.ons) == 8)
    wait_for(lambda: len(fake.offs) == 4)  # il primo viene lasciato
    assert sorted(note for _, note in fake.offs) == [48, 54, 55, 61]


def test_release_notes_leaves_everything(router) -> None:
    out, fake = router
    out.notes["overlap"] = "latch"
    out.process(final("rabbia"))
    wait_for(lambda: len(fake.ons) == 4)
    out.release_notes()
    wait_for(lambda: len(fake.offs) == 4)


def test_strum_spaces_the_note_ons(router) -> None:
    out, fake = router
    out.notes["strum_ms"] = 120
    out.notes["programs"]["rabbia"] = {"on": True, "notes": [48, 54, 55]}
    out.process(final("rabbia"))
    wait_for(lambda: len(fake.ons) == 3, timeout=3.0)
    first, second, third = fake.on_times
    assert second - first >= 0.08
    assert third - second >= 0.08


def test_transpose_shifts_the_whole_chord(router) -> None:
    out, fake = router
    out.notes["programs"]["rabbia"] = {"on": True, "notes": [48, 54, 55, 61]}
    out.notes["transpose"] = 3
    out.process(final("rabbia"))
    wait_for(lambda: len(fake.ons) == 4)
    assert [note for _, note, _ in fake.ons] == [51, 57, 58, 64]


def test_transpose_drops_notes_that_leave_the_range(router) -> None:
    out, fake = router
    out.notes["programs"]["rabbia"] = {"on": True, "notes": [120, 124, 60]}
    out.notes["transpose"] = 12
    out.process(final("rabbia"))
    wait_for(lambda: len(fake.ons) == 1)
    time.sleep(0.1)
    assert [note for _, note, _ in fake.ons] == [72]


def test_test_notes_uses_transpose_and_always_replaces(router) -> None:
    out, fake = router
    out.notes["overlap"] = "latch"
    out.notes["transpose"] = -2
    out.notes["duration_ms"] = 60
    result = out.test_notes("rabbia")
    assert result["notes"] == [46, 52, 53, 59]
    wait_for(lambda: len(fake.ons) == 4)
    # la prova non deve restare premuta, anche con overlap latch
    wait_for(lambda: len(fake.offs) == 4)


def test_sanitize_overlap_transpose_strum() -> None:
    from app.outbound import _sanitize_notes

    cfg = _sanitize_notes({"overlap": "LATCH", "transpose": -99, "strum_ms": 99999})
    assert cfg["overlap"] == "latch"
    assert cfg["transpose"] == -12
    assert cfg["strum_ms"] == 200
    assert _sanitize_notes({"overlap": "boh"})["overlap"] == "replace"
