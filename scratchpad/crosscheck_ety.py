#!/usr/bin/env python3
"""Cross-check logs/report_ety_suppression.py edge extraction against the
built DB (input/etym.db, built with the worktree parser). Read-only.

For each sampled child group, compares the db's edge projection
(parent_lang, parent_word, rel) with the scanner's cur_strict set.
Usage: python -X utf8 logs/crosscheck_ety.py [results.json]
"""
import importlib.util
import json
import os
import sqlite3
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
DB = os.path.join(ROOT, 'input', 'etym.db')
WT_PARSER = ('C:/Users/Mihnea/.vibe/worktrees/etylearn-aaec89500f92/'
             'list-all-entries-for-reconstruction/etylearn.py')


def load_parser(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    results_path = (sys.argv[1] if len(sys.argv) > 1
                    else 'logs/ety_suppression_results.json')
    with open(results_path, encoding='utf-8') as f:
        r = json.load(f)
    wt = load_parser('etylearn_wt', WT_PARSER)
    conn = sqlite3.connect('file:%s?mode=ro&immutable=1' % DB, uri=True)
    for label in ('worktree', 'main'):
        if label not in r['parsers']:
            continue
        sample = r['parsers'][label].get('crosscheck_sample') or []
        match = mismatch = 0
        diffs = []
        for s in sample:
            lang = (s['child_lang'] or '').strip()
            word = wt.clean_term(s['child_word'] or '')
            word, _star = wt.norm_node_word(word)
            rows = conn.execute(
                'SELECT parent_lang, parent_word, rel FROM edges '
                'WHERE child_lang=? AND child_word=?', (lang, word)).fetchall()
            db_set = {(a, b, c) for a, b, c in rows}
            my_set = {tuple(x) for x in s['cur_strict']}
            if db_set == my_set:
                match += 1
            else:
                mismatch += 1
                if len(diffs) < 6:
                    diffs.append({
                        'child': [s['child_lang'], s['child_word']],
                        'has_ety': s['has_ety'],
                        'db_only': sorted([list(x) for x in db_set - my_set])[:6],
                        'mine_only': sorted([list(x) for x in my_set - db_set])[:6],
                    })
        print('%s: match=%d mismatch=%d (of %d sampled)'
              % (label, match, mismatch, len(sample)))
        for d in diffs:
            print('  DIFF', json.dumps(d, ensure_ascii=False))
    conn.close()


if __name__ == '__main__':
    main()
