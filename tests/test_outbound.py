"""Uscita OSC/MIDI: codifica del pacchetto, rimappatura, estrazione dei segnali.

Sono i numeri che escono verso il mondo (luci, video, synth): un errore qui si
vede in scena, non in un log.
"""

import struct
import time

import pytest

from app.outbound import (
    SIGNAL_BY_ID,
    SIGNALS,
    Router,
    default_binding,
    default_notes,
    extract,
    osc_message,
    remap,
)


def test_osc_message_is_osc_1_0() -> None:
    address = "/voce/frase/valenza"
    packet = osc_message(address, 0.5)
    # indirizzo + padding a 4 byte, typetag ",f", poi float32 big-endian
    pad = 4 - len(address) % 4
    assert packet.startswith(address.encode() + b"\x00" * pad)
    assert packet.endswith(struct.pack(">f", 0.5))
    assert b",f\x00\x00" in packet


def test_osc_padding_always_multiple_of_four() -> None:
    for address in ("/a", "/ab", "/abc", "/abcd", "/abcdefg"):
        packet = osc_message(address, 0.0)
        body = packet.split(b",f")[0]
        assert len(body) % 4 == 0


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0.0, 0.0),
        (9.0, 1.0),
        (-3.0, 0.0),  # sotto il minimo: taglia, non avvolge
        (99.0, 1.0),
        (4.5, 0.5),
    ],
)
def test_remap_clamps_instead_of_wrapping(value: float, expected: float) -> None:
    assert remap(value, 0.0, 9.0, 0.0, 1.0) == pytest.approx(expected)


def test_remap_degenerate_source_range_is_centred() -> None:
    assert remap(5.0, 1.0, 1.0, 0.0, 1.0) == pytest.approx(0.5)


def test_signal_ids_are_unique_and_slug_safe() -> None:
    ids = [s.id for s in SIGNALS]
    assert len(ids) == len(set(ids))
    assert all(s.id and s.id.replace(".", "").replace("_", "").isalnum() for s in SIGNALS)


def test_extract_uses_last_content_word() -> None:
    event = {
        "aggregate": {"words": 2, "content": 2, "known": 2, "valence": 6.0},
        "metrics": {"final_ms": 250.0},
        "words": [
            {"emotion": {"score": 0.9, "gap": 0.4}, "valence": 1.0},
            {"emotion": {"score": 0.3, "gap": 0.1}, "valence": 7.0},
        ],
    }
    out = extract(event)
    assert out["sentence.valence"] == 6.0
    assert out["engine.final_ms"] == 250.0
    # l'ultima parola che ha davvero il campo vince
    assert out["word.valence"] == 7.0
    assert out["word.salience"] == 0.3


def test_extract_never_emits_none() -> None:
    out = extract({"aggregate": {}, "metrics": {}, "words": []})
    assert all(v is None for v in out.values())


def test_extract_computes_known_ratio_over_content_words() -> None:
    """Regression: prima il denominatore includeva le parole funzionali."""
    event = {
        "aggregate": {"words": 5, "content": 3, "known": 3},
        "metrics": {},
        "words": [],
    }
    out = extract(event)
    assert out["sentence.known_ratio"] == pytest.approx(1.0)


def test_default_binding_range_matches_signal() -> None:
    signal = SIGNAL_BY_ID["sentence.valence"]
    binding = default_binding(0, signal)
    assert binding["source"] == {"min": signal.lo, "max": signal.hi}
    assert binding["osc"]["on"] is False
    assert binding["midi"]["on"] is False


# ------------------------------------------------- monitor dell'uscita
# Il nastro deve mostrare quello che e' uscito *davvero* (thread di uscita),
# non quello che era acceso nella configurazione. Questi test usano un finto
# socket e un finto midi: nessuna porta vera, nessuna rete.


class FakeOsc:
    """Sostituto di OscOut: nessun datagram, solo il conteggio degli invii."""

    def __init__(self, error: str | None = None) -> None:
        self.sent = 0
        self.last_error = error
        self.error = error
        self.messages: list[tuple[str, int, str, float]] = []

    def send(self, host: str, port: int, address: str, value: float) -> bool:
        if self.error:
            self.last_error = self.error
            return False
        self.sent += 1
        self.last_error = None
        self.messages.append((host, port, address, value))
        return True

    def close(self) -> None:
        return None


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
        self.sent += 1

    def send_note_off(self, channel: int, note: int) -> None:
        self.offs.append((channel, note))
        self.sent += 1

    def send_cc(self, channel: int, cc: int, value: int) -> None:
        self.ccs.append((channel, cc, value))
        self.sent += 1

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
def monitor():
    out = Router(path=None)
    out.osc.close()
    out.midi.close()
    out.osc = FakeOsc()
    out.midi = FakeMidi()
    yield out
    out.close()


