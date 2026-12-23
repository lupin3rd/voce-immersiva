"""Pipeline: metrica del ritardo per parola e statistiche del motore.

Il "ritardo della prima parola" e' il numero che decide se un ASR a blocchi puo'
comandare un'immagine: qui ne fissiamo la formula.
"""

import pytest

from app.pipeline import Stats, _clean, _quality, _timings


def test_clean_collapses_whitespace() -> None:
    assert _clean("  il   gatto \n mangia ") == "il gatto mangia"
    assert _clean("") == ""


def test_timings_empty_without_words_or_final() -> None:
    assert _timings({}, 250.0) == []
    assert _timings({"words": [{"w": "a", "start": 0.0}]}, None) == []


def test_first_word_delay_is_whole_utterance_plus_final_latency() -> None:
    """Una frase di 8.7 s: la PRIMA parola arriva ~8.7 s + latenza finale."""
    meta = {
        "audio_seconds": 8.7,
        "words": [
            {"w": "oggi", "start": 0.0, "end": 0.4, "p": 0.9},
            {"w": "piove", "start": 8.3, "end": 8.6, "p": 0.8},
        ],
    }
    out = _timings(meta, 250.0)
    assert out[0]["delay_ms"] == pytest.approx(8950.0)
    assert out[1]["delay_ms"] == pytest.approx(650.0)


def test_timings_never_negative() -> None:
    meta = {"audio_seconds": 1.0, "words": [{"w": "x", "start": 2.0, "end": 2.2}]}
    out = _timings(meta, 100.0)
    assert out[0]["delay_ms"] == pytest.approx(100.0)


def test_timings_compute_duration() -> None:
    meta = {"audio_seconds": 1.0, "words": [{"w": "x", "start": 0.2, "end": 0.5, "p": 0.7}]}
    out = _timings(meta, 100.0)
    assert out[0]["dur"] == pytest.approx(0.3)
    assert out[0]["p"] == 0.7


def test_quality_keeps_unknown_metrics_as_none() -> None:
    q = _quality({"rms": 0.02})
    assert q["rms"] == 0.02
    assert q["no_speech_prob"] is None


def test_stats_payload_is_json_safe() -> None:
    stats = Stats()
    payload = stats.payload()
    assert payload["utterances"] == 0
    assert payload["rtf_avg"] is None
    stats.add_final(250.0, 5000.0)
    payload = stats.payload()
    assert payload["final_ms"] == 250.0
    assert payload["rtf_avg"] == pytest.approx(0.05, abs=0.01)


def test_stats_extra_puts_word_timings_under_t() -> None:
    from app.lexicons import _attach_timings

    words = [{"text": "gatto"}, {"text": "topo"}]
    timings = [
        {"w": "gatto", "start": 0.0, "end": 0.4, "delay_ms": 100.0},
        {"w": "topo", "start": 0.4, "end": 0.8, "delay_ms": 200.0},
    ]
    _attach_timings(words, timings)
    assert words[0]["t"]["delay_ms"] == 100.0
    assert words[1]["t"]["delay_ms"] == 200.0


def test_same_sentence_in_two_utterances_is_emitted_twice() -> None:
    """Regression: la deduplica del finale non deve attraversare le frasi.

    `_last_final` sopravviveva a `_on_vad_start`: dire due volte la stessa
    frase faceva sparire il secondo finale.
    """
    from app.pipeline import Config, Pipeline

    events: list[dict] = []
    pipeline = Pipeline(Config(), emit=events.append)
    for _ in range(2):
        pipeline._on_vad_start()
        pipeline._on_vad_stop()
        pipeline._on_final("ciao mondo.")

    finals = [e for e in events if e["type"] == "final"]
    assert [e["text"] for e in finals] == ["ciao mondo.", "ciao mondo."]
