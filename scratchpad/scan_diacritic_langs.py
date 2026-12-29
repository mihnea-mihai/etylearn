# -*- coding: utf-8 -*-
"""Detect languages whose dangling parent refs would resolve if diacritics
were stripped (the la/ang pattern: ref carries macrons/accents, the entry
does not). Per language, classifies dangling refs into:
  A = strip(ref) is itself an entry word        -> fixed by STRIP_DIACRITICS_LANGS
  B = strip(ref) matches only a *stripped* entry word (the entry carries
      the marks, or carries different marks)     -> needs both-sides stripping
  C = no strip relation                          -> genuinely different/garbage
Also flags langs with zero entries (lang-code problem, not diacritics) and
counts strip-collisions among entry words (ambiguity risk indicator).
Read-only; writes logs/diacritic_langs.txt and logs to logs/etylearn.log.
"""
import datetime
import io
import sqlite3
import sys
import unicodedata
from collections import defaultdict

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
DB = "input/etym.db"
OUT = "logs/diacritic_langs.txt"
LOG = "logs/etylearn.log"
MIN_DANGLING = 10  # langs below this are skipped (not candidates)


def log(msg):
    line = (f"{datetime.datetime.now().isoformat(timespec='seconds')}"
            f" [diacritic_langs] {msg}")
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

    log("counting dangling refs per lang ...")
    counts = list(conn.execute("""
        SELECT e.parent_lang AS lang, COUNT(*) AS refs,
               SUM(CASE WHEN en.word IS NULL THEN 1 ELSE 0 END) AS dangling
        FROM (SELECT DISTINCT parent_lang, parent_word FROM edges) e
        LEFT JOIN entries en ON en.lang = e.parent_lang
                            AND en.word = e.parent_word
        GROUP BY e.parent_lang"""))
    candidates = [r for r in counts if r["dangling"] >= MIN_DANGLING]
    log(f"{len(counts)} langs with refs; {len(candidates)} with >= "
        f"{MIN_DANGLING} dangling refs")

    results = []
    for i, row in enumerate(candidates):
        lang = row["lang"]
        words = {r[0] for r in conn.execute(
            "SELECT DISTINCT word FROM entries WHERE lang = ?", (lang,))}
        dangling = [r[0] for r in conn.execute("""
            SELECT DISTINCT e.parent_word FROM edges e
            WHERE e.parent_lang = ? AND NOT EXISTS (
                SELECT 1 FROM entries en WHERE en.lang = e.parent_lang
                AND en.word = e.parent_word)""", (lang,))]
        if not words:
            results.append({"lang": lang, "refs": row["refs"],
                            "dangling": row["dangling"], "no_entries": True})
            continue
        # stripped forms of entry words that carry marks (for category B)
        stripped_map = defaultdict(list)
        for w in words:
            s = strip_marks(w)
            if s != w:
                stripped_map[s].append(w)
        collisions = sum(1 for v in stripped_map.values() if len(v) > 1)

        cat_a, cat_b, cat_c = [], [], []
        for ref in dangling:
            s = strip_marks(ref)
            if s != ref and s in words:
                cat_a.append((ref, s))
            elif s in stripped_map:
                cat_b.append((ref, stripped_map[s][0]))
            else:
                cat_c.append(ref)
        results.append({
            "lang": lang, "refs": row["refs"], "dangling": row["dangling"],
            "no_entries": False, "n_words": len(words),
            "a": cat_a, "b": cat_b, "c": len(cat_c),
            "collisions": collisions,
        })
        if (i + 1) % 25 == 0:
            log(f"processed {i + 1}/{len(candidates)} langs ...")

    # ---- report ----
    lines = []
    detailed = [r for r in results if not r.get("no_entries")]
    no_entries = [r for r in results if r.get("no_entries")]
    detailed.sort(key=lambda r: len(r["a"]), reverse=True)

    lines.append("== langs with ZERO entries (lang-code problem, not diacritics) ==")
    for r in sorted(no_entries, key=lambda r: -r["dangling"]):
        lines.append(f"{r['lang']:12s} {langs.get(r['lang'], '?')[:30]:32s}"
                     f" refs={r['refs']:7d} dangling={r['dangling']:7d} (all)")
    lines.append("")
    lines.append("== candidates: dangling refs fixable by stripping ==")
    lines.append(f"{'lang':12s} {'name':32s} {'refs':>7s} {'dang':>7s} "
                 f"{'A:strip-ref':>11s} {'B:both-sides':>12s} {'C:other':>8s} "
                 f"{'coll':>5s}")
    for r in detailed:
        lines.append(f"{r['lang']:12s} {langs.get(r['lang'], '?')[:30]:32s} "
                     f"{r['refs']:7d} {r['dangling']:7d} "
                     f"{len(r['a']):11d} {len(r['b']):12d} {r['c']:8d} "
                     f"{r['collisions']:5d}")
    lines.append("")
    lines.append("== examples per lang (A: ref -> entry; B: ref -> marked entry) ==")
    for r in detailed:
        if not r["a"] and not r["b"]:
            continue
        lines.append(f"--- {r['lang']} ({langs.get(r['lang'], '?')}) "
                     f"A={len(r['a'])} B={len(r['b'])} C={r['c']} "
                     f"collisions={r['collisions']}")
        for ref, s in r["a"][:4]:
            lines.append(f"    A {ref!r} -> {s!r}")
        for ref, w in r["b"][:4]:
            lines.append(f"    B {ref!r} -> {w!r}")

    text = "\n".join(lines)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    log(f"report written to {OUT}")
    # stdout: top 30 by category A
    print("\n".join(lines[:2 + len(no_entries) + 2 + 32]))
    tot_a = sum(len(r["a"]) for r in detailed)
    tot_b = sum(len(r["b"]) for r in detailed)
    log(f"totals: A={tot_a} B={tot_b} "
        f"C={sum(r['c'] for r in detailed)}")


if __name__ == "__main__":
    main()
