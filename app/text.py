"""Fonologia approssimata di una parola italiana: sillabe e tessitura consonantica.

Sono feature calcolabili a costo zero (nessun modello, nessun download) e
servono alla GUI per decidere "quanto dura / quanto e' morbida" una parola:
una frase di plosive produce una texture dura, una di liquide una morbida.
"""

from __future__ import annotations

import re

VOWELS = set("aeiouàèéìòóù")
PLOSIVES = set("ptkqbdg")
AFFRICATES = set("cz")
FRICATIVES = set("fsvh")
SONORANTS = set("lmnr")

# Dittonghi/trittonghi frequenti: contano come un solo nucleo sillabico.
DIPHTHONGS = {
    "ai", "au", "ei", "eu", "ie", "io", "iu", "oi", "ou", "ua", "ue", "ui", "uo",
    "iai", "iei", "uoi", "iuo", "aiu",
}

_WORD_RE = re.compile(r"[a-zàèéìòóù]+", re.IGNORECASE)


def _nuclei(cluster: str) -> int:
    """Numero di nuclei vocalici in un gruppo di vocali contigue."""
    if len(cluster) <= 1:
        return 1
    if cluster in DIPHTHONGS:
        return 1
    # Iato: vocali adiacenti che non formano dittongo (es. "a-e" in "paese")
    return 1 + sum(1 for i in range(len(cluster) - 1) if cluster[i : i + 2] not in DIPHTHONGS)


def syllables(word: str) -> int:
    word = (word or "").lower()
    clusters = re.findall(r"[aeiouàèéìòóù]+", word)
    if not clusters:
        return 0
    return sum(_nuclei(c) for c in clusters)


def phonology(word: str) -> dict:
    """Ritorna sillabe stimate e proporzioni consonantiche (0..1)."""
    letters = [c for c in (word or "").lower() if c.isalpha()]
    if not letters:
        return {"syllables": 0, "hardness": 0.0, "sonority": 0.0}

    plosive = affricate = fricative = sonorant = 0
    for i, char in enumerate(letters):
        nxt = letters[i + 1] if i + 1 < len(letters) else ""
        if char in VOWELS:
            continue
        if char in ("c", "g") and nxt in ("e", "i"):
            affricate += 1
        elif char in PLOSIVES:
            plosive += 1
        elif char in AFFRICATES:
            affricate += 1
        elif char in FRICATIVES:
            fricative += 1
        elif char in SONORANTS:
            sonorant += 1
        else:
            fricative += 1

    consonants = max(1, plosive + affricate + fricative + sonorant)
    return {
        "syllables": syllables(word),
        # "durezza": plosive+affricate sul totale delle consonanti
        "hardness": round((plosive + affricate) / consonants, 3),
        # "morbidezza": liquide/nasali sul totale
        "sonority": round(sonorant / consonants, 3),
    }
