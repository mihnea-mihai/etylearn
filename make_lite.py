#!/usr/bin/env python3
"""make_lite.py - build a reduced, committable dump: input/data.lite.jsonl.

The pruned kaikki.org dump (input/data.pruned.jsonl, ~4 GiB) and the SQLite
index built from it (input/etym.db) are too big to commit, so they cannot be
recreated in a fresh checkout (e.g. a Vibe cloud session).  This script
produces a small subset dump that CAN be committed (pipeline: full
data.jsonl -> pruned data.pruned.jsonl -> lite data.lite.jsonl):

  1. For every trigger word in TRIGGERS, compute its ascendant closure of
     valid entries (all ancestors with entries rows, recursively) from the
     SQLite index - the same BFS that `etylearn.py ancestry` uses.
  2. Stream the PRUNED dump once; keep only the lines whose
     (lang_code, word) belongs to the closure (all POS sections of those
     words), copied byte-identically (pruned shape, no further field
     stripping - "trimmed" here means few entries kept).
  3. Write the result to input/data.lite.jsonl.

A successful full run also builds input/etym.lite.db and verifies that its
trigger graphs and generated examples are byte-identical to the main DB:

    python make_lite.py
    python etylearn.py ancestry mother --lang en --db input/etym.lite.db

The same sync runs automatically after a full `etylearn.py build` of
data.pruned.jsonl (unless --no-sync-lite is passed). Limited runs are
dry-runs and never publish partial artifacts.

To cover more words, add (word, lang) pairs to TRIGGERS below and re-run;
the lite dump then covers the union of all their ascendant closures.

Examples: during a successful full sync, one Markdown ancestry file per
trigger is generated independently from the main and lite DBs using the same
query defaults as `etylearn.py ancestry`. SVG renderings are written under
`data/`. The two sets must be byte-identical before anything is published to
--examples-dir (default: examples/). Each .md file contains an absolute
`raw.githubusercontent.com` image URL targeting `main`, a fenced `dot` block,
and a fenced `json` block with the root entries' pruned dump JSON (fetched on
demand from the source dump via the DB's stored line numbers + byte offsets).
Stale generated files, including legacy .mmd and .dot files, are removed only
during the verified publish step. Graphviz must be installed and its `dot`
executable must be on PATH.

NOTE: --db must be an index built from the same dump passed via --dump
(the default input/etym.db is). Every closure node is a valid entries row;
the script cross-checks that every one is found while scanning the dump and
reports any miss as an error. The source dump must be the PRUNED dump:
scanning the full data.jsonl would embed unpruned lines and break the
main/lite example byte-equality.

Logs to logs/etylearn.log per project convention.
"""
import argparse
import errno
import json
import logging
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
from types import SimpleNamespace
from urllib.parse import quote

import etylearn
import logsetup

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
    # Most-used content words (nouns/verbs/adjectives only, no function
    # words), 10 per language (added 2026-12-29, list confirmed by user).
    # EN: 5 nouns, 3 verbs, 2 adjectives
    ('time', 'en'),
    ('people', 'en'),
    ('year', 'en'),
    ('way', 'en'),
    ('day', 'en'),
    ('work', 'en'),
    ('make', 'en'),
    ('go', 'en'),
    ('good', 'en'),
    ('new', 'en'),
    # DE
    ('Zeit', 'de'),
    ('Jahr', 'de'),
    ('Mensch', 'de'),
    ('Tag', 'de'),
    ('Land', 'de'),
    ('machen', 'de'),
    ('gehen', 'de'),
    ('sehen', 'de'),
    ('gut', 'de'),
    ('groß', 'de'),
    # RO
    ('timp', 'ro'),
    ('an', 'ro'),
    ('om', 'ro'),
    ('zi', 'ro'),
    ('viață', 'ro'),
    ('face', 'ro'),
    ('merge', 'ro'),
    ('vedea', 'ro'),
    ('bun', 'ro'),
    ('mare', 'ro'),
    # IS
    ('ár', 'is'),
    ('tími', 'is'),
    ('maður', 'is'),
    ('dagur', 'is'),
    ('land', 'is'),
    ('gera', 'is'),
    ('fara', 'is'),
    ('sjá', 'is'),
    ('góður', 'is'),
    ('stór', 'is'),
    # FR
    ('temps', 'fr'),
    ('an', 'fr'),
    ('jour', 'fr'),
    ('homme', 'fr'),
    ('vie', 'fr'),
    ('faire', 'fr'),
    ('aller', 'fr'),
    ('voir', 'fr'),
    ('bon', 'fr'),
    ('grand', 'fr'),
    # ES
    ('tiempo', 'es'),
    ('año', 'es'),
    ('día', 'es'),
    ('hombre', 'es'),
    ('vida', 'es'),
    ('hacer', 'es'),
    ('ir', 'es'),
    ('ver', 'es'),
    ('bueno', 'es'),
    ('grande', 'es'),
    # --- webapp-queried (auto-appended below this line; do not edit) ---
    ('barn', 'is'),
    ('window', 'en'),
    ('vind', 'nn'),
    ('modren', 'enm'),
]

