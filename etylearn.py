#!/usr/bin/env python3
"""etylearn - derive etymological relationships and word ancestry from a
kaikki.org Wiktionary JSONL dump (input/data.jsonl).

Subcommands:
  build     Stream the dump once and build a SQLite graph index (input/etym.db).
  ancestry  Print ancestry using valid dump entries only, as Mermaid text.
  info      Show what the dump knows about a word (pos, parents, children).

All activity is logged to logs/etylearn.log.
"""
import argparse
import json
import logging
import os
import re
import sqlite3
import sys
import time
import unicodedata
from collections import deque

LOG_PATH = os.path.join('logs', 'etylearn.log')
DEFAULT_DUMP = os.path.join('input', 'data.jsonl')
DEFAULT_DB = os.path.join('input', 'etym.db')

# --- Relation templates -------------------------------------------------------
# Shape A-single: {1: child_lang, 2: parent_lang, 3: parent_word}
SHAPE_A_SINGLE = {
    'inh': 'inherited', 'der': 'derived', 'bor': 'borrowed',
    'lbor': 'learned borrowing', 'slbor': 'semi-learned borrowing',
    'abor': 'borrowed', 'obor': 'borrowed', 'nkbor': 'borrowed',
    'pbor': 'borrowed', 'sbor': 'borrowed', 'ubor': 'borrowed',
    'uder': 'derived', 'cal': 'calque', 'pcal': 'partial calque',
}
# Shape A-multi: {1: child_lang, 2: parent_lang, 3..n: parent words}
SHAPE_A_MULTI = {'root': 'root'}
# Shape B: {1: lang of components, 2..n: component words}
SHAPE_B = {
    'af': 'affix', 'aff': 'affix', 'afeq': 'affix',
    'surf': 'surface analysis',
    'com': 'compound', 'compound': 'compound',
    'blend': 'blend', 'clipping': 'clipping',
}
# Shape C: etymology-tree templates {ety, etymon}.
#   args: {1: entry lang, 2: ':rel' (colon-prefixed, may carry <..> annotations),
#          3: 'lang:word' or bare 'word' (then same lang as the entry)}.
# Only the FIRST link (args 2+3) is extracted: the direct parent edge.
# Deeper tree groups (args 4+) are redundant with the parent entries' own
# template lines, which query-time recursion already follows (star-style).
# Not parsed (v1): bare-arg2 {{etymon|lang|word}} form (no colon rel),
# nl/id-only templates, unknown relation tokens.
ETY_TEMPLATES = {'ety', 'etymon'}
ETY_REL_MAP = {
    'inh': 'inherited', 'der': 'derived', 'bor': 'borrowed',
    'lbor': 'learned borrowing', 'slbor': 'semi-learned borrowing',
    'ubor': 'borrowed', 'uder': 'derived',
    'cal': 'calque', 'calque': 'calque', 'pcal': 'partial calque',
    'root': 'root',
    'af': 'affix', 'afeq': 'affix', 'aff': 'affix',
    'surf': 'surface analysis',
    'com': 'compound', 'compound': 'compound',
    'blend': 'blend', 'clipping': 'clipping', 'clip': 'clipping',
    'bf': 'back-formation',
    'from': 'derived', 'denominal': 'derived', 'deverbal': 'derived',
    'univ': 'derived',
}

ANNOT_RE = re.compile(r'<[^>]*>')
STRIP_DIACRITICS_LANGS = frozenset({'ang'})


def setup_logging():
    os.makedirs('logs', exist_ok=True)
    fmt = logging.Formatter('%(asctime)s %(levelname)s %(message)s')
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fh = logging.FileHandler(LOG_PATH, encoding='utf-8')
    fh.setFormatter(fmt)
    root.addHandler(fh)
    ch = logging.StreamHandler(sys.stderr)
    ch.setFormatter(fmt)
    root.addHandler(ch)


def clean_term(s):
    """Strip template annotations like <t:...><id:...> and whitespace."""
    if not s:
        return None
    s = ANNOT_RE.sub('', str(s)).strip()
    if not s or s in ('?', '-', '--'):
        return None
    return s


