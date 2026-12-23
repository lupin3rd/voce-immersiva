"""Lessici italiani: ItEM (emozioni), ANEW-It (valenza/arousal/concretezza), SUBTLEX-IT (frequenza).

Tutti i file sono preprocessati da ``scripts/fetch_resources.py`` in TSV compatti
dentro ``data/lexicons``. Il caricamento e' lazy e thread-safe dopo il primo uso.

Fonti
-----
ItEM      Passaro & Lenci (2016), Universita' di Pisa — CC BY-NC-SA
ANEW-It   Montefinese, Ambrosini, Fairfield & Mammarella (2014) — uso di ricerca
SUBTLEX-IT Gimenes & New (2015), OSF zg7sc — CC BY-SA
"""

from __future__ import annotations

import gzip
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path

from .paths import lexicons_dir

log = logging.getLogger("voce.lexicons")

EMOTIONS = ("gioia", "tristezza", "rabbia", "paura", "fiducia", "disgusto", "sorpresa", "attese")

# ItEM usa suffissi di parte del discorso: -s sostantivo, -a aggettivo, -v verbo
POS_TO_LETTER = {
    "NOUN": "s",
    "PROPN": "s",
    "ADJ": "a",
    "VERB": "v",
    "AUX": "v",
}

# Ricostruzione morfologica: il lemmatizzatore di spaCy per l'italiano e' un
# lookup e sbaglia spesso i verbi ("correvano" -> "esscorreve"). Queste regole
# coprono desinenze frequenti e bastano a ritrovare il lemma nel lessico.
INFINITIVE_RULES: tuple[tuple[str, str], ...] = (
    # indicativo / congiuntivo / gerundio
    ("avano", "are"), ("avamo", "are"), ("avate", "are"), ("ava", "are"),
    ("avi", "are"), ("avo", "are"), ("ando", "are"), ("ato", "are"),
    ("ata", "are"), ("ati", "are"), ("ate", "are"),
    ("evano", "ere"), ("evamo", "ere"), ("evate", "ere"), ("eva", "ere"),
    ("evi", "ere"), ("evo", "ere"), ("endo", "ere"), ("uto", "ere"),
    ("uta", "ere"), ("uti", "ere"), ("ute", "ere"),
    ("ivano", "ire"), ("ivamo", "ire"), ("ivate", "ire"), ("iva", "ire"),
    ("ivi", "ire"), ("ivo", "ire"), ("ito", "ire"), ("ita", "ire"),
    ("iti", "ire"), ("ite", "ire"), ("isco", "ire"), ("isci", "ire"),
    ("isce", "ire"), ("iscono", "ire"),
    # participi e passati remoti irregolari frequenti
    ("arono", "are"), ("erono", "ere"), ("irono", "ire"),
)

PLURAL_RULES: tuple[tuple[str, str], ...] = (
    ("che", "ca"), ("chi", "co"), ("ghe", "ga"), ("ghi", "go"),
    ("i", "o"), ("i", "e"), ("e", "a"), ("a", "o"),
)


def _morph_candidates(word: str) -> list[str]:
    """Lemmi plausibili ricostruiti per suffisso (nessun modello richiesto)."""
    out: list[str] = []
    for suffix, ending in INFINITIVE_RULES:
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            out.append(word[: -len(suffix)] + ending)
    for suffix, ending in PLURAL_RULES:
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            out.append(word[: -len(suffix)] + ending)
    return out

DEFAULT_DIR = lexicons_dir()

# Parti del discorso che non portano contenuto lessicale: niente colore emotivo.
FUNCTION_POS = frozenset({"DET", "ADP", "CCONJ", "SCONJ", "PRON", "AUX", "PART", "PUNCT", "NUM", "SYM", "X"})

# Verbi leggeri: ItEM li colora ("avere" -> fiducia) ma in frase non dicono nulla.
LIGHT_LEMMAS = frozenset({"essere", "avere", "stare", "potere", "volere", "dovere", "fare"})

# Avverbi e connettivi grammaticali: POS di spaCy li tratta come "contenuto",
# ma non portano nessuna informazione lessicale utile alla scena.
GRAMMAR_LEMMAS = frozenset({
    "non", "più", "già", "anche", "ancora", "sempre", "mai", "molto", "poco",
    "troppo", "qui", "qua", "lì", "là", "così", "come", "quando", "dove",
    "perché", "se", "che", "chi", "cui", "ci", "ne", "allora", "quindi",
})


def _num(value: str) -> float | None:
    try:
        out = float(value.replace(",", "."))
    except (TypeError, ValueError):
        return None
    return out


