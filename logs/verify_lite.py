#!/usr/bin/env python3
"""Verify the regenerated lite dump/db against the full DB.

For every make_lite.TRIGGERS entry:
  1. Compute the ancestry Graphviz DOT from the FULL db (input/etym.db).
  2. Compute the same from the LITE db (input/etym.lite.db).
  3. Compare byte-identical.
  4. For render=true entries, compare both against the DOT fence in
     examples/<file>.md (render=false entries generate no example file).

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


def ancestry_dot(conn, langs, word, lang_arg):
    code = etylearn.resolve_lang(conn, langs, lang_arg)
    w, _ = etylearn.norm_node_word(etylearn.clean_term(word) or word.strip())
    entry = etylearn.resolve_entry_word(conn, code, w)
    if entry is None:
        return code, None, 0, 0
    # Match make_lite.compute_closure/write_examples: examples use only the
    # first root entry by line_no, not every entry sharing the root word.
    source_id = etylearn.find_first_entry_source_id(conn, code, entry)
    if source_id is None:
        return code, None, 0, 0
    order, edges = etylearn.bfs_ancestry(
        conn, source_id, make_lite.EXAMPLE_DEPTH, make_lite.EXAMPLE_MAX_NODES)
    if edges:
        edges = etylearn.transitive_reduction(order, edges)
    dot_source = etylearn.emit_dot(
        source_id, order, edges, langs, conn=conn)
    return code, dot_source, len(order), len(edges)


def example_dot(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            text = f.read()
    except OSError:
        return None
    match = re.search(
        r'^```dot[ \t]*\r?\n(.*?)^```[ \t]*\r?$', text,
        flags=re.DOTALL | re.IGNORECASE | re.MULTILINE)
    return match.group(1).rstrip('\n') if match else None


def main():
    failures = 0
    conn_full = etylearn.open_db(FULL_DB)
    conn_lite = etylearn.open_db(LITE_DB)
    try:
        langs_full = etylearn.load_langs(conn_full)
        langs_lite = etylearn.load_langs(conn_lite)
        for entry in make_lite.TRIGGERS:
            word, lang_arg = entry['word'], entry['lang']
            render = entry.get('render', True)
            code, dot_full, n_full, e_full = ancestry_dot(
                conn_full, langs_full, word, lang_arg)
            code2, dot_lite, n_lite, e_lite = ancestry_dot(
                conn_lite, langs_lite, word, lang_arg)
            stem = '%s_%s' % (make_lite.sanitize_filename(word), code)
            example = example_dot(os.path.join(EXAMPLES_DIR, stem + '.md'))
            ok = (dot_full is not None and dot_full == dot_lite
                  and (not render or dot_full == example))
            status = 'PASS' if ok else 'FAIL'
            if not ok:
                failures += 1
            if not render:
                file_status = 'skip(render=false)'
            else:
                file_status = ('match' if example == dot_full else
                               ('MISSING' if example is None else 'DIFF'))
            print('%s %-12s %-4s full=%d n/%d e lite=%d n/%d e file=%s'
                  % (status, word, code, n_full, e_full, n_lite, e_lite,
                     file_status))
            if dot_full is None:
                print('     full-db root not found')
            elif dot_lite is None:
                print('     lite-db root not found')
            elif dot_full != dot_lite:
                print('     full != lite')
            if example is not None and dot_full is not None and example != dot_full:
                print('     example file != full-db DOT')
    finally:
        conn_full.close()
        conn_lite.close()
    print('---')
    print('triggers: %d, failures: %d' % (len(make_lite.TRIGGERS), failures))
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
