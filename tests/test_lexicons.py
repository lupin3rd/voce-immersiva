"""Lessici e aggregati di frase.

Il lessico viene caricato da un fixture TSV minimale: i test non dipendono dal
download dei 5 MB di ItEM/ANEW/SUBTLEX ne' dai file in ``data/lexicons``.
"""

import gzip
from pathlib import Path

import pytest

from app.lexicons import (
    EMOTIONS,
    Analyzer,
    Lexicon,
    _aggregate,
    _dominant,
    _morph_candidates,
)


@pytest.fixture()
def lexdir(tmp_path: Path) -> Path:
    item = tmp_path / "item_it.tsv"
    item.write_text(
        "lemma\tpos\t" + "\t".join(EMOTIONS) + "\n"
        "gatto\ts\t0.9\t0.01\t0.02\t0.03\t0.04\t0.05\t0.06\t0.07\n"
        "mangiare\tv\t0.1\t0.2\t0.05\t0.04\t0.03\t0.02\t0.01\t0.0\n",
        encoding="utf-8",
    )
    anew = tmp_path / "anew_it.tsv"
    anew.write_text(
        "lemma\tpos\tvalence\tarousal\tdominance\tconcreteness\timageability\tfamiliarity\tcolfis\n"
        "gatto\ts\t7.5\t4.0\t6.0\t8.0\t8.2\t8.5\t3.1\n",
        encoding="utf-8",
    )
    with gzip.open(tmp_path / "subtlex_it.tsv.gz", "wt", encoding="utf-8") as fh:
        fh.write("F\tgatto\t4.9\n")
        fh.write("L\tgatto\t5.1\n")
        fh.write("F\til\t7.9\n")
    return tmp_path


def test_lexicon_loads_all_three_sources(lexdir: Path) -> None:
    lex = Lexicon(lexdir).load()
    assert lex.stats["item"] == 2
    assert lex.stats["anew"] == 1
    assert lex.stats["subtlex_forms"] == 2
    assert lex.stats["subtlex_lemmas"] == 1


def test_lookup_by_lemma_and_pos(lexdir: Path) -> None:
    lex = Lexicon(lexdir).load()
    entry = lex.get("gatto", lemma="gatto", pos="NOUN")
    assert entry is not None
    assert entry.valence == 7.5
    assert entry.emotions["gioia"] == 0.9


def test_lookup_falls_back_to_surface_form(lexdir: Path) -> None:
    lex = Lexicon(lexdir).load()
    # POS sconosciuto: deve comunque trovare "gatto" provando le tre lettere
    entry = lex.get("gatto", lemma=None, pos=None)
    assert entry is not None and entry.valence == 7.5


def test_lookup_reconstructs_plural_lemma(lexdir: Path) -> None:
    lex = Lexicon(lexdir).load()
    entry = lex.get("gatti", lemma="gatti", pos="NOUN")
    assert entry is not None and entry.lemma == "gatto"


def test_zipf_prefers_surface_form(lexdir: Path) -> None:
    lex = Lexicon(lexdir).load()
    assert lex.zipf("gatto") == 4.9
    assert lex.zipf("gatti", lemma="gatto") == 5.1


def test_morph_candidates_covers_common_verb_forms() -> None:
    assert "mangiare" in _morph_candidates("mangiavano")
    assert "correre" in _morph_candidates("correvano")


def test_dominant_emotion_reports_gap() -> None:
    out = _dominant({"gioia": 0.8, "paura": 0.2})
    assert out == {"name": "gioia", "score": 0.8, "gap": 0.6}
    assert _dominant({}) is None


def _word(**kw) -> dict:
    base = {
        "text": "x",
        "function": False,
        "known": True,
        "emotions": None,
        "valence": None,
        "arousal": None,
        "dominance": None,
        "concreteness": None,
        "imageability": None,
        "familiarity": None,
    }
    base.update(kw)
    return base


def test_aggregate_counts_function_words_separately() -> None:
    """known_ratio deve essere "parole di contenuto note / parole di contenuto".

    Prima del fix il denominatore includeva anche articoli e preposizioni, per
    cui una frase interamente nota non arrivava mai a 1.0.
    """
    words = [
        _word(text="il", function=True, known=False),
        _word(text="gatto", emotions={"gioia": 0.5}),
        _word(text="mangia", emotions={"gioia": 0.2}),
        _word(text="il", function=True, known=False),
        _word(text="topo", emotions={"paura": 0.6}),
    ]
    agg = _aggregate(words)
    assert agg["words"] == 5
    assert agg["content"] == 3
    assert agg["known"] == 3
    assert agg["known_ratio"] == 1.0


def test_aggregate_known_ratio_none_without_content_words() -> None:
    agg = _aggregate([_word(text="il", function=True, known=False)])
    assert agg["content"] == 0
    assert agg["known_ratio"] is None


def test_aggregate_averages_only_known_norms() -> None:
    words = [
        _word(text="gatto", valence=8.0, arousal=4.0),
        _word(text="topo", valence=2.0),  # arousal assente: non deve contare 0
    ]
    agg = _aggregate(words)
    assert agg["valence"] == 5.0
    assert agg["arousal"] == 4.0


def test_analyzer_degrades_without_spacy(lexdir: Path, monkeypatch) -> None:
    import sys

    # `import spacy` con il modulo a None solleva ImportError, che e' il caso
    # reale quando la libreria o il modello non sono installati.
    monkeypatch.setitem(sys.modules, "spacy", None)
    analyzer = Analyzer(Lexicon(lexdir))
    assert analyzer.nlp is None
    out = analyzer.analyze("il gatto")  # tokenizzatore banale, non deve esplodere
    assert [w["text"] for w in out["words"]] == ["il", "gatto"]
