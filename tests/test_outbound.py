"""Uscita OSC/MIDI: codifica del pacchetto, rimappatura, estrazione dei segnali.

Sono i numeri che escono verso il mondo (luci, video, synth): un errore qui si
vede in scena, non in un log.
"""

import struct

import pytest

from app.outbound import (
    SIGNAL_BY_ID,
    SIGNALS,
    default_binding,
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