@dataclass(slots=True)
class Entry:
    """Profilo lessicale di un lemma (una voce per lemma+parte del discorso)."""

    lemma: str
    pos: str = ""  # "s" | "a" | "v"
    emotions: dict[str, float] = field(default_factory=dict)
    valence: float | None = None
    arousal: float | None = None
    dominance: float | None = None
    concreteness: float | None = None
    imageability: float | None = None
    familiarity: float | None = None
    colfis: float | None = None

    def sources(self) -> list[str]:
        out = []
        if self.emotions:
            out.append("item")
        if self.valence is not None:
            out.append("anew")
        return out


class Lexicon:
    """Tabella unica lemma:pos -> Entry, piu' frequenze per forma superficiale."""

    def __init__(self, directory: Path | None = None) -> None:
        self.dir = Path(directory) if directory else lexicons_dir()
        self.entries: dict[str, Entry] = {}
        self.form_zipf: dict[str, float] = {}
        self.lemma_zipf: dict[str, float] = {}
        self.loaded = False
        self.stats: dict[str, int] = {}
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- load
    def load(self) -> Lexicon:
        with self._lock:
            if self.loaded:
                return self
            self._load_item()
            self._load_anew()
            self._load_subtlex()
            self.loaded = True
            if not self.entries and not self.form_zipf and not self.lemma_zipf:
                log.warning(
                    "nessun lessico trovato in %s: il profilo lessicale resta vuoto "
                    "(esegui scripts/fetch_resources.py)",
                    self.dir,
                )
        return self

    def _key(self, lemma: str, pos: str) -> str:
        return f"{lemma}:{pos}"

    def _slot(self, lemma: str, pos: str) -> Entry:
        k = self._key(lemma, pos)
        entry = self.entries.get(k)
        if entry is None:
            entry = Entry(lemma=lemma, pos=pos)
            self.entries[k] = entry
        return entry

    def _load_item(self) -> None:
        path = self.dir / "item_it.tsv"
        if not path.exists():
            return
        count = 0
        with path.open(encoding="utf-8") as fh:
            header = fh.readline()
            if not header:
                return
            for line in fh:
                parts = line.rstrip("\n").split("\t")
                if len(parts) < 2:
                    continue
                lemma, pos = parts[0], parts[1]
                scores: dict[str, float] = {}
                for name, raw in zip(EMOTIONS, parts[2:], strict=False):
                    value = _num(raw)
                    if value is not None:
                        scores[name] = value
                if scores:
                    self._slot(lemma, pos).emotions = scores
                    count += 1
        self.stats["item"] = count

    def _load_anew(self) -> None:
        path = self.dir / "anew_it.tsv"
        if not path.exists():
            return
        count = 0
        with path.open(encoding="utf-8") as fh:
            fh.readline()
            for line in fh:
                parts = line.rstrip("\n").split("\t")
                if len(parts) < 9:
                    continue
                lemma, pos = parts[0], parts[1]
                entry = self._slot(lemma, pos)
                entry.valence = _num(parts[2])
                entry.arousal = _num(parts[3])
                entry.dominance = _num(parts[4])
                entry.concreteness = _num(parts[5])
                entry.imageability = _num(parts[6])
                entry.familiarity = _num(parts[7])
                entry.colfis = _num(parts[8])
                count += 1
        self.stats["anew"] = count

    def _load_subtlex(self) -> None:
        path = self.dir / "subtlex_it.tsv.gz"
        if not path.exists():
            return
        forms = lemmas = 0
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            for line in fh:
                parts = line.rstrip("\n").split("\t")
                if len(parts) != 3:
                    continue
                kind, key, raw = parts
                value = _num(raw)
                if value is None:
                    continue
                if kind == "F":
                    self.form_zipf[key] = value
                    forms += 1
                else:
                    self.lemma_zipf[key] = value
                    lemmas += 1
        self.stats["subtlex_forms"] = forms
        self.stats["subtlex_lemmas"] = lemmas

    # -------------------------------------------------------------- lookup
    def get(self, word: str, lemma: str | None = None, pos: str | None = None) -> Entry | None:
        """Cerca la voce migliore per un token gia' lemmatizzato.

        Prova prima lemma+POS, poi il lemma su ogni parte del discorso, poi la
        forma superficiale (utile quando lo spaCy non ha il modello o sbaglia).
        """
        if not self.loaded:
            self.load()
        word = (word or "").lower()
        lemma = (lemma or word).lower()
        letter = POS_TO_LETTER.get((pos or "").upper(), "")

        candidates: list[tuple[str, str]] = []
        if letter:
            candidates.append((lemma, letter))
        candidates += [(lemma, p) for p in ("s", "a", "v") if p != letter]
        if word and word != lemma:
            if letter:
                candidates.append((word, letter))
            candidates += [(word, p) for p in ("s", "a", "v") if p != letter]
        # lemmi ricostruiti: prima i verbi, poi i plurali
        for base in (word, lemma):
            for cand in _morph_candidates(base):
                order = ("v", "a", "s") if cand.endswith(("are", "ere", "ire")) else ("s", "a")
                candidates += [(cand, p) for p in order]

        for cand_lemma, cand_pos in candidates:
            entry = self.entries.get(self._key(cand_lemma, cand_pos))
            if entry is not None:
                return entry
        return None

    def zipf(self, word: str, lemma: str | None = None) -> float | None:
        if not self.loaded:
            self.load()
        value = self.form_zipf.get((word or "").lower())
        if value is not None:
            return value
        if lemma:
            return self.lemma_zipf.get(lemma.lower())
        return None


