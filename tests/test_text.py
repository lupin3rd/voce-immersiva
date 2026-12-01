"""Fonologia: conteggio sillabe e tessitura consonantica.

La sillabazione e' euristica (nessun modello), quindi i casi limite contano:
finche' non sono fissati qui, ogni ritocco a DIPHTHONGS e' una scommessa.
"""

import pytest

from app.text import phonology, syllables


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("paese", 3),  # pa-e-se, iato
        ("sciame", 2),  # scia-me, "ia" dopo palatale e' un dittongo
        ("aio", 2),  # a-io, iato in apertura
        ("zio", 1),  # zio
        ("casa", 2),
        ("streptitosamente", 6),
        ("", 0),
        ("   ", 0),
    ],
)
def test_syllables(word: str, expected: int) -> None:
    assert syllables(word) == expected


def test_syllables_ignores_case_and_punctuation() -> None:
    assert syllables("Casa,") == syllables("casa")
    assert syllables("PERCHÉ") == syllables("perché")


def test_phonology_empty_word_is_safe() -> None:
    assert phonology("") == {"syllables": 0, "hardness": 0.0, "sonority": 0.0}
    assert phonology("123")["syllables"] == 0


def test_phonology_proportions_bounded() -> None:
    for word in ("gnomo", "strada", "aiuola", "sciame", "treno"):
        result = phonology(word)
        assert 0.0 <= result["hardness"] <= 1.0
        assert 0.0 <= result["sonority"] <= 1.0
        assert result["hardness"] + result["sonority"] <= 1.0 + 1e-9


def test_phonology_hard_vs_sonorous() -> None:
    # "strada" e' tutta occlusive/dentali; "gnomo" e' nasali e liquide
    assert phonology("strada")["hardness"] > phonology("gnomo")["hardness"]
    assert phonology("gnomo")["sonority"] > phonology("strada")["sonority"]
