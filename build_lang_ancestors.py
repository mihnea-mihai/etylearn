#!/usr/bin/env python3
"""build_lang_ancestors.py - language-family graph + ancestor-language mapping.

Aggregates the inh-family edges (rel 'inherited', from the inh/inh+
templates) of etym.db to the language level and derives, per language, an
"ancestor language".

User spec 2027-01-02 (v2, supersedes the v1 plain margin rule):
1. Entry-based counting, ALL parents counted: an entry counts toward every
   parent lang it has an inh edge to (~20% of entries carry chained inh
   templates that store the whole chain as direct edges, e.g. en 'cat' ->
   enm + ang + gem-pro + gmw-pro). Shares can sum to >100%.
2. CERTAIN DIRECT PARENTS: a parent P is a certain direct parent of lang L
   iff P is L's raw top parent by distinct-entry count AND its lead over
   the runner-up (raw margin = top share - runner-up share) is >=
   --margin (default 0.25). A fixed 75% share cutoff was rejected
   ("75% is not a good metric").
3. EXCLUSION (one pass): for each lang L, remove parent P from L's
   candidate list iff some certain child C of P (cert[C] == P) is also in
   L's raw candidate list. Optionally only when C's own share in L's list
   is >= --min-child-share (default 0 = exclude regardless of C's share;
   raise it, e.g. 0.10, to stop tiny minority paths from evicting the raw
   top parent). Example (user spec): es has la 0.87 / osp 0.23; osp has
   la 0.99 with margin 0.95, so la is a certain parent of osp; la is
   therefore excluded from es's list and osp wins for es.
4. ANCESTOR: the top remaining candidate by distinct-entry count wins
   (no margin re-applied at the end; every lang with inh edges gets an
   ancestor). All support columns (raw stats, certain parent, excluded
   parents, filtered runner-up/margin) are stored, so any stricter rule
   can be re-applied later with pure SQL.

Self-loops (child lang == parent lang; 1 edge in the full DB) are excluded
from both outputs: a language is not its own ancestor. If exclusion would
empty a lang's list (cert cycle), the raw list is kept (fallback, logged).

Outputs:
  - input/lang_inh_edges.csv  -- the language-family graph: one row per
    (child lang, parent lang) pair with n_edges, n_entries (distinct child
    entries), entry_share, and an `excluded` flag (1 = removed from this
    child's candidate list by the exclusion rule).
  - input/lang_ancestors.csv  -- the ancestor mapping plus all support
    columns.
  - DB tables lang_inh_edges + lang_ancestors in --db (default
    input/etym.db), plus meta keys recording build time, margin,
    min-child-share and rule. Idempotent: tables are dropped and rebuilt
    each run, so re-run after every build_db.py / etylearn.py build.

Usage:
    python build_lang_ancestors.py [--db input/etym.db] [--margin 0.25]
                                   [--min-child-share 0.0] [--out-dir input]
                                   [--no-db-write]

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
DEFAULT_MIN_CHILD_SHARE = 0.0

GRAPH_CSV = 'lang_inh_edges.csv'
MAP_CSV = 'lang_ancestors.csv'

GRAPH_COLUMNS = ['child_lang', 'child_name', 'parent_lang', 'parent_name',
                 'n_edges', 'n_entries', 'entry_share', 'excluded']
MAP_COLUMNS = ['lang', 'lang_name', 'n_inh_entries', 'n_inh_edges',
               'certain_parent', 'excluded_parents',
               'ancestor_lang', 'ancestor_name', 'ancestor_n_entries',
               'ancestor_share', 'filtered_runner_up',
               'filtered_runner_up_share', 'filtered_margin',
               'raw_top_parent', 'raw_top_share', 'raw_runner_up',
               'raw_runner_up_share', 'raw_margin', 'raw_qualifies']

RULE_TEXT = ("rel='inherited' edges; entry-based, ALL parents counted; "
             "certain parent = raw top parent iff raw margin >= margin; "
             "one-pass exclusion of parents whose certain child is in the "
             "same candidate list (child share >= min_child_share); "
             "ancestor = top of the filtered list")


def scan_inh_edges(conn):
    """Aggregate inh edges to lang pairs (self-loops skipped)."""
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


def ranked(d):
    """Sort {parent: n_entries} by (-n_entries, parent) for determinism."""
    return sorted(d.items(), key=lambda t: (-t[1], t[0]))


def build_mapping(pair_entries, lang_entries, margin, min_child_share):
    """Raw stats, certain parents, one-pass exclusion, final ancestors.

    Returns (map_rows, excluded_pairs, fallbacks):
    map_rows[lang] = dict keyed as MAP_COLUMNS (minus names);
    excluded_pairs = {(child_lang, parent_lang)} removed by the rule.
    """
    per_lang = defaultdict(dict)  # clang -> {plang: n_entries}
    for (clang, plang), s in pair_entries.items():
        per_lang[clang][plang] = len(s)
    tot = {l: len(s) for l, s in lang_entries.items()}

    # raw stats + certain parents
    raw_stats = {}
    cert = {}
    for l, parents in per_lang.items():
        r = ranked(parents)
        top, top_n = r[0]
        top_share = top_n / tot[l]
        ru, ru_n = r[1] if len(r) > 1 else (None, 0)
        ru_share = ru_n / tot[l]
        m = top_share - ru_share
        raw_stats[l] = {'raw_top_parent': top, 'raw_top_share': top_share,
                        'raw_runner_up': ru, 'raw_runner_up_share': ru_share,
                        'raw_margin': m, 'raw_qualifies': int(m >= margin)}
        cert[l] = top if m >= margin else None

    children_of = defaultdict(set)  # parent -> {certain children}
    for c, p in cert.items():
        if p:
            children_of[p].add(c)

    # one-pass exclusion + final pick
    map_rows = {}
    excluded_pairs = set()
    fallbacks = 0
    for l, parents in per_lang.items():
        excluded = []
        filtered = {}
        for p, n in ranked(parents):
            hit = any(c != p and c in parents
                      and parents[c] / tot[l] >= min_child_share
                      for c in children_of.get(p, ()))
            if hit:
                excluded.append(p)
            else:
                filtered[p] = n
        if not filtered:  # cert cycle: keep the raw list
            fallbacks += 1
            excluded = []
            filtered = dict(parents)
        for p in excluded:
            excluded_pairs.add((l, p))
        r = ranked(filtered)
        top, top_n = r[0]
        ru, ru_n = r[1] if len(r) > 1 else (None, 0)
        row = {'lang': l,
               'certain_parent': cert[l],
               'excluded_parents': ';'.join(excluded),
               'ancestor_lang': top,
               'ancestor_n_entries': top_n,
               'ancestor_share': top_n / tot[l],
               'filtered_runner_up': ru,
               'filtered_runner_up_share': ru_n / tot[l],
               'filtered_margin': (top_n - ru_n) / tot[l],
               'n_inh_entries': tot[l]}
        row.update(raw_stats[l])
        map_rows[l] = row
    return map_rows, excluded_pairs, fallbacks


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
                        f"{r['entry_share']:.6f}", r['excluded']])
    map_path = os.path.join(out_dir, MAP_CSV)
    with open(map_path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(MAP_COLUMNS)
        for lang in sorted(map_rows):
            r = map_rows[lang]
            w.writerow([lang, names.get(lang, ''),
                        r['n_inh_entries'], r['n_inh_edges'],
                        r['certain_parent'] or '', r['excluded_parents'],
                        r['ancestor_lang'] or '',
                        names.get(r['ancestor_lang'], '') if r['ancestor_lang'] else '',
                        r['ancestor_n_entries'], f"{r['ancestor_share']:.6f}",
                        r['filtered_runner_up'] or '',
                        f"{r['filtered_runner_up_share']:.6f}",
                        f"{r['filtered_margin']:.6f}",
                        r['raw_top_parent'], f"{r['raw_top_share']:.6f}",
                        r['raw_runner_up'] or '',
                        f"{r['raw_runner_up_share']:.6f}",
                        f"{r['raw_margin']:.6f}", r['raw_qualifies']])
    return graph_path, map_path


def write_db(conn, graph_rows, map_rows, names, margin, min_child_share):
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
            excluded INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(child_lang, parent_lang)
        );
        DROP TABLE IF EXISTS lang_ancestors;
        CREATE TABLE lang_ancestors(
            lang TEXT PRIMARY KEY,
            lang_name TEXT NOT NULL DEFAULT '',
            n_inh_entries INTEGER NOT NULL,
            n_inh_edges INTEGER NOT NULL,
            certain_parent TEXT,
            excluded_parents TEXT NOT NULL DEFAULT '',
            ancestor_lang TEXT,
            ancestor_name TEXT,
            ancestor_n_entries INTEGER NOT NULL,
            ancestor_share REAL NOT NULL,
            filtered_runner_up TEXT,
            filtered_runner_up_share REAL NOT NULL DEFAULT 0,
            filtered_margin REAL NOT NULL,
            raw_top_parent TEXT NOT NULL,
            raw_top_share REAL NOT NULL,
            raw_runner_up TEXT,
            raw_runner_up_share REAL NOT NULL DEFAULT 0,
            raw_margin REAL NOT NULL,
            raw_qualifies INTEGER NOT NULL
        );
    ''')
    cur.executemany(
        'INSERT INTO lang_inh_edges(child_lang, parent_lang, n_edges,'
        ' n_entries, entry_share, excluded) VALUES (?,?,?,?,?,?)',
        [(r['child_lang'], r['parent_lang'], r['n_edges'], r['n_entries'],
          r['entry_share'], r['excluded']) for r in graph_rows])
    cur.executemany(
        'INSERT INTO lang_ancestors(lang, lang_name, n_inh_entries,'
        ' n_inh_edges, certain_parent, excluded_parents, ancestor_lang,'
        ' ancestor_name, ancestor_n_entries, ancestor_share,'
        ' filtered_runner_up, filtered_runner_up_share, filtered_margin,'
        ' raw_top_parent, raw_top_share, raw_runner_up, raw_runner_up_share,'
        ' raw_margin, raw_qualifies) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        [(lang, names.get(lang, ''), r['n_inh_entries'], r['n_inh_edges'],
          r['certain_parent'], r['excluded_parents'], r['ancestor_lang'],
          names.get(r['ancestor_lang'], '') if r['ancestor_lang'] else None,
          r['ancestor_n_entries'], r['ancestor_share'],
          r['filtered_runner_up'], r['filtered_runner_up_share'],
          r['filtered_margin'], r['raw_top_parent'], r['raw_top_share'],
          r['raw_runner_up'], r['raw_runner_up_share'], r['raw_margin'],
          r['raw_qualifies'])
         for lang, r in sorted(map_rows.items())])
    now = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
    cur.executemany(
        'INSERT OR REPLACE INTO meta(key, value) VALUES (?,?)',
        [('lang_ancestors_built_at', now),
         ('lang_ancestors_margin', str(margin)),
         ('lang_ancestors_min_child_share', str(min_child_share)),
         ('lang_ancestors_rule', RULE_TEXT)])
    conn.commit()


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--db', default=os.path.join('input', 'etym.db'))
    ap.add_argument('--margin', type=float, default=DEFAULT_MARGIN,
                    help='min raw margin for a "certain direct parent"'
                         ' (default %(default)s)')
    ap.add_argument('--min-child-share', type=float,
                    default=DEFAULT_MIN_CHILD_SHARE,
                    help='only exclude a parent when the certain child' 
                         ' triggering the exclusion has at least this share'
                         ' in the same list (default %(default)s = exclude'
                         ' regardless)')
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

    map_rows, excluded_pairs, fallbacks = build_mapping(
        pair_entries, lang_entries, args.margin, args.min_child_share)
    if fallbacks:
        log.warning('%d langs hit the empty-filtered fallback (cert cycle)',
                    fallbacks)
    for lang, r in map_rows.items():
        r['n_inh_edges'] = lang_edges[lang]

    # language-family graph rows (with excluded flag)
    graph_rows = []
    for (clang, plang), n_edges in pair_edges.items():
        n_entries = len(pair_entries[(clang, plang)])
        graph_rows.append({
            'child_lang': clang, 'parent_lang': plang,
            'n_edges': n_edges, 'n_entries': n_entries,
            'entry_share': n_entries / len(lang_entries[clang]),
            'excluded': int((clang, plang) in excluded_pairs),
        })
    graph_rows.sort(key=lambda r: (r['child_lang'], -r['n_entries'], r['parent_lang']))

    n_changed = sum(1 for r in map_rows.values()
                    if r['ancestor_lang'] != r['raw_top_parent'])
    n_low = sum(1 for r in map_rows.values() if r['ancestor_share'] < 0.10)
    log.info('langs with inh edges: %d; lang pairs: %d; excluded pairs: %d;'
             ' ancestor != raw top for %d langs; %d picks with raw share < 10%%',
             len(map_rows), len(graph_rows), len(excluded_pairs),
             n_changed, n_low)

    graph_path, map_path = write_csvs(args.out_dir, graph_rows, map_rows, names)
    log.info('wrote %s (%d rows) and %s (%d rows)',
             graph_path, len(graph_rows), map_path, len(map_rows))

    if args.db_write:
        write_db(conn, graph_rows, map_rows, names, args.margin,
                 args.min_child_share)
        log.info('rebuilt tables lang_inh_edges + lang_ancestors in %s', args.db)
    conn.close()

    # console summary
    print(f'langs with inh edges: {len(map_rows)}')
    print(f'lang pairs (family graph edges): {len(graph_rows)}'
          f' ({len(excluded_pairs)} excluded by the rule)')
    print(f'ancestor differs from raw top parent for {n_changed} langs')
    print(f'picks with raw share < 10%: {n_low}'
          ' (tiny minority paths; see --min-child-share)')
    print('\nfiltered-margin sweep (re-apply a margin rule on the filtered'
          ' list, post-hoc):')
    for m in (0.10, 0.25, 0.50):
        ok = sum(1 for r in map_rows.values() if r['filtered_margin'] >= m)
        print(f'  filtered margin >= {m:.2f}: {ok}/{len(map_rows)} langs')
    print(f'\nfamous langs (margin {args.margin}, min-child-share'
          f' {args.min_child_share}):')
    for lang in ('es', 'en', 'fr', 'de', 'nl', 'pt', 'it', 'ru', 'uk', 'be',
                 'ang', 'enm', 'pl', 'la', 'osp', 'fro', 'sa', 'hi', 'tr',
                 'fi', 'el', 'sv', 'is', 'ca', 'kk'):
        r = map_rows.get(lang)
        if not r:
            continue
        print(f"  {lang:>6} -> {r['ancestor_lang'] or '-':<12}"
              f" share={r['ancestor_share']:.2f}"
              f" fmargin={r['filtered_margin']:.2f}"
              f" certain={r['certain_parent'] or '-'}"
              f" excluded={r['excluded_parents'] or '-'}"
              f" (raw top {r['raw_top_parent']} {r['raw_top_share']:.2f})")


if __name__ == '__main__':
    main()
