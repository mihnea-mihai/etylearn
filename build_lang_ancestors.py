#!/usr/bin/env python3
"""build_lang_ancestors.py - language-family graph + ancestor-language mapping.

Aggregates the inh-family edges (rel 'inherited', from the inh/inh+
templates) of etym.db to the language level and derives, per language, an
"ancestor language".

User spec 2027-01-02:
- Count ALL parents, entry-based: an entry counts toward every parent lang
  it has an inh edge to (~20% of entries carry chained inh templates that
  store the whole chain as direct edges, e.g. en 'cat' -> enm + ang +
  gem-pro + gmw-pro). Shares can therefore sum to >100%.
- A fixed 75% share cutoff was REJECTED ("75% is not a good metric"): the
  ancestor is the FIRST (top) parent by distinct-entry count, provided the
  difference between first and second is large enough -- margin =
  top share - runner-up share (share points) must be >= --margin
  (default 0.25). Every lang's top/runner-up/margin is stored, so any
  threshold can be re-applied later with pure SQL.

Outputs:
  - input/lang_inh_edges.csv  -- the language-family graph: one row per
    (child lang, parent lang) pair with n_edges, n_entries (distinct child
    entries), entry_share.
  - input/lang_ancestors.csv  -- the ancestor mapping plus support columns
    (top parent, runner-up, margin, qualifies).
  - DB tables lang_inh_edges + lang_ancestors in --db (default
    input/etym.db), plus meta keys recording build time, margin and rule.
    Idempotent: tables are dropped and rebuilt each run, so re-run after
    every build_db.py / etylearn.py build.

Self-loops (child lang == parent lang; 1 edge in the full DB) are excluded
from both outputs: a language is not its own ancestor.

Usage:
    python build_lang_ancestors.py [--db input/etym.db] [--margin 0.25]
                                   [--out-dir input] [--no-db-write]

To capture the mapping in the lite DB too, run with --db input/etym.lite.db
(mapping is then computed from lite edges only). Logs to logs/etylearn.log
per project convention (via logsetup.py).
"""
import argparse
import csv
import logging
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

import logsetup

log = logging.getLogger('build_lang_ancestors')

INH_REL = 'inherited'
DEFAULT_MARGIN = 0.25

GRAPH_CSV = 'lang_inh_edges.csv'
MAP_CSV = 'lang_ancestors.csv'

GRAPH_COLUMNS = ['child_lang', 'child_name', 'parent_lang', 'parent_name',
                 'n_edges', 'n_entries', 'entry_share']
MAP_COLUMNS = ['lang', 'lang_name', 'ancestor_lang', 'ancestor_name',
               'top_parent', 'top_share', 'runner_up', 'runner_up_share',
               'margin', 'qualifies', 'n_inh_entries', 'n_inh_edges']


def scan_inh_edges(conn):
    """Aggregate inh edges to lang pairs.

    Returns (pair_edges, pair_entries, lang_entries, lang_edges, self_loops):
    pair_edges[(clang, plang)] = edge count;
    pair_entries[(clang, plang)] = set of child source_ids;
    lang_entries[clang] = set of child source_ids with >=1 inh edge;
    lang_edges[clang] = inh edge count.
    """
    pair_edges = Counter()
    pair_entries = defaultdict(set)
    lang_entries = defaultdict(set)
    lang_edges = Counter()
    self_loops = 0
    q = '''
        SELECT c.lang, p.lang, e.child_source_id
        FROM edges e
        JOIN entries c ON e.child_source_id = c.source_id
        JOIN entries p ON e.parent_source_id = p.source_id
        WHERE e.rel = ?
    '''
    for clang, plang, cid in conn.execute(q, (INH_REL,)):
        if clang == plang:
            self_loops += 1
            continue
        pair_edges[(clang, plang)] += 1
        pair_entries[(clang, plang)].add(cid)
        lang_entries[clang].add(cid)
        lang_edges[clang] += 1
    return pair_edges, pair_entries, lang_entries, lang_edges, self_loops