def test_tail_records_the_osc_message_that_left(monitor: Router) -> None:
    monitor.bindings["sentence.valence"]["osc"]["on"] = True
    monitor._dispatch("sentence.valence", 5.0)  # 5 su 1..9 -> 0.5 su 0..1
    wait_for(lambda: monitor.tail(0)["entries"])
    entry = monitor.tail(0)["entries"][-1]
    assert entry["kind"] == "osc"
    assert entry["address"] == "/voce/sentence/valence"
    assert entry["value"] == pytest.approx(0.5, abs=1e-3)
    assert entry["port"] == 9000
    assert entry["t"] > 0


def test_tail_since_returns_only_the_new_entries(monitor: Router) -> None:
    monitor.bindings["word.salience"]["midi"]["on"] = True
    monitor._dispatch("word.salience", 0.5)
    wait_for(lambda: monitor.tail(0)["entries"])
    seq = monitor.tail(0)["seq"]

    monitor._dispatch("word.salience", 0.75)
    wait_for(lambda: monitor.tail(seq)["entries"])
    fresh = monitor.tail(seq)["entries"]
    assert [e["kind"] for e in fresh] == ["cc"]
    assert fresh[0]["seq"] > seq
    assert fresh[0]["channel"] == 1
    assert fresh[0]["cc"] == monitor.bindings["word.salience"]["midi"]["cc"]


def test_tail_reports_an_error_once_not_at_every_message(monitor: Router) -> None:
    monitor.osc = FakeOsc(error="OSCError: host irraggiungibile")
    monitor.bindings["sentence.valence"]["osc"]["on"] = True
    for _ in range(3):
        monitor._dispatch("sentence.valence", 2.0)
    wait_for(lambda: any(e["kind"] == "error" for e in monitor.tail(0)["entries"]))
    time.sleep(0.1)
    errors = [e for e in monitor.tail(0)["entries"] if e["kind"] == "error"]
    assert len(errors) == 1
    assert "irraggiungibile" in errors[0]["text"]
    assert errors[0]["channel"] == "OSC"


def test_tail_shows_the_notes_of_a_chord(monitor: Router) -> None:
    monitor.notes = default_notes()
    monitor.notes["enabled"] = True
    monitor._push(("notes", 2, (60, 64), 100, 20, "replace", 0))
    wait_for(
        lambda: len([e for e in monitor.tail(0)["entries"] if e["kind"] in ("on", "off")]) >= 4
    )
    entries = [e for e in monitor.tail(0)["entries"] if e["kind"] in ("on", "off")]
    assert [e["kind"] for e in entries] == ["on", "on", "off", "off"]
    assert entries[0]["note"] == 60
    assert entries[0]["velocity"] == 100
    assert entries[0]["channel"] == 3  # canale 0-based 2 -> mostrato 3


def test_tail_carries_totals_and_base_rate(monitor: Router) -> None:
    body = monitor.tail(0)
    assert body["totals"] == {"osc": 0, "midi": 0}
    assert body["rate"] >= 0
    assert body["entries"] == []
    # i backend sono gli stessi dello snapshot: la GUI non deve chiedere altro
    assert body["backends"]["midi"]["open"] == "fake"


def test_full_queue_never_drops_notes_or_release(monitor: Router) -> None:
    """Regression: con la coda piena si scarta un continuo, mai una nota."""
    import queue

    monitor.close()  # ferma il thread: la coda non viene consumata
    monitor._q = queue.Queue(maxsize=3)
    monitor._push(("osc", "127.0.0.1", 9000, "/voce/a", 0.1))
    monitor._push(("osc", "127.0.0.1", 9000, "/voce/b", 0.2))
    monitor._push(("notes", 0, (60, 64), 100, 100, "replace", 0))
    monitor._push(("release",))

    kinds = []
    while not monitor._q.empty():
        kinds.append(monitor._q.get_nowait()[0])
    assert "notes" in kinds
    assert "release" in kinds
    assert kinds.count("osc") == 1  # uno dei due continui e' stato scartato


def test_tail_reports_the_oldest_retained_seq(monitor: Router) -> None:
    """La GUI capisce se in pausa il deque ha ruotato e ha perso messaggi."""
    monitor.bindings["word.salience"]["midi"]["on"] = True
    monitor._dispatch("word.salience", 0.5)
    wait_for(lambda: monitor.tail(0)["entries"])
    body = monitor.tail(0)
    assert body["oldest"] == 1
    assert body["seq"] >= 1