def norm_node_word(w):
    """Normalize a node word: strip one leading '*' (reconstruction marker).
    Returns (word, had_star)."""
    had_star = w.startswith('*')
    if had_star:
        w = w[1:]
    return w, had_star


def normalize_query_word(lang, word):
    if lang not in STRIP_DIACRITICS_LANGS:
        return word
    return ''.join(c for c in unicodedata.normalize('NFD', word)
                   if unicodedata.category(c) != 'Mn')


def query_word_variants(lang, word):
    normalized = normalize_query_word(lang, word)
    return (word,) if normalized == word else (word, normalized)


def numeric_args(args, start):
    """Return values of numeric args >= start, in numeric order."""
    out = []
    for k in sorted((k for k in args if k.isdigit()), key=int):
        if int(k) >= start:
            out.append(args[k])
    return out


def extract_edges(obj):
    """Extract parent edges from one dump entry.
    Returns list of (child_lang, child_word, parent_lang, parent_word, rel, gloss)."""
    entry_lang = (obj.get('lang_code') or '').strip()
    entry_word = clean_term(obj.get('word') or '')
    if not entry_lang or not entry_word:
        return []
    entry_word, _ = norm_node_word(entry_word)
    edges = []
    for t in obj.get('etymology_templates') or []:
        if not isinstance(t, dict):
            continue
        name = (t.get('name') or '').lower().rstrip('+').strip()
        args = t.get('args') or {}
        if not isinstance(args, dict):
            continue
        if name in SHAPE_A_SINGLE:
            plang = args.get('2')
            words = [args.get('3')]
            rel = SHAPE_A_SINGLE[name]
        elif name in SHAPE_A_MULTI:
            plang = args.get('2')
            words = numeric_args(args, 3)
            rel = SHAPE_A_MULTI[name]
        elif name in SHAPE_B:
            plang = args.get('1')
            words = numeric_args(args, 2)
            rel = SHAPE_B[name]
        elif name in ETY_TEMPLATES:
            # first tree link only: arg 2 = ':rel', arg 3 = 'lang:word' or
            # bare word (same lang as the entry)
            rel_arg = clean_term(args.get('2'))
            if not rel_arg or not rel_arg.startswith(':'):
                continue  # nl/id-only or bare-arg2 etymon form: not parsed
            rel = ETY_REL_MAP.get(rel_arg[1:].strip().lower())
            if not rel:
                continue  # unknown relation token
            ref = clean_term(args.get('3'))
            if not ref:
                continue
            if ':' in ref:
                plang, _, w0 = ref.partition(':')
                words = [w0]
            else:
                plang = entry_lang  # bare word: same language as the entry
                words = [ref]
        else:
            continue
        plang = clean_term(plang)
        if not plang:
            continue
        gloss = args.get('t') or args.get('t1') or None
        for w in words:
            cw = clean_term(w)
            if not cw:
                continue
            pw, _star = norm_node_word(cw)
            if not pw:
                continue
            if plang == entry_lang and pw == entry_word:
                continue  # self-loop
            edges.append((entry_lang, entry_word, plang, pw, rel, gloss))
    return edges


# --- build --------------------------------------------------------------------

