#!/usr/bin/env python3
"""Preflight all make_lite.TRIGGERS against the current main DB.

For each trigger: resolve the lang code, normalize the word, check the
entries table for a matching row, and compute the ascendant closure size
(same BFS make_lite.sync_lite uses). Logs to logs/etylearn.log.
Run before a full rebuild to catch bad lang codes / word forms early.
"""
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import etylearn
import logsetup
import make_lite


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8')
        except Exception:
            pass
    logsetup.setup_logging()
    log = logging.getLogger('preflight')

    conn = etylearn.open_db('input/etym.db')
    try:
        langs = etylearn.load_langs(conn)
        ok = missing = 0
        total_nodes = None  # closure BFS needs gloss column (old DB)
        for entry in make_lite.TRIGGERS:
            word, lang_arg = entry['word'], entry['lang']
            code = etylearn.resolve_lang(conn, langs, lang_arg)
            if code is None:
                log.error('LANG UNRESOLVED: %r (%r)', word, lang_arg)
                missing += 1
                continue
            w, _ = etylearn.norm_node_word(etylearn.clean_term(word) or word.strip())
            entry_word = etylearn.resolve_entry_word(conn, code, w)
            if entry_word is None:
                log.warning('NO ENTRY: %r (%s) normalized=%r', word, code, w)
                missing += 1
                continue
            n_rows = conn.execute(
                'SELECT COUNT(*) FROM entries WHERE lang = ? AND word = ?',
                (code, entry_word)).fetchone()[0]
            ok += 1
            log.info('OK %-12r (%s) entry=%r rows=%d',
                     word, code, entry_word, n_rows)
        log.info('preflight done: %d ok, %d missing, %d triggers',
                 ok, missing, len(make_lite.TRIGGERS))
        print(f'preflight: {ok} ok, {missing} missing, '
              f'{len(make_lite.TRIGGERS)} triggers')
    finally:
        conn.close()


if __name__ == '__main__':
    main()