# The lite dump keeps the source (pruned) lines byte-identically; no field
# list is applied here anymore. etylearn.KEEP_FIELDS / etylearn.trim_entry
# remain available for deriving the optional trimmed view from a fetched
# line, but nothing in this script stores or writes that view.

DEFAULT_DUMP = os.path.join('input', 'data.pruned.jsonl')
DEFAULT_DB = os.path.join('input', 'etym.db')
DEFAULT_OUT = os.path.join('input', 'data.lite.jsonl')
DEFAULT_LITE_DB = os.path.join('input', 'etym.lite.db')
DEFAULT_EXAMPLES_DIR = 'examples'


def _resolve_trigger_lang(conn, langs, lang_arg, word, log):
    """Resolve a trigger's language code; warn and return None when unknown.

    Webapp-queried triggers can name languages absent from the DB being
    synced (e.g. test fixture DBs built from the lite dump); skip those
    triggers instead of crashing the whole sync — symmetric with the
    existing unknown-word skip (user spec 2026-12-30: adding a trigger
    must never break the sync or the tests).
    """
    try:
        return etylearn.resolve_lang(conn, langs, lang_arg)
    except SystemExit:
        log.warning('trigger %r (%s): language not in this DB; skipped',
                    word, lang_arg)
        return None


def compute_closure(conn, triggers, max_depth, max_nodes, log, graphs=None):
    """Union valid entry nodes, optionally retaining each trigger's raw graph.

    Returns a set of (lang, word) pairs (the closure words for scan_dump).
    When graphs is provided, stores {trigger: (order, edges)} where order
    is [source_id, ...] and edges is [(child_id, parent_id, rel), ...].
    Triggers whose language or word is not in the DB are skipped with a
    warning.
    """
    langs = etylearn.load_langs(conn)
    nodes = set()
    for word, lang_arg in triggers:
        code = _resolve_trigger_lang(conn, langs, lang_arg, word, log)
        if code is None:
            continue
        w, _ = etylearn.norm_node_word(etylearn.clean_term(word) or word.strip())
        entry_word = etylearn.resolve_entry_word(conn, code, w)
        if entry_word is None:
            log.warning('trigger %r (%s): not in entries table', word, code)
            continue
        source_ids = etylearn.find_entry_source_ids(conn, code, entry_word)
        if not source_ids:
            log.warning('trigger %r (%s): no source_ids found', word, code)
            continue
        order, edges = etylearn.bfs_ancestry(
            conn, source_ids, max_depth, max_nodes)
        if graphs is not None:
            graphs[(word, lang_arg)] = (order, edges)
        log.info('trigger %r (%s): %d nodes, %d raw edges',
                 word, code, len(order), len(edges))
        if len(order) >= max_nodes:
            log.warning('trigger %r reached max-nodes %d; closure may be truncated',
                        word, max_nodes)
        display = etylearn.get_entry_display(conn, order)
        for sid in order:
            info = display.get(sid)
            if info:
                nodes.add((info[0], info[1]))
    return nodes