def cmd_build(args):
    log = logging.getLogger('build')
    t0 = time.time()
    if os.path.exists(args.db):
        log.info('removing existing db %s', args.db)
        os.remove(args.db)
    conn = sqlite3.connect(args.db)
    cur = conn.cursor()
    cur.executescript('''
        CREATE TABLE langs(code TEXT PRIMARY KEY, name TEXT);
        CREATE TABLE entries(lang TEXT NOT NULL, word TEXT NOT NULL,
                             pos TEXT NOT NULL DEFAULT '',
                             PRIMARY KEY(lang, word, pos)) WITHOUT ROWID;
        CREATE TABLE edges(child_lang TEXT NOT NULL, child_word TEXT NOT NULL,
                           parent_lang TEXT NOT NULL, parent_word TEXT NOT NULL,
                           rel TEXT NOT NULL, gloss TEXT,
                           PRIMARY KEY(child_lang, child_word, parent_lang,
                                       parent_word, rel)) WITHOUT ROWID;
        CREATE INDEX idx_edges_parent ON edges(parent_lang, parent_word);
        CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
    ''')
    conn.commit()

    n_lines = n_entries = n_edges = 0
    langs_batch = {}
    entries_batch = []
    edges_batch = []
    BATCH = 20000

    def flush():
        if langs_batch:
            cur.executemany('INSERT OR IGNORE INTO langs(code, name) VALUES (?, ?)',
                            list(langs_batch.items()))
            langs_batch.clear()
        if entries_batch:
            cur.executemany('INSERT OR IGNORE INTO entries(lang, word, pos) VALUES (?, ?, ?)',
                            entries_batch)
            entries_batch.clear()
        if edges_batch:
            cur.executemany('INSERT OR IGNORE INTO edges(child_lang, child_word, parent_lang, parent_word, rel, gloss) VALUES (?, ?, ?, ?, ?, ?)',
                            edges_batch)
            edges_batch.clear()
        conn.commit()

    log.info('scanning dump %s -> %s', args.dump, args.db)
    with open(args.dump, 'r', encoding='utf-8') as f:
        for line in f:
            n_lines += 1
            if args.limit and n_lines > args.limit:
                break
            if n_lines % 500000 == 0:
                dt = time.time() - t0
                log.info('... %d lines, %d entries, %d edges, %.1fs (%.0f lines/s)',
                         n_lines, n_entries, n_edges, dt, n_lines / dt)
            # cheap pre-filter: word/lang_code always present; parse everything
            # because we index all entries, but skip json work when the line
            # cannot contain etymology templates AND we only needed entries.
            try:
                obj = json.loads(line)
            except Exception:
                continue
            lc = obj.get('lang_code')
            w = obj.get('word')
            if not lc or not w:
                continue
            w_clean = clean_term(w)
            if not w_clean:
                continue
            w_clean, _ = norm_node_word(w_clean)
            lang_name = obj.get('lang') or ''
            if lc not in langs_batch:
                langs_batch[lc] = lang_name
            pos = obj.get('pos') or ''
            entries_batch.append((lc, w_clean, pos))
            n_entries += 1
            if '"etymology_templates": [{' in line:
                for e in extract_edges(obj):
                    edges_batch.append(e)
                    n_edges += 1
            if len(entries_batch) >= BATCH:
                flush()
    flush()
    cur.execute('INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)',
                ('built_at', time.strftime('%Y-%m-%d %H:%M:%S')))
    cur.execute('INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)',
                ('lines', str(n_lines)))
    conn.commit()
    # stats
    for table in ('langs', 'entries', 'edges'):
        c = cur.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
        log.info('table %s: %d rows', table, c)
    conn.close()
    log.info('build done: %d lines in %.1fs -> %s', n_lines, time.time() - t0, args.db)


# --- query helpers ------------------------------------------------------------

def open_db(path):
    if not os.path.exists(path):
        raise SystemExit(f'database {path} not found; run "build" first')
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def load_langs(conn):
    return {r['code']: r['name'] for r in conn.execute('SELECT code, name FROM langs')}


def resolve_lang(conn, langs, lang_arg):
    lang_arg = lang_arg.strip()
    if lang_arg in langs:
        return lang_arg
    low = lang_arg.lower()
    for code, name in langs.items():
        if name and name.lower() == low:
            return code
    # prefix match as fallback
    cands = [(c, n) for c, n in langs.items() if n and n.lower().startswith(low)]
    if len(cands) == 1:
        return cands[0][0]
    raise SystemExit(f'language {lang_arg!r} not recognized; '
                     f'{len(cands)} prefix matches: {cands[:10]}')


def resolve_entry_word(conn, lang, word):
    for query_word in query_word_variants(lang, word):
        row = conn.execute(
            'SELECT word FROM entries WHERE lang = ? AND word = ? LIMIT 1',
            (lang, query_word)).fetchone()
        if row:
            return row['word']
    return None


def get_parents(conn, lang, word):
    for query_word in query_word_variants(lang, word):
        rows = list(conn.execute(
            'SELECT parent_lang, parent_word, rel FROM edges '
            'WHERE child_lang = ? AND child_word = ?', (lang, query_word)))
        if rows:
            return [(r['parent_lang'], r['parent_word'], r['rel']) for r in rows]
    return []


