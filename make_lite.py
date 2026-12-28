#!/usr/bin/env python3
"""make_lite.py - build a reduced, committable dump: input/data.lite.jsonl.

The full kaikki.org dump (input/data.jsonl, ~26 GB) and the SQLite index
built from it (input/etym.db) are too big to commit, so they cannot be
recreated in a fresh checkout (e.g. a Vibe cloud session).  This script
produces a small subset dump that CAN be committed:

  1. For every trigger word in TRIGGERS, compute its full ascendant closure
     (all ancestors, recursively) from the SQLite index - the same BFS that
     `etylearn.py ancestry` uses.
  2. Stream the original dump once; keep only the lines whose
     (lang_code, word) belongs to the closure (all POS sections of those
     words), and strip every field except KEEP_FIELDS.
  3. Write the result to input/data.lite.jsonl.

From the lite dump a small db can be built that reproduces the trigger
words' ancestry graphs exactly:

    python etylearn.py build --dump input/data.lite.jsonl --db input/etym.lite.db
    python etylearn.py ancestry mother --lang en --db input/etym.lite.db

To cover more words, add (word, lang) pairs to TRIGGERS below and re-run;
the lite dump then covers the union of all their ascendant closures.

NOTE: --db must be an index built from the same dump passed via --dump
(the default input/etym.db is).  The script cross-checks this: every
closure node that exists in the db's entries table must be found while
scanning the dump; any miss is reported as an error.

Logs to logs/etylearn.log per project convention.
"""
import argparse
import json
import logging
import os
import re
import sys
import time

import etylearn

# --- configuration -----------------------------------------------------------

# Trigger words: (word, lang).  lang may be a code or a name, resolved the
# same way as `etylearn.py ancestry --lang`.  Add more pairs here to widen
# the lite dump; it will cover the union of their ascendant closures.
TRIGGERS = [
    ('mother', 'en'),
]

# Fields kept in the lite dump; everything else is stripped.  These are
# exactly the fields `etylearn.py build` consumes:
#   word, lang, lang_code, pos  -> langs / entries tables
#   etymology_templates         -> edges table
KEEP_FIELDS = ('word', 'lang', 'lang_code', 'pos', 'etymology_templates')

DEFAULT_DUMP = os.path.join('input', 'data.jsonl')
DEFAULT_DB = os.path.join('input', 'etym.db')
DEFAULT_OUT = os.path.join('input', 'data.lite.jsonl')


def compute_closure(conn, triggers, max_depth, max_nodes, log):
    """Union of the ascendant closures of all triggers, as {(lang, word)}."""
    langs = etylearn.load_langs(conn)
    nodes = set()
    for word, lang_arg in triggers:
        code = etylearn.resolve_lang(conn, langs, lang_arg)
        w, _ = etylearn.norm_node_word(etylearn.clean_term(word) or word.strip())
        order, edges = etylearn.bfs_ancestry(conn, (code, w), max_depth, max_nodes)
        log.info('trigger %r (%s): %d nodes, %d raw edges',
                 word, code, len(order), len(edges))
        if len(order) >= max_nodes:
            log.warning('trigger %r reached max-nodes %d; closure may be truncated',
                        word, max_nodes)
        nodes.update((lang, etylearn.normalize_query_word(lang, node_word))
                     for lang, node_word in order)
    return nodes


