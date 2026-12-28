#!/usr/bin/env python3
"""make_lite.py - build a reduced, committable dump: input/data.lite.jsonl.

The full kaikki.org dump (input/data.jsonl, ~26 GB) and the SQLite index
built from it (input/etym.db) are too big to commit, so they cannot be
recreated in a fresh checkout (e.g. a Vibe cloud session).  This script
produces a small subset dump that CAN be committed:

  1. For every trigger word in TRIGGERS, compute its ascendant closure of
     valid entries (all ancestors with entries rows, recursively) from the
     SQLite index - the same BFS that `etylearn.py ancestry` uses.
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

Examples: after a successful full scan, one Markdown ancestry file per
trigger is written to --examples-dir (default: examples/), generated from
the source DB with the same query defaults as `etylearn.py ancestry`.
Each .md file contains basic summary text and a fenced `mermaid` code block,
so GitHub can render the diagram directly.  Stale .md and legacy .mmd files
in that folder are removed, so it only ever contains examples for the words
that make up the lite dump.  The lite DB built from the resulting dump
reproduces these examples byte-identically.

NOTE: --db must be an index built from the same dump passed via --dump
(the default input/etym.db is). Every closure node is a valid entries row;
the script cross-checks that every one is found while scanning the dump and
reports any miss as an error.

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
    ('father', 'en'),
    ('brother', 'en'),
    ('sister', 'en'),
    # EN: elements, family, sky (added 2026-12-28)
    ('water', 'en'),
    ('fire', 'en'),
    ('earth', 'en'),
    ('air', 'en'),
    ('daughter', 'en'),
    ('son', 'en'),
    ('sun', 'en'),
    ('moon', 'en'),
    ('sky', 'en'),
    # DE: family, elements, sky (added 2026-12-28)
    ('Mutter', 'de'),
    ('Vater', 'de'),
    ('Bruder', 'de'),
    ('Schwester', 'de'),
    ('Wasser', 'de'),
    ('Feuer', 'de'),
    ('Erde', 'de'),
    ('Luft', 'de'),
    ('Sonne', 'de'),
    ('Mond', 'de'),
    ('Himmel', 'de'),
    # RO: family, elements, sky (added 2026-12-28)
    ('mamă', 'ro'),
    ('tată', 'ro'),
    ('frate', 'ro'),
    ('soră', 'ro'),
    ('apă', 'ro'),
    ('foc', 'ro'),
    ('pământ', 'ro'),
    ('aer', 'ro'),
    ('soare', 'ro'),
    ('lună', 'ro'),
    ('cer', 'ro'),
]

# Fields kept in the lite dump; everything else is stripped.  These are
# exactly the fields `etylearn.py build` consumes:
#   word, lang, lang_code, pos  -> langs / entries tables
#   etymology_templates         -> edges table
KEEP_FIELDS = ('word', 'lang', 'lang_code', 'pos', 'etymology_templates')

DEFAULT_DUMP = os.path.join('input', 'data.jsonl')
DEFAULT_DB = os.path.join('input', 'etym.db')
DEFAULT_OUT = os.path.join('input', 'data.lite.jsonl')
DEFAULT_EXAMPLES_DIR = 'examples'


def compute_closure(conn, triggers, max_depth, max_nodes, log):
    """Union valid entry nodes from all trigger ascendant closures."""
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
        nodes.update(order)
    return nodes


def scan_dump(dump_path, out_path, nodes, limit, log):
    """Stream the dump, write stripped lines of closure nodes to out_path.

    Returns (lines_scanned, lines_kept, nodes_seen).
    """
    closure_words = {(lang, word) for lang, word, _etym_id in nodes}
    closure_langs = sorted({lang for lang, _word in closure_words})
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
            if (lc, cw) not in closure_words:
                continue
            strip = {k: obj[k] for k in KEEP_FIELDS if k in obj}
            fout.write(json.dumps(strip, ensure_ascii=False) + '\n')
            entry_ids, extracted = etylearn.extract_entry(obj)
            for etym_id in etylearn.entry_storage_ids(entry_ids, extracted):
                seen.add((lc, cw, etym_id))
            n_kept += 1
    return n_lines, n_kept, seen


# --- examples -----------------------------------------------------------------

# Same query defaults as `etylearn.py ancestry` (depth 40, max-nodes 400,
# transitive reduction on, no relation exclusions).
EXAMPLE_DEPTH = 40
EXAMPLE_MAX_NODES = 400


def sanitize_filename(s):
    """Make a trigger word safe for use in a file name."""
    return re.sub(r'[\\/:*?"<>|\s]+', '_', s).strip('._') or '_'


def write_examples(conn, triggers, out_dir, log):
    """Write one Markdown/Mermaid ancestry example per trigger into out_dir.

    Uses the same query path and defaults as `etylearn.py ancestry`, against
    the given (source) DB connection; the lite DB built from the resulting
    dump reproduces these byte-identically.  Each Markdown file contains a
    short summary and one fenced `mermaid` block for GitHub to render.
    Stale .md files and all legacy .mmd files in out_dir are removed, so the
    dedicated folder only contains examples for current lite-dump triggers.
    Returns the list of written file names.
    """
    langs = etylearn.load_langs(conn)
    os.makedirs(out_dir, exist_ok=True)
    expected = set()
    written = []
    for word, lang_arg in triggers:
        code = etylearn.resolve_lang(conn, langs, lang_arg)
        w, _ = etylearn.norm_node_word(etylearn.clean_term(word) or word.strip())
        fname = '%s_%s.md' % (sanitize_filename(word), code)
        expected.add(fname)
        path = os.path.join(out_dir, fname)
        entry_word = etylearn.resolve_entry_word(conn, code, w)
        if entry_word is None:
            log.warning('example %r (%s): not in entries table; skipped',
                        word, code)
            if os.path.exists(path):
                os.remove(path)
            continue
        order, edges = etylearn.bfs_ancestry(conn, (code, entry_word),
                                             EXAMPLE_DEPTH, EXAMPLE_MAX_NODES)
        if edges:
            edges = etylearn.transitive_reduction(order, edges)
        mmd = etylearn.emit_mermaid((code, entry_word), order, edges, langs)
        markdown = (
            f'# Ancestry: {word} ({code})\n\n'
            f'Lite etymology ancestry example for `{word}` (`{code}`).\n\n'
            f'- Language: {langs.get(code) or code}\n'
            f'- Nodes: {len(order)}\n'
            f'- Edges: {len(edges)}\n'
            f'- Query: depth {EXAMPLE_DEPTH}, max nodes {EXAMPLE_MAX_NODES}, '
            'transitive reduction on\n\n'
            'Generated by `make_lite.py`. Open this file on GitHub to render '
            'the Mermaid diagram.\n\n'
            '```mermaid\n'
            f'{mmd}\n'
            '```\n'
        )
        with open(path, 'w', encoding='utf-8') as f:
            f.write(markdown)
        written.append(fname)
        log.info('example %s: %d nodes, %d edges', fname, len(order), len(edges))
    for fname in sorted(os.listdir(out_dir)):
        if ((fname.endswith('.md') and fname not in expected)
                or fname.endswith('.mmd')):
            os.remove(os.path.join(out_dir, fname))
            log.info('removed stale example %s', fname)
    return written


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
    ap.add_argument('--examples-dir', default=DEFAULT_EXAMPLES_DIR,
                    help='folder for per-trigger Markdown/Mermaid examples '
                         '(default: examples; pass "" to disable)')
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
    finally:
        conn.close()
    log.info('closure: %d valid entry nodes; langs: %s', len(nodes),
             sorted({lang for lang, _word, _etym_id in nodes}))

    n_lines, n_kept, seen = scan_dump(args.dump, args.out, nodes, args.limit, log)

    missing = nodes - seen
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
                 len(nodes))
    if args.examples_dir and not args.limit and not missing:
        conn2 = etylearn.open_db(args.db)
        try:
            written = write_examples(conn2, TRIGGERS, args.examples_dir, log)
        finally:
            conn2.close()
        print('examples: %d file(s) written to %s'
              % (len(written), args.examples_dir))
    log.info('done in %.1fs', dt)

    print(f'closure : {len(nodes)} valid entry nodes')
    print(f'scanned : {n_lines} lines in {dt:.1f}s')
    print(f'kept    : {n_kept} lines -> {args.out} ({size_kb:.1f} KB)')
    if missing and not args.limit:
        print(f'ERROR   : {len(missing)} expected nodes missing (see log)')
        sys.exit(1)
    print('next    : python etylearn.py build --dump %s --db input/etym.lite.db'
          % args.out)


if __name__ == '__main__':
    main()