def build_mapping(pair_entries, lang_entries, margin):
    """Per lang: ranked parents, top/runner-up shares, margin, ancestor.

    Returns {lang: dict(row)} keyed as MAP_COLUMNS (minus names).
    """
    # group parent stats per child lang
    per_lang = defaultdict(list)  # clang -> [(plang, n_entries)]
    for (clang, plang), s in pair_entries.items():
        per_lang[clang].append((plang, len(s)))

    rows = {}
    for lang, entries in lang_entries.items():
        tot = len(entries)
        ranked = sorted(per_lang[lang], key=lambda t: (-t[1], t[0]))
        top_lang, top_n = ranked[0]
        top_share = top_n / tot
        if len(ranked) > 1:
            runner_up, runner_n = ranked[1]
            runner_share = runner_n / tot
        else:
            runner_up, runner_share = None, 0.0
        m = top_share - runner_share
        qualifies = m >= margin
        rows[lang] = {
            'lang': lang,
            'ancestor_lang': top_lang if qualifies else None,
            'top_parent': top_lang,
            'top_share': top_share,
            'runner_up': runner_up,
            'runner_up_share': runner_share,
            'margin': m,
            'qualifies': int(qualifies),
            'n_inh_entries': tot,
        }
    return rows


def write_csvs(out_dir, graph_rows, map_rows, names):
    os.makedirs(out_dir, exist_ok=True)
    graph_path = os.path.join(out_dir, GRAPH_CSV)
    with open(graph_path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(GRAPH_COLUMNS)
        for r in graph_rows:
            w.writerow([r['child_lang'], names.get(r['child_lang'], ''),
                        r['parent_lang'], names.get(r['parent_lang'], ''),
                        r['n_edges'], r['n_entries'],
                        f"{r['entry_share']:.6f}"])
    map_path = os.path.join(out_dir, MAP_CSV)
    with open(map_path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(MAP_COLUMNS)
        for lang in sorted(map_rows):
            r = map_rows[lang]
            w.writerow([lang, names.get(lang, ''),
                        r['ancestor_lang'] or '',
                        names.get(r['ancestor_lang'], '') if r['ancestor_lang'] else '',
                        r['top_parent'], f"{r['top_share']:.6f}",
                        r['runner_up'] or '', f"{r['runner_up_share']:.6f}",
                        f"{r['margin']:.6f}", r['qualifies'],
                        r['n_inh_entries'], r['n_inh_edges']])
    return graph_path, map_path


def write_db(conn, graph_rows, map_rows, names, margin):
    """Drop + rebuild the lang_inh_edges / lang_ancestors tables + meta."""
    cur = conn.cursor()
    cur.executescript('''
        DROP TABLE IF EXISTS lang_inh_edges;
        CREATE TABLE lang_inh_edges(
            child_lang TEXT NOT NULL,
            parent_lang TEXT NOT NULL,
            n_edges INTEGER NOT NULL,
            n_entries INTEGER NOT NULL,
            entry_share REAL NOT NULL,
            PRIMARY KEY(child_lang, parent_lang)
        );
        DROP TABLE IF EXISTS lang_ancestors;
        CREATE TABLE lang_ancestors(
            lang TEXT PRIMARY KEY,
            lang_name TEXT NOT NULL DEFAULT '',
            n_inh_entries INTEGER NOT NULL,
            n_inh_edges INTEGER NOT NULL,
            ancestor_lang TEXT,
            ancestor_name TEXT,
            top_parent TEXT NOT NULL,
            top_share REAL NOT NULL,
            runner_up TEXT,
            runner_up_share REAL NOT NULL DEFAULT 0,
            margin REAL NOT NULL,
            qualifies INTEGER NOT NULL
        );
    ''')
    cur.executemany(
        'INSERT INTO lang_inh_edges(child_lang, parent_lang, n_edges,'
        ' n_entries, entry_share) VALUES (?,?,?,?,?)',
        [(r['child_lang'], r['parent_lang'], r['n_edges'], r['n_entries'],
          r['entry_share']) for r in graph_rows])
    cur.executemany(
        'INSERT INTO lang_ancestors(lang, lang_name, n_inh_entries,'
        ' n_inh_edges, ancestor_lang, ancestor_name, top_parent, top_share,'
        ' runner_up, runner_up_share, margin, qualifies)'
        ' VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
        [(lang, names.get(lang, ''), r['n_inh_entries'], r['n_inh_edges'],
          r['ancestor_lang'],
          names.get(r['ancestor_lang'], '') if r['ancestor_lang'] else None,
          r['top_parent'], r['top_share'], r['runner_up'],
          r['runner_up_share'], r['margin'], r['qualifies'])
         for lang, r in sorted(map_rows.items())])
    now = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
    cur.executemany(
        'INSERT OR REPLACE INTO meta(key, value) VALUES (?,?)',
        [('lang_ancestors_built_at', now),
         ('lang_ancestors_margin', str(margin)),
         ('lang_ancestors_rule',
          "rel='inherited' edges; entry-based, ALL parents counted; ancestor"
          " = top parent by distinct entries iff (top share - runner-up"
          " share) >= margin")])
    conn.commit()


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--db', default=os.path.join('input', 'etym.db'))
    ap.add_argument('--margin', type=float, default=DEFAULT_MARGIN,
                    help='min lead of top parent over runner-up, in share'
                         ' points (default %(default)s)')
    ap.add_argument('--out-dir', default='input',
                    help='directory for the CSV outputs (default input)')
    ap.add_argument('--no-db-write', dest='db_write', action='store_false',
                    default=True,
                    help='only write the CSVs, do not touch the DB')
    args = ap.parse_args()

    for stream in (sys.stdout, sys.stderr):  # log lines may contain non-ASCII
        try:
            stream.reconfigure(encoding='utf-8')
        except Exception:
            pass
    logsetup.setup_logging()

    log.info('scanning inh-family edges (rel=%r) in %s', INH_REL, args.db)
    conn = sqlite3.connect(args.db)
    names = {code: name for code, name in conn.execute('SELECT code, name FROM langs')}
    pair_edges, pair_entries, lang_entries, lang_edges, self_loops = \
        scan_inh_edges(conn)
    if self_loops:
        log.warning('excluded %d self-loop inh edges (child lang == parent lang)',
                    self_loops)
    if not lang_entries:
        log.error('no inh edges found in %s -- nothing to do', args.db)
        conn.close()
        sys.exit(1)

    # language-family graph rows
    graph_rows = []
    for (clang, plang), n_edges in pair_edges.items():
        n_entries = len(pair_entries[(clang, plang)])
        graph_rows.append({
            'child_lang': clang, 'parent_lang': plang,
            'n_edges': n_edges, 'n_entries': n_entries,
            'entry_share': n_entries / len(lang_entries[clang]),
        })
    graph_rows.sort(key=lambda r: (r['child_lang'], -r['n_entries'], r['parent_lang']))

    map_rows = build_mapping(pair_entries, lang_entries, args.margin)
    for lang, r in map_rows.items():
        r['n_inh_edges'] = lang_edges[lang]

    n_qual = sum(r['qualifies'] for r in map_rows.values())
    log.info('langs with inh edges: %d; lang pairs: %d; ancestor assigned'
             ' (margin >= %.2f): %d', len(map_rows), len(graph_rows),
             args.margin, n_qual)

    graph_path, map_path = write_csvs(args.out_dir, graph_rows, map_rows, names)
    log.info('wrote %s (%d rows) and %s (%d rows)',
             graph_path, len(graph_rows), map_path, len(map_rows))

    if args.db_write:
        write_db(conn, graph_rows, map_rows, names, args.margin)
        log.info('rebuilt tables lang_inh_edges + lang_ancestors in %s', args.db)
    conn.close()

    # console summary: margin sweep + examples
    print(f'langs with inh edges: {len(map_rows)}')
    print(f'lang pairs (family graph edges): {len(graph_rows)}')
    print('margin sweep (top share - runner-up share):')
    for m in (0.10, 0.15, 0.20, 0.25, 0.30, 0.50):
        ok = sum(1 for r in map_rows.values() if r['margin'] >= m)
        print(f'  margin >= {m:.2f}: {ok}/{len(map_rows)} langs qualify')
    print(f'\ntop 15 langs by inh entries (margin threshold {args.margin}):')
    for lang, r in sorted(map_rows.items(),
                          key=lambda kv: -kv[1]['n_inh_entries'])[:15]:
        anc = r['ancestor_lang'] or '(none)'
        print(f"  {lang:>10} entries={r['n_inh_entries']:>6}"
              f"  top={r['top_parent']} ({r['top_share']:.0%})"
              f"  runner-up={r['runner_up'] or '-'} ({r['runner_up_share']:.0%})"
              f"  margin={r['margin']:.2f}  ancestor={anc}")


if __name__ == '__main__':
    main()