def graph_to_display(conn, order, edges):
    """Convert source_id-based graph to display-based for main/lite comparison.

    Returns (display_order, display_edges) where nodes are identified by
    (lang, word, pos, etym_id) tuples — stable across main and lite DBs
    even though source_ids differ.
    """
    display = etylearn.get_entry_display(conn, order)
    display_order = []
    sid_to_display = {}
    for sid in order:
        info = display.get(sid)
        if info is None:
            continue
        key = (info[0], info[1], info[2], info[3])
        sid_to_display[sid] = key
        display_order.append(key)
    display_edges = []
    for u, v, rel in edges:
        if u in sid_to_display and v in sid_to_display:
            display_edges.append(
                (sid_to_display[u], sid_to_display[v], rel))
    return display_order, display_edges


def scan_dump(dump_path, out_path, nodes, limit, log):
    """Stream the pruned dump, copy closure lines byte-identically to out_path.

    nodes: set of (lang, word) pairs in the closure.
    Returns (lines_scanned, lines_kept, nodes_seen) where nodes_seen is the
    set of (lang, word) pairs actually found in the dump.
    Lines are copied raw (binary mode) so the lite dump lines stay
    byte-identical to the pruned source lines.
    """
    closure_words = set(nodes)
    closure_langs = sorted({lang for lang, _word in closure_words})
    pre = re.compile(r'"lang_code": ?"(?:' + '|'.join(
        re.escape(c) for c in closure_langs) + r'")')

    seen = set()
    n_lines = n_kept = 0
    t0 = time.time()
    with open(dump_path, 'rb') as fin, \
            open(out_path, 'wb') as fout:
        for raw in fin:
            n_lines += 1
            if limit and n_lines > limit:
                break
            if n_lines % 1000000 == 0:
                dt = time.time() - t0
                log.info('... %d lines, %d kept, %.1fs (%.0f lines/s)',
                         n_lines, n_kept, dt, n_lines / dt)
            if not pre.search(raw.decode('utf-8', errors='replace')):
                continue
            try:
                obj = json.loads(raw)
            except Exception:
                continue
            lc = obj.get('lang_code')
            w = obj.get('word')
            if not lc or not w:
                continue
            cw = etylearn.clean_term(w)
            if not cw:
                continue
            cw, _ = etylearn.norm_node_word(cw)
            if (lc, cw) not in closure_words:
                continue
            fout.write(raw)
            seen.add((lc, cw))
            n_kept += 1
    return n_lines, n_kept, seen


# --- examples -----------------------------------------------------------------

# Same query defaults as `etylearn.py ancestry` (depth 40, max-nodes 400,
# transitive reduction on, no relation exclusions).
EXAMPLE_DEPTH = 40
EXAMPLE_MAX_NODES = 400
EXAMPLE_SVG_BASE_URL = ('https://raw.githubusercontent.com/mihnea-mihai/'
                        'etylearn/main/examples/data/')


def sanitize_filename(s):
    """Make a trigger word safe for use in a file name."""
    return re.sub(r'[\\/:*?"<>|\s]+', '_', s).strip('._') or '_'


def root_entry_lines(conn, code, entry_word):
    """Fetched source dump lines of every entries row of the root word.

    Returns a list of parsed JSON objects ordered by source_id.
    Rows whose source line cannot be fetched (dump file missing/changed)
    are skipped.
    """
    rows = list(conn.execute(
        'SELECT source_id FROM entries WHERE lang = ? AND word = ? '
        'ORDER BY source_id', (code, entry_word)))
    objs = []
    for row in rows:
        fetched = etylearn.fetch_dump_line(conn, row[0])
        if 'error' in fetched:
            continue
        try:
            objs.append(json.loads(fetched['text']))
        except Exception:
            continue
    return objs


