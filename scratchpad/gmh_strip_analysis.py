# -*- coding: utf-8 -*-
"""Read-only analysis: what would adding gmh to diacritic stripping do?

Measures, for lang gmh (Middle High German):
  - conflate pairs: distinct entry words W1 != W2 with strip(W1) == strip(W2)
    (full strip, and per targeted codepoint sets)
  - dangling refs: edge parent_words with no exact entry match; how many a
    given strip set would fix, and how many of those are ambiguous
    (stripped form matches >1 distinct entry word)
  - which combining marks the dangling refs and conflate pairs actually carry

Read-only; logs to logs/etylearn.log per project convention.
"""
import io
import sqlite3
import sys
import unicodedata
from collections import Counter, defaultdict

sys.path.insert(0, __file__.rsplit('\\', 2)[0] if '\\' in __file__ else '.')
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import etylearn

DB = 'input/etym.db'
LOG = 'logs/etylearn.log'
LANG = 'gmh'
MACRON = 0x0304
CIRCUMFLEX = 0x0302
BREVE = 0x0306
ACUTE = 0x0301
GRAVE = 0x0300


def log(msg):
    print(msg, flush=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write('[gmh_analysis] ' + msg + '\n')


def marks_of(s):
    """Counter of combining-mark codepoints in s (NFD)."""
    return Counter(ord(c) for c in unicodedata.normalize('NFD', s)
                   if unicodedata.category(c) == 'Mn')


def main():
    conn = sqlite3.connect(f'file:{DB}?mode=ro', uri=True)
    words = {r[0] for r in conn.execute(
        'SELECT DISTINCT word FROM entries WHERE lang = ?', (LANG,))}
    log(f'{LANG}: {len(words)} distinct entry words')

    # --- conflate pairs under different strip sets -------------------------
    strip_sets = {
        'FULL (all Mn)': None,
        'macron only': {MACRON},
        'circumflex only': {CIRCUMFLEX},
        'macron+circumflex': {MACRON, CIRCUMFLEX},
        'macron+circumflex+breve': {MACRON, CIRCUMFLEX, BREVE},
    }
    for name, cps in strip_sets.items():
        groups = defaultdict(set)
        for w in words:
            groups[etylearn._drop_marks(w, cps)].add(w)
        pairs = [sorted(g) for g in groups.values() if len(g) > 1]
        log(f'conflate pairs under {name}: {len(pairs)}')
        if name == 'FULL (all Mn)':
            mark_counter = Counter()
            for g in pairs:
                for w in g:
                    mark_counter.update(marks_of(w))
            log('  marks carried by conflated words: '
                + ', '.join(f'U+{cp:04X} x{n}' for cp, n in mark_counter.most_common()))
            for g in pairs[:12]:
                log('  pair: ' + ' | '.join(g))

    # --- dangling refs ------------------------------------------------------
    refs = list(conn.execute(
        'SELECT DISTINCT parent_word, parent_id FROM edges WHERE parent_lang = ?',
        (LANG,)))
    dangling = [(w, pid) for w, pid in refs if w not in words]
    log(f'{LANG}: {len(refs)} distinct ref words, {len(dangling)} dangling '
        f'(no exact entry); of dangling, parent_id set: '
        f'{sum(1 for _, p in dangling if p)}, empty: '
        f'{sum(1 for _, p in dangling if not p)}')
    ref_marks = Counter()
    for w, _ in dangling:
        ref_marks.update(marks_of(w))
    log('  marks carried by dangling refs: '
        + ', '.join(f'U+{cp:04X} x{n}' for cp, n in ref_marks.most_common()))

    for name, cps in strip_sets.items():
        fixed = ambiguous = 0
        amb_examples = []
        for w, pid in dangling:
            stripped = etylearn._drop_marks(w, cps)
            if stripped == w:
                continue
            matches = {ew for ew in words
                       if etylearn._drop_marks(ew, cps) == stripped}
            # exact-entry match on the stripped form itself also counts
            if stripped in words:
                matches.add(stripped)
            if not matches:
                continue
            fixed += 1
            if len(matches) > 1:
                ambiguous += 1
                if len(amb_examples) < 8:
                    amb_examples.append((w, pid, sorted(matches)))
        log(f'dangling refs fixed under {name}: {fixed} '
            f'(ambiguous stripped form: {ambiguous})')
        for w, pid, m in amb_examples:
            log(f'  AMBIG ref {w!r} parent_id={pid!r} -> {m}')

    # --- the Zeit case specifically -----------------------------------------
    z = etylearn._drop_marks('zīt', None)
    rows = list(conn.execute(
        "SELECT pos, etym_id FROM entries WHERE lang='gmh' AND word=?", (z,)))
    log(f"Zeit check: strip('zīt') = {z!r}; entry exists: {z in words}; "
        f"etym rows: {rows}")
    conn.close()


if __name__ == '__main__':
    main()