def bfs_ancestry(conn, root, max_depth, max_nodes, exclude_rels=frozenset()):
    """Collect only valid entries; omit unresolved refs and their edges.

    Returns (nodes_in_order, edges[(u,v,rel)]) with canonical entries.word labels.
    """
    root_word = resolve_entry_word(conn, root[0], root[1])
    if root_word is None:
        return [], []
    root = (root[0], root_word)
    visited = {root}
    order = [root]
    queue = deque([(root, 0)])
    edges = []
    while queue:
        node, depth = queue.popleft()
        if depth >= max_depth:
            continue
        for pl, pw, rel in get_parents(conn, node[0], node[1]):
            if rel in exclude_rels:
                continue
            parent_word = resolve_entry_word(conn, pl, pw)
            if parent_word is None:
                continue
            parent = (pl, parent_word)
            if parent == node:
                continue
            edges.append((node, parent, rel))
            if parent not in visited:
                visited.add(parent)
                order.append(parent)
                queue.append((parent, depth + 1))
                if len(visited) > max_nodes:
                    logging.getLogger('ancestry').warning(
                        'node limit %d reached; graph truncated', max_nodes)
                    return order, edges
    return order, edges


def transitive_reduction(order, edges):
    """Remove edge (u,v) when v is reachable from u via another path.
    Cycle members are kept. Returns new edge list with merged rel labels."""
    adj = {n: set() for n in order}
    rels = {}
    for u, v, rel in edges:
        if u == v or v not in adj:
            continue
        adj[u].add(v)
        rels.setdefault((u, v), [])
        if rel not in rels[(u, v)]:
            rels[(u, v)].append(rel)

    def reaches(start, target, exclude=None):
        seen = {start}
        dq = deque([start])
        while dq:
            x = dq.popleft()
            for y in adj.get(x, ()):
                if exclude and (x, y) == exclude:
                    continue
                if y == target:
                    return True
                if y not in seen:
                    seen.add(y)
                    dq.append(y)
        return False

    kept = []
    pruned = 0
    for (u, v), rl in rels.items():
        if reaches(v, u):  # cycle member: keep
            kept.append((u, v, '/'.join(rl)))
            continue
        if reaches(u, v, exclude=(u, v)):
            pruned += 1
            continue
        kept.append((u, v, '/'.join(rl)))
    logging.getLogger('ancestry').info(
        'transitive reduction: %d edges in, %d pruned, %d kept',
        len(rels), pruned, len(kept))
    return kept


def is_recon(lang):
    return lang.endswith('-pro')


def emit_mermaid(root, order, edges, langs):
    idx = {node: f'n{i}' for i, node in enumerate(order)}
    lines = ['flowchart BT']
    recon_ids = []
    for node in order:
        lang, word = node
        disp = ('*' if is_recon(lang) else '') + word
        lname = langs.get(lang) or lang
        label = f'{disp}<br/>{lname}'.replace('"', "'").replace('\n', ' ')
        lines.append(f'    {idx[node]}["{label}"]')
        if is_recon(lang):
            recon_ids.append(idx[node])
    for u, v, rel in edges:
        if u not in idx or v not in idx:
            continue
        lbl = rel.replace('|', '/').replace('"', "'")
        lines.append(f'    {idx[u]} -->|{lbl}| {idx[v]}')
    if recon_ids:
        lines.append('    classDef recon stroke-dasharray:4 3;')
        lines.append('    class ' + ','.join(recon_ids) + ' recon;')
    return '\n'.join(lines)