def root_json_section(objs):
    """Markdown section with the root entries' pruned dump JSON in one fence.

    A single root entry renders as a bare JSON object (mirroring what
    /ancestry shows for that word); several root entries render as an array.
    The prose names no dump file or line numbers: those legitimately differ
    between the main and lite DBs, and the sync requires the two generated
    example sets to be byte-identical.
    """
    if not objs:
        return ''
    if len(objs) == 1:
        payload, phrase = objs[0], 'root entry'
    else:
        payload, phrase = objs, f'{len(objs)} root entries'
    return (
        '\n## Root entry JSON\n\n'
        f'Pruned dump JSON of the {phrase} (fields per '
        'specs/dump-lite.schema.jsonc), fetched on demand from the source '
        'dump via the DB\'s stored line numbers + byte offsets - the same '
        'per-entry data the webapp\'s /ancestry page renders (which also '
        'shows the source line number).\n\n'
        '```json\n'
        + json.dumps(payload, ensure_ascii=False, indent=2)
        + '\n```\n'
    )


def write_examples(conn, triggers, out_dir, log):
    """Write Markdown ancestry examples and SVG files under data/.

    Uses the same query path and defaults as `etylearn.py ancestry`, against
    the given (source) DB connection; the lite DB built from the resulting
    dump reproduces these byte-identically. Each Markdown file links to its
    absolute main-branch SVG URL, contains a fenced Graphviz DOT block, and
    includes the root entries' pruned dump JSON when available. Stale generated
    files are removed so the folder only contains current lite-dump triggers.
    Triggers whose language or word is not in the DB are skipped with a
    warning. Returns the list of written Markdown file names.
    """
    langs = etylearn.load_langs(conn)
    os.makedirs(out_dir, exist_ok=True)
    data_dir = os.path.join(out_dir, 'data')
    expected = set()
    expected_svg = set()
    written = []
    for word, lang_arg in triggers:
        code = _resolve_trigger_lang(conn, langs, lang_arg, word, log)
        if code is None:
            continue
        w, _ = etylearn.norm_node_word(etylearn.clean_term(word) or word.strip())
        stem = '%s_%s' % (sanitize_filename(word), code)
        fname = stem + '.md'
        svg_fname = stem + '.svg'
        path = os.path.join(out_dir, fname)
        svg_path = os.path.join(data_dir, svg_fname)
        expected.add(fname)
        entry_word = etylearn.resolve_entry_word(conn, code, w)
        if entry_word is None:
            log.warning('example %r (%s): not in entries table; skipped',
                        word, code)
            if os.path.exists(path):
                os.remove(path)
            continue
        source_ids = etylearn.find_entry_source_ids(conn, code, entry_word)
        if not source_ids:
            log.warning('example %r (%s): no source_ids; skipped', word, code)
            if os.path.exists(path):
                os.remove(path)
            continue
        order, edges = etylearn.bfs_ancestry(
            conn, source_ids, EXAMPLE_DEPTH, EXAMPLE_MAX_NODES)
        if edges:
            edges = etylearn.transitive_reduction(order, edges)
        dot_source = etylearn.emit_dot(
            source_ids[0], order, edges, langs, conn=conn)
        svg_source = etylearn.render_dot_svg(dot_source)
        os.makedirs(data_dir, exist_ok=True)
        with open(svg_path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(svg_source)
        expected_svg.add(svg_fname)
        svg_url = EXAMPLE_SVG_BASE_URL + quote(svg_fname)
        markdown = (
            f'# Ancestry: {word} ({code})\n\n'
            f'Lite etymology ancestry example for `{word}` (`{code}`).\n\n'
            f'- Language: {langs.get(code) or code}\n'
            f'- Nodes: {len(order)}\n'
            f'- Edges: {len(edges)}\n'
            f'- Query: depth {EXAMPLE_DEPTH}, max nodes {EXAMPLE_MAX_NODES}, '
            'transitive reduction on\n\n'
            'Generated by `make_lite.py` with Graphviz.\n\n'
            f'![Ancestry graph]({svg_url})\n\n'
            '<details>\n'
            '<summary>Graphviz DOT source</summary>\n\n'
            '```dot\n'
            f'{dot_source}\n'
            '```\n\n'
            '</details>\n\n'
        )
        markdown += root_json_section(root_entry_lines(conn, code, entry_word))
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(markdown)
        written.append(fname)
        log.info('example %s: %d nodes, %d edges', fname, len(order), len(edges))
    for fname in sorted(os.listdir(out_dir)):
        if (fname not in expected
                and fname.endswith(('.md', '.mmd', '.dot', '.svg'))):
            os.remove(os.path.join(out_dir, fname))
            log.info('removed stale example %s', fname)
    if os.path.isdir(data_dir):
        for fname in sorted(os.listdir(data_dir)):
            if (fname not in expected_svg
                    and fname.endswith(('.md', '.mmd', '.dot', '.svg'))):
                os.remove(os.path.join(data_dir, fname))
                log.info('removed stale example data/%s', fname)
    return written


def _example_map(directory):
    """Return generated example relative names and bytes for comparisons."""
    result = {}
    for name in os.listdir(directory):
        if name.endswith('.md'):
            with open(os.path.join(directory, name), 'rb') as f:
                result[name] = f.read()
    data_dir = os.path.join(directory, 'data')
    if os.path.isdir(data_dir):
        for name in os.listdir(data_dir):
            if name.endswith('.svg'):
                with open(os.path.join(data_dir, name), 'rb') as f:
                    result['data/' + name] = f.read()
    return result


def _publish_file(source, target):
    """Publish one verified file, including across Windows drive boundaries."""
    target = os.path.abspath(target)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    try:
        os.replace(source, target)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        shutil.copy2(source, target)


def _publish_examples(source_dir, target_dir):
    """Replace generated examples and remove only stale generated suffixes."""
    os.makedirs(target_dir, exist_ok=True)
    names = {name for name in os.listdir(source_dir) if name.endswith('.md')}
    for name in sorted(names):
        _publish_file(os.path.join(source_dir, name),
                      os.path.join(target_dir, name))
    for name in os.listdir(target_dir):
        if (name not in names
                and name.endswith(('.md', '.mmd', '.dot', '.svg'))):
            os.remove(os.path.join(target_dir, name))
    source_data_dir = os.path.join(source_dir, 'data')
    target_data_dir = os.path.join(target_dir, 'data')
    data_names = set()
    if os.path.isdir(source_data_dir):
        os.makedirs(target_data_dir, exist_ok=True)
        data_names = {name for name in os.listdir(source_data_dir)
                      if name.endswith('.svg')}
        for name in sorted(data_names):
            _publish_file(os.path.join(source_data_dir, name),
                          os.path.join(target_data_dir, name))
    if os.path.isdir(target_data_dir):
        for name in os.listdir(target_data_dir):
            if (name not in data_names
                    and name.endswith(('.md', '.mmd', '.dot', '.svg'))):
                os.remove(os.path.join(target_data_dir, name))


def sync_lite(db_path, dump_path, out_path=DEFAULT_OUT,
              lite_db_path=DEFAULT_LITE_DB,
              examples_dir=DEFAULT_EXAMPLES_DIR, depth=100, max_nodes=100000,
              limit=0, publish=True, log=None):
    """Regenerate and verify the lite dump, lite DB, and examples from a main DB.

    The complete sync is built in a temporary directory. Coverage, full-depth
    main/lite ancestry graphs, and byte-identical examples are checked before
    any real artifact is replaced. Limited/dry-run scans never publish partial
    artifacts.
    """
    log = log or logging.getLogger('make_lite')
    t0 = time.time()
    db_path = os.path.abspath(db_path)
    dump_path = os.path.abspath(dump_path)
    out_path = os.path.abspath(out_path)
    lite_db_path = os.path.abspath(lite_db_path)
    examples_dir = os.path.abspath(examples_dir) if examples_dir else ''
    if out_path == dump_path:
        raise ValueError('lite output must not overwrite the source dump')
    if lite_db_path == db_path:
        raise ValueError('lite DB must not overwrite the main DB')
    if os.path.basename(dump_path).lower() == 'data.jsonl':
        raise ValueError(
            'lite sync must scan the PRUNED dump (input/data.pruned.jsonl); '
            'run make_pruned.py first - scanning the full data.jsonl would '
            'embed unpruned lines and break main/lite example equality')
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    stats = {'published': False, 'missing': 0, 'examples': 0}

    with tempfile.TemporaryDirectory(
            prefix='.lite-sync-', dir=os.path.dirname(out_path)) as temp_dir:
        temp_out = os.path.join(temp_dir, 'data.lite.jsonl')
        temp_db = os.path.join(temp_dir, 'etym.lite.db')
        main_examples_dir = os.path.join(temp_dir, 'examples-main')
        lite_examples_dir = os.path.join(temp_dir, 'examples-lite')
        main_graphs = {}

        conn = etylearn.open_db(db_path)
        try:
            nodes = compute_closure(
                conn, TRIGGERS, depth, max_nodes, log, graphs=main_graphs)
            if not nodes:
                raise RuntimeError('lite sync closure is empty; nothing to publish')
            truncated = [key for key, (order, _edges) in main_graphs.items()
                         if len(order) >= max_nodes]
            if truncated:
                raise RuntimeError(
                    'lite sync closure reached max-nodes for %r; nothing published'
                    % truncated)
            if examples_dir and publish and not limit:
                write_examples(conn, TRIGGERS, main_examples_dir, log)
            # Convert main graphs to display form for later comparison
            main_display_graphs = {
                key: graph_to_display(conn, order, edges)
                for key, (order, edges) in main_graphs.items()
            }
        finally:
            conn.close()
        log.info('lite sync closure: %d closure words', len(nodes))

        n_lines, n_kept, seen = scan_dump(
            dump_path, temp_out, nodes, limit, log)
        missing = nodes - seen
        stats.update(lines=n_lines, kept=n_kept, nodes=len(nodes),
                     missing=len(missing))
        if missing and not limit:
            raise RuntimeError(
                'lite sync coverage failed: %d main-DB closure words were not '
                'found in the source dump; existing artifacts were not replaced'
                % len(missing))
        if limit or not publish:
            log.info('limited/dry-run lite sync: no artifacts published')
            stats['elapsed'] = time.time() - t0
            return stats

        # Build the candidate lite DB with the post-build hook explicitly
        # disabled, preventing recursive main/lite synchronization.
        etylearn.cmd_build(SimpleNamespace(
            dump=temp_out, db=temp_db, limit=0, sync_lite=False))

        conn = etylearn.open_db(temp_db)
        try:
            lite_graphs = {}
            lite_nodes = compute_closure(
                conn, TRIGGERS, depth, max_nodes, log, graphs=lite_graphs)
            if lite_nodes != nodes:
                raise RuntimeError(
                    'main/lite closure mismatch: %d main words vs %d lite words; '
                    'existing artifacts were not replaced'
                    % (len(nodes), len(lite_nodes)))
            lite_display_graphs = {
                key: graph_to_display(conn, order, edges)
                for key, (order, edges) in lite_graphs.items()
            }
            different = [key for key in set(main_display_graphs) | set(lite_display_graphs)
                         if main_display_graphs.get(key) != lite_display_graphs.get(key)]
            if different:
                raise RuntimeError(
                    'main/lite ancestry mismatch at depth %d for %s; existing '
                    'artifacts were not replaced'
                    % (depth, ', '.join(repr(key) for key in sorted(different))))
            if examples_dir:
                write_examples(conn, TRIGGERS, lite_examples_dir, log)
        finally:
            conn.close()

        # cmd_build recorded the TEMP dump path in meta; repoint it at the
        # published lite dump path NOW, after the lite examples were
        # generated (they fetch source lines via meta, and out_path does not
        # exist until the publish step below). The published file is
        # byte-identical to temp_out, so the stored offsets stay valid.
        meta_conn = sqlite3.connect(temp_db)
        try:
            meta_conn.execute(
                'INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)',
                ('dump_path', out_path))
            meta_conn.execute(
                'INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)',
                ('dump_size', str(os.path.getsize(temp_out))))
            meta_conn.commit()
        finally:
            meta_conn.close()

        if examples_dir:
            main_examples = _example_map(main_examples_dir)
            lite_examples = _example_map(lite_examples_dir)
            if main_examples != lite_examples:
                names = sorted(set(main_examples) | set(lite_examples))
                different = [name for name in names
                             if main_examples.get(name) != lite_examples.get(name)]
                raise RuntimeError(
                    'main/lite example mismatch: %s; existing artifacts were '
                    'not replaced' % ', '.join(different))
            stats['examples'] = sum(
                name.endswith('.md') for name in lite_examples)

        # All checks have passed; only now replace the real artifacts.
        _publish_file(temp_out, out_path)
        _publish_file(temp_db, lite_db_path)
        if examples_dir:
            _publish_examples(lite_examples_dir, examples_dir)
        stats['published'] = True
        stats['out_path'] = out_path
        stats['lite_db_path'] = lite_db_path
        stats['examples_dir'] = examples_dir
        log.info('lite sync published: %s, %s, %s', out_path, lite_db_path,
                 examples_dir or '(examples disabled)')

    stats['elapsed'] = time.time() - t0
    return stats


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dump', default=DEFAULT_DUMP)
    ap.add_argument('--db', default=DEFAULT_DB)
    ap.add_argument('--out', default=DEFAULT_OUT)
    ap.add_argument('--lite-db', default=None,
                    help='lite DB path (default: etym.lite.db beside --out)')
    ap.add_argument('--depth', type=int, default=100,
                    help='max BFS depth per trigger closure (default 100)')
    ap.add_argument('--max-nodes', type=int, default=100000,
                    help='max nodes per trigger closure (default 100000)')
    ap.add_argument('--limit', type=int, default=0,
                    help='dry-run after N dump lines; never publishes artifacts')
    ap.add_argument('--examples-dir', default=DEFAULT_EXAMPLES_DIR,
                    help='folder for per-trigger Markdown/Graphviz examples '
                         '(default: examples; pass "" to disable)')
    args = ap.parse_args()

    for stream in (sys.stdout, sys.stderr):  # log lines may contain non-ASCII
        try:
            stream.reconfigure(encoding='utf-8')
        except Exception:
            pass
    logsetup.setup_logging()
    log = logging.getLogger('make_lite')
    t0 = time.time()
    lite_db_path = args.lite_db or os.path.join(
        os.path.dirname(args.out), 'etym.lite.db')
    try:
        stats = sync_lite(
            db_path=args.db, dump_path=args.dump, out_path=args.out,
            lite_db_path=lite_db_path, examples_dir=args.examples_dir,
            depth=args.depth, max_nodes=args.max_nodes, limit=args.limit,
            publish=not args.limit, log=log)
    except RuntimeError as exc:
        log.error('lite sync failed: %s', exc)
        sys.exit(1)

    dt = time.time() - t0
    print(f"closure : {stats['nodes']} valid entry nodes")
    print(f"scanned : {stats['lines']} lines in {dt:.1f}s")
    if stats['published']:
        size_kb = os.path.getsize(stats['out_path']) / 1024
        print(f"kept    : {stats['kept']} lines -> {stats['out_path']} "
              f"({size_kb:.1f} KB)")
        print(f"lite db : {stats['lite_db_path']}")
        if stats['examples_dir']:
            print(f"examples: {stats['examples']} page(s) -> "
                  f"{stats['examples_dir']}")
    else:
        print(f"kept    : {stats['kept']} lines (dry run; nothing published)")
    if stats['missing']:
        print(f"warning : {stats['missing']} closure nodes not reached")
    log.info('done in %.1fs', dt)


if __name__ == '__main__':
    main()
