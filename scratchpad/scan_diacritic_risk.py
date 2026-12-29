# -*- coding: utf-8 -*-
"""Risk metrics for adding langs to STRIP_DIACRITICS_LANGS.

For each candidate lang:
  A        = dangling refs fixed by ref-side stripping (current mechanism)
  A_ambig  = of those, refs whose stripped form is also the stripped form of
             a DIFFERENT existing entry word (resolution may pick wrong entry)
  conflate = entry-word pairs (W1 != W2, both exist) with strip(W1)==strip(W2)
             -> the core safety metric: stripping would conflate real entries
Read-only; logs to logs/etylearn.log, report to logs/diacritic_risk.txt.
"""
import datetime
import io
import sqlite3
import sys
import unicodedata
from collections import defaultdict

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
DB = "input/etym.db"
OUT = "logs/diacritic_risk.txt"
LOG = "logs/etylearn.log"

LANGS = ["ru", "uk", "be", "bg", "he", "arc", "aii", "syc", "ar", "ur", "fa",
         "goh", "odt", "osx", "dum", "gmh", "gml", "ofs", "enm", "non", "fro",
         "got", "nci", "ha", "aa", "guw", "sl", "sh", "lt", "ro", "yo", "sa",
         "sla-pro", "ine-pro", "gmw-pro", "gem-pro", "cu", "grc"]


def log(msg):
    line = (f"{datetime.datetime.now().isoformat(timespec='seconds')}"
            f" [diacritic_risk] {msg}")
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line, flush=True)


def strip_marks(s):
    if s.isascii():
        return s
    return "".join(c for c in unicodedata.normalize("NFD", s)
                   if unicodedata.category(c) != "Mn")


def main():
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    langs = {r["code"]: r["name"]
             for r in conn.execute("SELECT code, name FROM langs")}
    lines = []
    header = (f"{'lang':10s} {'name':28s} {'A':>7s} {'A_amb':>7s} "
              f"{'conflate':>9s}")
    lines.append(header)
    print(header)
    for lang in LANGS:
        words = {r[0] for r in conn.execute(
            "SELECT DISTINCT word FROM entries WHERE lang = ?", (lang,))}
        dangling = [r[0] for r in conn.execute("""
            SELECT DISTINCT e.parent_word FROM edges e
            WHERE e.parent_lang = ? AND NOT EXISTS (
                SELECT 1 FROM entries en WHERE en.lang = e.parent_lang
                AND en.word = e.parent_word)""", (lang,))]
        # strip-form -> entry words (all words, not only marked ones)
        strip_map = defaultdict(list)
        for w in words:
            strip_map[strip_marks(w)].append(w)
        conflate_pairs = [(v[0], v[1]) for v in strip_map.values()
                          if len(v) > 1]
        cat_a, a_ambig = [], 0
        for ref in dangling:
            s = strip_marks(ref)
            if s != ref and s in words:
                cat_a.append(ref)
                others = [w for w in strip_map[s] if w != s]
                if others:
                    a_ambig += 1
        name = langs.get(lang, "?")
        row = (f"{lang:10s} {name[:28]:28s} {len(cat_a):7d} "
               f"{a_ambig:7d} {len(conflate_pairs):9d}")
        lines.append(row)
        print(row, flush=True)
        for w1, w2 in conflate_pairs[:6]:
            lines.append(f"    conflate: {w1!r} <-> {w2!r}")
        lines.append("")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    log(f"report written to {OUT}")


if __name__ == "__main__":
    main()