def cmd_ancestry(args):
    log = logging.getLogger('ancestry')
    conn = open_db(args.db)
    langs = load_langs(conn)
    lang = resolve_lang(conn, langs, args.lang)
    word, _ = norm_node_word(clean_term(args.word) or args.word.strip())
    entry_word = resolve_entry_word(conn, lang, word)
    if entry_word is None:
        raise SystemExit(f'word {word!r} ({lang}) not found in entries table')
    word = entry_word
    root = (lang, word)
    t0 = time.time()

    poss = [r['pos'] for r in conn.execute(
        'SELECT DISTINCT pos FROM entries WHERE lang = ? AND word = ?',
        (lang, word))]
    log.info('word %r (%s) pos: %s', word, langs.get(lang, lang), ', '.join(poss))

    exclude = frozenset(r.strip() for r in args.exclude_rels.split(',') if r.strip())
    if exclude:
        log.info('excluding relation types: %s', sorted(exclude))
    order, edges = bfs_ancestry(conn, root, args.depth, args.max_nodes,
                                exclude)
    log.info('BFS: %d nodes, %d raw edges (%.2fs)', len(order), len(edges),
             time.time() - t0)
    if not edges:
        log.warning('no etymology edges found for %r (%s)', word, lang)
    if not args.no_reduce and edges:
        edges = transitive_reduction(order, edges)
    mmd = emit_mermaid(root, order, edges, langs)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            f.write(mmd + '\n')
        log.info('wrote %s', args.out)
    print(mmd)
    conn.close()


def cmd_info(args):
    conn = open_db(args.db)
    langs = load_langs(conn)
    lang = resolve_lang(conn, langs, args.lang)
    word, _ = norm_node_word(clean_term(args.word) or args.word.strip())
    query_word = resolve_entry_word(conn, lang, word) or word
    print(f'== {word} ({langs.get(lang, lang)} / {lang}) ==')
    poss = [r['pos'] for r in conn.execute(
        'SELECT DISTINCT pos FROM entries WHERE lang = ? AND word = ?',
        (lang, query_word))]
    print('pos:', ', '.join(poss) if poss else '(not in entries table)')
    parents = get_parents(conn, lang, word)
    print(f'direct parents ({len(parents)}):')
    for pl, pw, rel in parents:
        disp = ('*' if is_recon(pl) else '') + pw
        print(f'  - {rel}: {disp} ({langs.get(pl, pl)} / {pl})')
    children = list(conn.execute(
        'SELECT child_lang, child_word, rel FROM edges '
        'WHERE parent_lang = ? AND parent_word = ? LIMIT 50', (lang, word)))
    n_children = conn.execute(
        'SELECT COUNT(DISTINCT child_lang || char(0) || child_word) FROM edges '
        'WHERE parent_lang = ? AND parent_word = ?', (lang, word)).fetchone()[0]
    print(f'direct children ({n_children}, showing up to 50):')
    for r in children:
        disp = ('*' if is_recon(r['child_lang']) else '') + r['child_word']
        print(f'  - {r["rel"]}: {disp} ({langs.get(r["child_lang"], r["child_lang"])})')
    conn.close()


def main():
    if sys.stdout.encoding and sys.stdout.encoding.lower().replace('-', '') != 'utf8':
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass
    setup_logging()
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)

    pb = sub.add_parser('build', help='build the SQLite graph index from the dump')
    pb.add_argument('--dump', default=DEFAULT_DUMP)
    pb.add_argument('--db', default=DEFAULT_DB)
    pb.add_argument('--limit', type=int, default=0,
                    help='stop after N lines (for testing)')
    pb.set_defaults(func=cmd_build)

    pa = sub.add_parser(
        'ancestry', help='print Mermaid ancestry using valid entries only')
    pa.add_argument('word')
    pa.add_argument('--lang', required=True, help='language code or name')
    pa.add_argument('--db', default=DEFAULT_DB)
    pa.add_argument('--depth', type=int, default=40)
    pa.add_argument('--max-nodes', type=int, default=400)
    pa.add_argument('--no-reduce', action='store_true',
                    help='disable transitive reduction of short-circuit edges')
    pa.add_argument('--exclude-rels', default='',
                    help='comma-separated relation types to exclude '
                         '(e.g. "affix,surface analysis,clipping,blend")')
    pa.add_argument('--out', help='also write Mermaid text to this file')
    pa.set_defaults(func=cmd_ancestry)

    pi = sub.add_parser('info', help='show dump knowledge about a word')
    pi.add_argument('word')
    pi.add_argument('--lang', required=True)
    pi.add_argument('--db', default=DEFAULT_DB)
    pi.set_defaults(func=cmd_info)

    args = p.parse_args()
    args.func(args)


if __name__ == '__main__':
    main()