class Analyzer:
    """Tokenizzazione + lemma/POS (spaCy) + profilo lessicale (Lexicon).

    Se il modello spaCy italiano non e' installato si degrada a un tokenizzatore
    banale: il profilo lessicale funziona lo stesso, senza lemmi e POS.
    """

    def __init__(self, lexicon: Lexicon, spacy_model: str = "it_core_news_sm") -> None:
        self.lexicon = lexicon.load()
        self._lock = threading.Lock()
        self._cache: dict[tuple[str, str | None], Entry | None] = {}
        self.nlp = self._load_nlp(spacy_model)
        self.model_name = "spacy:" + self.nlp.meta.get("name", "blank") if self.nlp else "tokenizer"

    @staticmethod
    def _load_nlp(model: str):
        try:
            import spacy

            return spacy.load(model, exclude=["ner", "parser", "attribute_ruler", "textcat"])
        except Exception:  # pragma: no cover - dipende dall'ambiente
            try:
                import spacy

                return spacy.blank("it")
            except Exception:
                return None

    def _profile(self, word: str, lemma: str | None, pos: str | None) -> Entry | None:
        # la forma superficiale conta: il lessico la usa come ripiego quando il
        # lemma non c'e', quindi non basta (lemma, pos) come chiave
        key = (word, lemma or word, pos or "")
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        entry = self.lexicon.get(word, lemma, pos)
        with self._lock:
            if len(self._cache) < 20000:
                self._cache[key] = entry
        return entry

    def quick(self, text: str, max_words: int = 60, timings: list[dict] | None = None) -> dict:
        """Solo il testo, senza spaCy e senza profilo lessicale (reattivo).

        In modalità reattivo le parole servono alla GUI per *mostrare* la frase,
        non per misurare niente: quindi si tokenizza con lo split e si evita
        l'analisi per ogni parziale, che è la voce di costo vera (~30-60 ms per
        parziale con spaCy). Nessun valore emotivo inventato: `known` è False.
        """
        from .text import phonology

        words: list[dict] = []
        for raw in (text or "").split():
            if not any(ch.isalnum() for ch in raw):
                continue
            token = raw.strip(".,;:!?«»\"'()[]")
            if not token:
                continue
            lemma_lower = token.lower()
            payload = {
                "text": token,
                "lemma": lemma_lower,
                "pos": "",
                "function": lemma_lower in LIGHT_LEMMAS or lemma_lower in GRAMMAR_LEMMAS,
                "known": False,
                "zipf": None,
                "emotions": None,
                "emotion": None,
                "valence": None,
                "arousal": None,
                "dominance": None,
                "concreteness": None,
                "imageability": None,
                "familiarity": None,
                **phonology(token),
            }
            words.append(payload)
            if len(words) >= max_words:
                break
        if timings:
            _attach_timings(words, timings)
        return {"words": words, "aggregate": {}}

    def analyze(self, text: str, max_words: int = 60, timings: list[dict] | None = None) -> dict:
        """Restituisce parole arricchite + aggregati di frase.

        `timings` sono i timestamp a livello di parola prodotti dall'ASR: vengono
        agganciati alle parole per ordine, tollerando punteggiatura e clitici.
        """
        text = (text or "").strip()
        if not text:
            return {"words": [], "aggregate": _aggregate([])}

        with self._lock:
            if self.nlp is not None:
                doc = self.nlp(text)
                tokens = [(t.text, t.lemma_, t.pos_, t.is_space, t.is_punct) for t in doc]
            else:
                tokens = [
                    (w, w.lower(), "", False, not any(c.isalnum() for c in w))
                    for w in text.split()
                ]

        words: list[dict] = []
        for raw, lemma, pos, is_space, is_punct in tokens:
            if is_space or is_punct or not raw.strip():
                continue
            entry = self._profile(raw.lower(), lemma, pos)
            words.append(_word_payload(raw, lemma, pos, entry, self.lexicon.zipf(raw, lemma)))
            if len(words) >= max_words:
                break
        if timings:
            _attach_timings(words, timings)
        return {"words": words, "aggregate": _aggregate(words)}