def scan_dump(dump_path, out_path, nodes, limit, log):
    """Stream the dump, write stripped lines of closure nodes to out_path.

    Returns (lines_scanned, lines_kept, nodes_seen).
    """
    closure_langs = sorted({lang for lang, _ in nodes})
    # Boolean prefilter: a line can only belong to the closure if one of the
    # closure lang codes appears as a "lang_code" value in it.  Nested objects
    # (translations, derived, ...) may carry lang_code values too, which only
    # causes false positives (extra json.loads), never false negatives - the
    # top-level lang_code is always present in the line, and lang codes are
    # plain ASCII so they appear unescaped.  Covers both `": "` and `":"`.
    pre = re.compile(r'"lang_code": ?"(?:' + '|'.join(
        re.escape(c) for c in closure_langs) + r'")')

    seen = set()
    n_lines = n_kept = 0
    t0 = time.time()
    with open(dump_path, 'r', encoding='utf-8') as fin, \
            open(out_path, 'w', encoding='utf-8') as fout:
        for line in fin:
            n_lines += 1
            if limit and n_lines > limit:
                break
            if n_lines % 1000000 == 0:
                dt = time.time() - t0
                log.info('... %d lines, %d kept, %.1fs (%.0f lines/s)',
                         n_lines, n_kept, dt, n_lines / dt)
            if not pre.search(line):
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            lc = obj.get('lang_code')
            w = obj.get('word')
            if not lc or not w:
                continue
            # same normalization `etylearn.py build` applies to entries
            cw = etylearn.clean_term(w)
            if not cw:
                continue
            cw, _ = etylearn.norm_node_word(cw)
            if (lc, cw) not in nodes:
                continue
            strip = {k: obj[k] for k in KEEP_FIELDS if k in obj}
            fout.write(json.dumps(strip, ensure_ascii=False) + '\n')
            seen.add((lc, cw))
            n_kept += 1
    return n_lines, n_kept, seen


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dump', default=DEFAULT_DUMP)
    ap.add_argument('--db', default=DEFAULT_DB)
    ap.add_argument('--out', default=DEFAULT_OUT)
    ap.add_argument('--depth', type=int, default=100,
                    help='max BFS depth per trigger closure (default 100)')
    ap.add_argument('--max-nodes', type=int, default=100000,
                    help='max nodes per trigger closure (default 100000)')
    ap.add_argument('--limit', type=int, default=0,
                    help='stop after N dump lines (for testing)')
    args = ap.parse_args()

    for stream in (sys.stdout, sys.stderr):  # log lines may contain non-ASCII
        try:
            stream.reconfigure(encoding='utf-8')
        except Exception:
            pass
    etylearn.setup_logging()
    log = logging.getLogger('make_lite')
    t0 = time.time()

    conn = etylearn.open_db(args.db)
    try:
        nodes = compute_closure(conn, TRIGGERS, args.depth, args.max_nodes, log)
        # closure nodes that actually have entry lines in the dump
        expected = set()
        for node in nodes:
            if conn.execute('SELECT 1 FROM entries WHERE lang = ? AND word = ? '
                            'LIMIT 1', node).fetchone():
                expected.add(node)
    finally:
        conn.close()
    leaves = nodes - expected
    log.info('closure: %d nodes (%d with dump lines, %d leaf refs without); '
             'langs: %s', len(nodes), len(expected), len(leaves),
             sorted({lang for lang, _ in nodes}))

    n_lines, n_kept, seen = scan_dump(args.dump, args.out, nodes, args.limit, log)

    missing = expected - seen
    dt = time.time() - t0
    size_kb = os.path.getsize(args.out) / 1024 if os.path.exists(args.out) else 0
    log.info('scanned %d lines in %.1fs; kept %d lines -> %s (%.1f KB)',
             n_lines, dt, n_kept, args.out, size_kb)
    if missing:
        if args.limit:
            log.warning('limited scan: %d expected nodes not reached: %s',
                        len(missing), sorted(missing)[:20])
        else:
            log.error('MISSING %d closure nodes that exist in the db but were '
                      'not found in the dump: %s',
                      len(missing), sorted(missing)[:20])
            log.error('db and dump may be out of sync, or lines were dropped')
            sys.exit(1)
    else:
        log.info('coverage OK: all %d closure nodes with dump lines found',
                 len(expected))
    if leaves:
        log.info('%d closure nodes are leaf refs with no dump line (normal): %s',
                 len(leaves), sorted(leaves)[:20])
    log.info('done in %.1fs', dt)

    print(f'closure : {len(nodes)} nodes, {len(expected)} with dump lines, '
          f'{len(leaves)} leaf refs')
    print(f'scanned : {n_lines} lines in {dt:.1f}s')
    print(f'kept    : {n_kept} lines -> {args.out} ({size_kb:.1f} KB)')
    if missing and not args.limit:
        print(f'ERROR   : {len(missing)} expected nodes missing (see log)')
        sys.exit(1)
    print('next    : python etylearn.py build --dump %s --db input/etym.lite.db'
          % args.out)


if __name__ == '__main__':
    main()
