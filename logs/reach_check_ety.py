#!/usr/bin/env python3
"""Reachability spot-check for the ety-suppression report.

For each example loss in logs/ety_suppression_results.json (main parser),
checks whether the lost parent is still reachable from the child via
alternate paths in the current DB:
  - reach_today: BFS in the current DB (direct edge present)
  - reach_new_approx: BFS where the child's lost direct edges are banned
    (deeper nodes unrestricted -> OVERestimates survival; true new-rule
    reachability is a subset, so true loss >= measured loss)
Read-only against input/etym.db.
"""
import importlib.util
import json
import os
import sqlite3
import sys
from collections import deque

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
DB = os.path.join(ROOT, 'input', 'etym.db')


def load_parser(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


M = load_parser('etylearn_main', os.path.join(ROOT, 'etylearn.py'))


def norm_word(w):
    w = M.clean_term(w or '')
    w, _star = M.norm_node_word(w)
    return w


def children_of(conn, node):
    return conn.execute(
        'SELECT parent_lang, parent_word FROM edges '
        'WHERE child_lang=? AND child_word=?', node).fetchall()


def bfs(conn, root, banned_first_hop, max_depth=40, max_nodes=3000):
    seen = {root}
    q = deque()
    for pl, pw in children_of(conn, root):
        node = (pl, pw)
        if node in banned_first_hop or node in seen:
            continue
        seen.add(node)
        q.append((node, 1))
    while q:
        node, d = q.popleft()
        if d >= max_depth or len(seen) >= max_nodes:
            continue
        for pl, pw in children_of(conn, node):
            nxt = (pl, pw)
            if nxt not in seen:
                seen.add(nxt)
                q.append((nxt, d + 1))
    return seen


def main():
    with open('logs/ety_suppression_results.json', encoding='utf-8') as f:
        r = json.load(f)
    examples = r['parsers']['main']['examples']
    conn = sqlite3.connect('file:%s?mode=ro&immutable=1' % DB, uri=True)
    stats = {'examples': 0, 'lost_parents': 0, 'not_reachable_today': 0,
             'lost_under_rule_approx': 0, 'survives_approx': 0}
    surviving_examples = []
    lost_examples = []
    for e in examples:
        child = ((e['child_lang'] or '').strip(), norm_word(e['child_word']))
        lost = {(k[0], k[1]) for k in e['lost']}
        if not lost:
            continue
        stats['examples'] += 1
        reach_today = bfs(conn, child, set())
        reach_new = bfs(conn, child, lost)
        n_lost = n_surv = 0
        for p in lost:
            stats['lost_parents'] += 1
            if p not in reach_today:
                stats['not_reachable_today'] += 1
            elif p not in reach_new:
                stats['lost_under_rule_approx'] += 1
                n_lost += 1
            else:
                stats['survives_approx'] += 1
                n_surv += 1
        rec = {'child': list(child), 'n_lost_parents': len(lost),
               'unreachable_under_rule_approx': n_lost,
               'surviving_via_alt_paths_approx': n_surv}
        if n_lost:
            lost_examples.append(rec)
        else:
            surviving_examples.append(rec)
    conn.close()
    print(json.dumps(stats, indent=1))
    print('examples with >=1 truly-lost parent (approx): %d'
          % len(lost_examples))
    for rec in lost_examples[:10]:
        print('  LOST ', json.dumps(rec, ensure_ascii=False))
    print('examples where all lost parents survive via alt paths (approx): %d'
          % len(surviving_examples))
    for rec in surviving_examples[:10]:
        print('  SURV ', json.dumps(rec, ensure_ascii=False))


if __name__ == '__main__':
    main()
