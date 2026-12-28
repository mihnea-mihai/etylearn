#!/usr/bin/env python3
"""Verify the regenerated lite dump/db against the full DB.

For every make_lite.TRIGGERS pair:
  1. compute the ancestry Mermaid from the FULL db (input/etym.db)
  2. compute the same from the LITE db (input/etym.lite.db)
  3. compare byte-identical
  4. compare both against the mermaid fence embedded in examples/<file>.md

Read-only. Exit 1 on any mismatch.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import etylearn
import make_lite

FULL_DB = os.path.join('input', 'etym.db')
LITE_DB = os.path.join('input', 'etym.lite.db')
EXAMPLES_DIR = 'examples'


def ancestry_mmd(conn, langs, word, lang_arg):
    code = etylearn.resolve_lang(conn, langs, lang_arg)
    w, _ = etylearn.norm_node_word(etylearn.clean_term(word) or word.strip())
    entry = etylearn.resolve_entry_word(conn, code, w)
    if entry is None:
        return code, None, 0, 0
    order, edges = etylearn.bfs_ancestry(
        conn, (code, entry), make_lite.EXAMPLE_DEPTH, make_lite.EXAMPLE_MAX_NODES)
    if edges:
        edges = etylearn.transitive_reduction(order, edges)
    mmd = etylearn.emit_mermaid((code, entry), order, edges, langs)
    return code, mmd, len(order), len(edges)


def example_fence(path):
    with open(path, 'r', encoding='utf-8') as f:
        text = f.read()
    m = re.search(r'```mermaid\n(.*?)\n```', text, re.S)
    return m.group(1) if m else None


def main():
    failures = 0
    conn_full = etylearn.open_db(FULL_DB)
    conn_lite = etylearn.open_db(LITE_DB)
    try:
        langs_full = etylearn.load_langs(conn_full)
        langs_lite = etylearn.load_langs(conn_lite)
        for word, lang_arg in make_lite.TRIGGERS:
            code, mmd_full, n_full, e_full = ancestry_mmd(
                conn_full, langs_full, word, lang_arg)
            code2, mmd_lite, n_lite, e_lite = ancestry_mmd(
                conn_lite, langs_lite, word, lang_arg)
            fname = '%s_%s.md' % (make_lite.sanitize_filename(word), code)
            fence = example_fence(os.path.join(EXAMPLES_DIR, fname))
            ok = (mmd_full is not None and mmd_full == mmd_lite
                  and mmd_full == fence)
            status = 'PASS' if ok else 'FAIL'
            if not ok:
                failures += 1
            print('%s %-12s %-4s full=%d n/%d e lite=%d n/%d e fence=%s'
                  % (status, word, code, n_full, e_full, n_lite, e_lite,
                     'match' if fence == mmd_full else
                     ('MISSING' if fence is None else 'DIFF')))
            if mmd_full is None:
                print('     full-db root not found')
            elif mmd_lite is None:
                print('     lite-db root not found')
            elif mmd_full != mmd_lite:
                print('     full != lite')
            if fence is not None and mmd_full is not None and fence != mmd_full:
                print('     example file != full-db mmd')
    finally:
        conn_full.close()
        conn_lite.close()
    print('---')
    print('triggers: %d, failures: %d' % (len(make_lite.TRIGGERS), failures))
    sys.exit(1 if failures else 0)


if __name__ == '__main__':
    main()
