#!/usr/bin/env python3
"""Scarica i lessici italiani e li converte in TSV compatti dentro data/lexicons.

Fonti (tutte usate per ricerca/prototipazione, vedi README per le licenze):
  ItEM        Passaro & Lenci (2016)      github.com/Unipisa/ItEM
  ANEW-It     Montefinese et al. (2014)   osf.io/eu7a3
  SUBTLEX-IT  Gimenes & New (2015)        osf.io/zg7sc

Uso:
    python scripts/fetch_resources.py            # scarica e converte
    python scripts/fetch_resources.py --force    # riscarica tutto
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "lexicons"

SOURCES = {
    "item": "https://raw.githubusercontent.com/Unipisa/ItEM/master/pre-compiled-lexica/ItEM.FBNEWS15.cos",
    "anew": "https://osf.io/download/cdu3b/",  # 2014-Montefinese_Database.xlsx
    "subtlex": "https://osf.io/download/wtr39/",  # subtlex-it.csv
}

EMOTIONS = ("gioia", "tristezza", "rabbia", "paura", "fiducia", "disgusto", "sorpresa", "attese")
POS_SUFFIXES = {"s", "a", "v"}


def download(name: str, url: str, force: bool = False) -> Path:
    ext = {"item": ".cos", "anew": ".xlsx", "subtlex": ".csv"}[name]
    dest = RAW / f"{name}{ext}"
    if dest.exists() and not force and dest.stat().st_size > 1000:
        print(f"  = {dest.name} ({dest.stat().st_size / 1e6:.1f} MB, gia' presente)")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"  v {url}")
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=120) as resp, tmp.open("wb") as fh:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while chunk := resp.read(1 << 16):
            fh.write(chunk)
            done += len(chunk)
            if total:
                pct = done * 100 // total
                print(f"\r    {pct:3d}%  {done / 1e6:6.1f} MB", end="", flush=True)
    print()
    tmp.replace(dest)
    return dest


def _split_item_word(word: str) -> tuple[str, str]:
    word = word.strip().lower()
    if len(word) > 2 and word[-2] == "-" and word[-1] in POS_SUFFIXES:
        return word[:-2], word[-1]
    return word, "s"


def _fmt(row, idx: int) -> str:
    """Numero formattato, stringa vuota se mancante."""
    try:
        return f"{float(row[idx]):.4f}"
    except (TypeError, ValueError):
        return ""


def build_item(src: Path, dst: Path) -> int:
    table: dict[str, list[float]] = {}
    with src.open(encoding="utf-8") as fh:
        reader = csv.reader(fh, delimiter="\t")
        next(reader, None)
        for row in reader:
            if len(row) < 3:
                continue
            emotion, word, score = row[0].strip(), row[1].strip(), row[2]
            if emotion not in EMOTIONS:
                continue
            lemma, pos = _split_item_word(word)
            key = f"{lemma}:{pos}"
            scores = table.setdefault(key, [0.0] * len(EMOTIONS))
            try:
                scores[EMOTIONS.index(emotion)] = float(score)
            except ValueError:
                continue
    with dst.open("w", encoding="utf-8") as fh:
        fh.write("\t".join(("lemma", "pos", *EMOTIONS)) + "\n")
        for key, scores in table.items():
            lemma, pos = key.rsplit(":", 1)
            fh.write("\t".join((lemma, pos, *(f"{s:.4f}" for s in scores))) + "\n")
    return len(table)


def build_anew(src: Path, dst: Path) -> int:
    try:
        import openpyxl
    except ImportError:
        sys.exit("serve openpyxl:  uv pip install openpyxl  (oppure pip install -e '.[data]')")

    sheet = openpyxl.load_workbook(src, data_only=True, read_only=True)["Foglio1"]
    rows = sheet.iter_rows(min_row=3, values_only=True)
    # Colonne (0-based) del foglio ANEW-It:
    #   3 Ita_Word, 4 WordClass, 6 FreqColfis, 13 M_Fam, 15 M_Ima, 17 M_Con,
    #   34/36/38 M_Val/M_Aro/M_Dom del gruppo "tutti i partecipanti"
    #   (20/22/24 sono un blocco diverso: non usarli)
    cols = (34, 36, 38, 17, 15, 13, 6)
    count = 0
    with dst.open("w", encoding="utf-8") as fh:
        fh.write("lemma\tpos\tvalenza\tarousal\tdominanza\tconcretezza\timmaginabilita\tfamiliarita\tcolfis\n")
        for row in rows:
            if row is None or row[3] is None:
                continue
            lemma = str(row[3]).strip().lower()
            pos = str(row[4] or "s").strip().lower()[:1]
            if not lemma or not lemma[0].isalpha():
                continue

            fh.write("\t".join((lemma, pos, *(_fmt(row, i) for i in cols))) + "\n")
            count += 1
    return count


def _read_text(src: Path) -> str:
    """SUBTLEX-IT e' distribuito in latin-1: si prova utf-8 e si ripiega."""
    data = src.read_bytes()
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def build_subtlex(src: Path, dst: Path) -> int:
    forms: dict[str, float] = {}
    lemmas: dict[str, float] = {}
    with io.StringIO(_read_text(src), newline="") as fh:
        reader = csv.DictReader(fh, delimiter=";")
        for row in reader:
            try:
                zipf = float(row["zipf"].replace(",", "."))
            except (TypeError, ValueError):
                continue
            form = (row.get("wordform") or "").strip().lower()
            if form and any(c.isalpha() for c in form):
                prev = forms.get(form)
                if prev is None or zipf > prev:
                    forms[form] = zipf
            lemma = (row.get("dom_lemma") or "").strip().lower()
            if lemma and any(c.isalpha() for c in lemma):
                prev = lemmas.get(lemma)
                if prev is None or zipf > prev:
                    lemmas[lemma] = zipf

    with gzip.open(dst, "wt", encoding="utf-8") as fh:
        for form, zipf in forms.items():
            fh.write(f"F\t{form}\t{zipf:.3f}\n")
        for lemma, zipf in lemmas.items():
            fh.write(f"L\t{lemma}\t{zipf:.3f}\n")
    return len(forms) + len(lemmas)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="riscarica anche se presente")
    args = parser.parse_args()

    RAW.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)

    print("ItEM (emozioni di Plutchik)")
    item = download("item", SOURCES["item"], args.force)
    n = build_item(item, OUT / "item_it.tsv")
    print(f"  -> item_it.tsv: {n} lemmi")

    print("ANEW-It (valenza, arousal, concretezza, immaginabilita')")
    anew = download("anew", SOURCES["anew"], args.force)
    n = build_anew(anew, OUT / "anew_it.tsv")
    print(f"  -> anew_it.tsv: {n} parole")

    print("SUBTLEX-IT (frequenza d'uso, zipf)")
    subtlex = download("subtlex", SOURCES["subtlex"], args.force)
    n = build_subtlex(subtlex, OUT / "subtlex_it.tsv.gz")
    print(f"  -> subtlex_it.tsv.gz: {n} voci")

    print("\nfatto. Lessici in", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
