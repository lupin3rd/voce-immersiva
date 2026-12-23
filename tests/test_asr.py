"""Filtro anti-allucinazione: la decisione "mostra / scarta" e il suo motivo.

Sono le soglie che decidono se il pubblico vede una frase sbagliata: vanno
fissate qui, non scoperte a teatro.
"""

import numpy as np
import pytest

from app.asr import GateConfig, judge, unknown_ratio


class FakeLexicon:
    def __init__(self, zipfs: dict[str, float]) -> None:
        self._zipfs = zipfs

    def zipf(self, word: str, lemma: str | None = None) -> float | None:
        return self._zipfs.get(word.lower())


GOOD_META = {
    "rms": 0.05,
    "avg_logprob": -0.25,
    "no_speech_prob": 0.10,
    "compression_ratio": 1.4,
}


def test_gate_disabled_accepts_everything() -> None:
    ok, reason = judge("", {}, GateConfig(enabled=False))
    assert ok and reason is None


def test_clean_text_accepted() -> None:
    ok, reason = judge("Il gatto mangia il topo.", GOOD_META, GateConfig())
    assert ok and reason is None


@pytest.mark.parametrize(
    ("meta", "needle"),
    [
        ({"rms": 0.001}, "segnale basso"),
        ({"compression_ratio": 5.0}, "ripetitivo"),
        ({"no_speech_prob": 0.95}, "silenzio"),
        ({"avg_logprob": -2.0}, "bassa confidenza"),
    ],
)
def test_gate_rejects_with_human_reason(meta: dict, needle: str) -> None:
    ok, reason = judge("frase qualsiasi", {**GOOD_META, **meta}, GateConfig())
    assert not ok
    assert reason is not None and needle in reason


def test_gate_rejects_too_short_text() -> None:
    ok, reason = judge("a", GOOD_META, GateConfig())
    assert not ok and reason == "testo vuoto"


def test_unknown_ratio_counts_out_of_vocabulary_tokens() -> None:
    lex = FakeLexicon({"il": 7.5, "gatto": 5.0, "mangia": 5.0, "topo": 4.0})
    assert unknown_ratio("il gatto mangia il topo", lex) == 0.0
    # una parola su due fuori vocabolario
    assert unknown_ratio("gatto blorf", lex) == 0.5


def test_unknown_ratio_none_on_empty_text() -> None:
    assert unknown_ratio("", FakeLexicon({})) is None


def test_implausible_words_rejected_only_when_decoder_unsure() -> None:
    gate = GateConfig()
    # decoder sicuro + parole rare: passa (l'italiano vero usa parole rare)
    ok, _ = judge("il blorf", {**GOOD_META, "avg_logprob": -0.2}, gate, unknown=0.5)
    assert ok
    # decoder incerto + parole rare: allucinazione
    ok, reason = judge("il blorf", {**GOOD_META, "avg_logprob": -0.8}, gate, unknown=0.5)
    assert not ok and "implausibili" in (reason or "")


def test_presets_are_ordered_by_strictness() -> None:
    from app.asr import GATE_PRESETS

    strict = GateConfig(**GATE_PRESETS["strict"])
    loose = GateConfig(**GATE_PRESETS["loose"])
    assert strict.logprob > loose.logprob  # meno permissivo
    assert strict.max_unknown_ratio < loose.max_unknown_ratio


def test_rms_of_silence_and_tone() -> None:
    from app.asr import _rms

    assert _rms(np.zeros(1600, dtype=np.float32)) == 0.0
    assert _rms(np.array([], dtype=np.float32)) == 0.0
    assert _rms(np.full(1600, 0.5, dtype=np.float32)) == pytest.approx(0.5)


def test_unknown_ratio_without_lexicons_is_unknown_not_all_unknown(tmp_path) -> None:
    """Senza lessici caricati non si puo' dire che le parole sono implausibili."""
    from app.lexicons import Lexicon

    lex = Lexicon(tmp_path)  # cartella vuota: nessun TSV
    assert unknown_ratio("il gatto mangia", lex) is None
    # e il gate non scarta una frase solo per questo
    ok, _ = judge("il gatto mangia", {**GOOD_META, "avg_logprob": -0.8}, GateConfig(), unknown=None)
    assert ok