def _norm_token(value: str) -> str:
    return "".join(ch for ch in (value or "").lower() if ch.isalnum())


def _attach_timings(words: list[dict], timings: list[dict]) -> None:
    """Aggancia i timing ASR alle parole di spaCy, in ordine.

    Le due tokenizzazioni non coincidono: Whisper attacca la punteggiatura e
    tiene insieme i clitici ("dell'acqua"), spaCy li separa. Si accetta un
    match esatto, poi un match per prefisso, su una finestra di tre timing.
    """
    i = 0
    for word in words:
        key = _norm_token(word.get("text", ""))
        if not key:
            continue
        for j in range(i, min(i + 3, len(timings))):
            candidate = _norm_token(timings[j].get("w", ""))
            exact = candidate == key
            partial = (
                len(key) >= 3
                and len(candidate) >= 3
                and (candidate.startswith(key) or key.startswith(candidate))
            )
            if exact or partial:
                word["t"] = timings[j]
                i = j + 1
                break


# --------------------------------------------------------------- payload
def _word_payload(
    text: str,
    lemma: str | None,
    pos: str | None,
    entry: Entry | None,
    zipf: float | None,
) -> dict:
    from .text import phonology

    pos = (pos or "").upper()
    lemma_lower = (lemma or text).lower()
    is_function = pos in FUNCTION_POS or lemma_lower in LIGHT_LEMMAS or lemma_lower in GRAMMAR_LEMMAS
    payload = {
        "text": text,
        "lemma": lemma_lower,
        "pos": pos,
        "function": is_function,
        "known": entry is not None and not is_function,
        "zipf": round(zipf, 3) if zipf is not None else None,
        "emotions": None,
        "emotion": None,
        "valence": None,
        "arousal": None,
        "dominance": None,
        "concreteness": None,
        "imageability": None,
        "familiarity": None,
        **phonology(text),
    }
    if entry is None or is_function:
        return payload
    payload.update(
        {
            "emotions": {k: round(v, 4) for k, v in entry.emotions.items()},
            "emotion": _dominant(entry.emotions),
            "valence": entry.valence,
            "arousal": entry.arousal,
            "dominance": entry.dominance,
            "concreteness": entry.concreteness,
            "imageability": entry.imageability,
            "familiarity": entry.familiarity,
        }
    )
    return payload


def _dominant(emotions: dict[str, float]) -> dict | None:
    if not emotions:
        return None
    ranked = sorted(emotions.items(), key=lambda kv: kv[1], reverse=True)
    name, score = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0.0
    return {"name": name, "score": round(score, 4), "gap": round(score - second, 4)}


def _aggregate(words: list[dict]) -> dict:
    """Sintesi della frase: emozione dominante, valenza/arousal medi, concretezza."""
    totals = dict.fromkeys(EMOTIONS, 0.0)
    emotion_hits = 0
    sums = dict.fromkeys(("valence", "arousal", "dominance", "concreteness",
                          "imageability", "familiarity"), 0.0)
    counts = dict.fromkeys(sums, 0)
    for w in words:
        emotions = w.get("emotions")
        if emotions:
            emotion_hits += 1
            for name in EMOTIONS:
                totals[name] += emotions.get(name, 0.0)
        for key in sums:
            value = w.get(key)
            if value is not None:
                sums[key] += value
                counts[key] += 1

    known = sum(1 for w in words if w.get("known"))

    dominant = None
    if emotion_hits:
        name, score = max(totals.items(), key=lambda kv: kv[1])
        dominant = {"name": name, "score": round(score / emotion_hits, 4)}

    # Le parole funzionali (articoli, preposizioni) non sono nel lessico e non
    # devono abbassare la copertura: il rapporto e' sui contenuti.
    content = sum(1 for w in words if not w.get("function"))

    return {
        "words": len(words),
        "content": content,
        "known": known,
        "known_ratio": round(known / content, 4) if content else None,
        "emotion": dominant,
        "emotions": {k: round(v / emotion_hits, 4) for k, v in totals.items()} if emotion_hits else {},
        **{key: (round(sums[key] / counts[key], 3) if counts[key] else None) for key in sums},
    }
