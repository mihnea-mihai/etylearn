#!/usr/bin/env python3
"""mother/en under the YIELD-BASED suppression rule (suppress other
templates only when the line's ety/etymon templates actually yield >=1
edge), reusing the closure extract from the presence-based run.

Builds temp DBs from the saved closure.jsonl with the exact build parser
(worktree @019c709): current rule vs yield-based rule, renders mother/en
on both + the full DB, diffs. Temp files only."""
import argparse
import glob
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
WT_REPO = ('C:/Users/Mihnea/.vibe/worktrees/etylearn-aaec89500f92/'
           'list-all-entries-for-reconstruction')
FULL_DB = os.path.join(ROOT, 'input', 'etym.db')


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tname(t):
    return (t.get('name') or '').lower().rstrip('+').strip()


def render(BP, db_path, word, lang, depth=40, max_nodes=400):
    conn = sqlite3.connect('file:%s?mode=ro&immutable=1' % db_path,
                           uri=True)
    conn.row_factory = sqlite3.Row
    langs = BP.load_langs(conn)
    code = BP.resolve_lang(conn, langs, lang)
    w, _ = BP.norm_node_word(BP.clean_term(word) or word.strip())
    entry_word = BP.resolve_entry_word(conn, code, w) or w
    order, edges = BP.bfs_ancestry(conn, (code, entry_word), depth,
                                   max_nodes)
    if edges:
        edges = BP.transitive_reduction(order, edges)
    mmd = BP.emit_mermaid((code, entry_word), order, edges, langs)
    conn.close()
    return mmd, order, edges


def main():
    tmp = tempfile.mkdtemp(prefix='motheryield_')
    closure = glob.glob('C:/Users/Mihnea/AppData/Local/Temp/'
                        'motherloss_*/closure.jsonl')[0]
    # reuse the parser extracted during the presence-based run if present
    saved = glob.glob('C:/Users/Mihnea/AppData/Local/Temp/'
                      'motherloss_*/etylearn_build.py')
    if saved:
        parser_path = saved[0]
    else:
        parser_path = os.path.join(tmp, 'etylearn_build.py')
        with open(parser_path, 'w', encoding='utf-8', newline='') as f:
            subprocess.run(['git', '-C', WT_REPO, 'show',
                            '019c709:etylearn.py'], stdout=f, check=True)
    BP = load_module('etylearn_build', parser_path)
    print('closure: %s' % closure)
    print('parser: %s' % parser_path)

    def build(db_path, mode):
        orig = BP.extract_entry
        if mode == 'yield':
            def patched(obj):
                ts = obj.get('etymology_templates') or []
                if isinstance(ts, list):
                    ety_ts = [t for t in ts if isinstance(t, dict)
                              and tname(t) in BP.ETY_TEMPLATES]
                    if ety_ts:
                        syn = {'lang_code': obj.get('lang_code'),
                               'word': obj.get('word'),
                               'etymology_templates': ety_ts}
                        if orig(syn)[1]:  # ety yields >=1 edge
                            obj = dict(obj)
                            obj['etymology_templates'] = ety_ts
                return orig(obj)
            BP.extract_entry = patched
        elif mode == 'presence':
            def patched(obj):
                ts = obj.get('etymology_templates') or []
                if isinstance(ts, list) and any(
                        isinstance(t, dict) and tname(t) in BP.ETY_TEMPLATES
                        for t in ts):
                    obj = dict(obj)
                    obj['etymology_templates'] = [
                        t for t in ts if isinstance(t, dict)
                        and tname(t) in BP.ETY_TEMPLATES]
                return orig(obj)
            BP.extract_entry = patched
        try:
            BP.cmd_build(argparse.Namespace(dump=closure, db=db_path,
                                            limit=0))
        finally:
            BP.extract_entry = orig

    dbs = {}
    for mode in ('cur', 'presence', 'yield'):
        db = os.path.join(tmp, '%s.db' % mode)
        build(db, None if mode == 'cur' else mode)
        dbs[mode] = db

    mmd_full, o_full, e_full = render(BP, FULL_DB, 'mother', 'en')
    results = {}
    for mode in ('cur', 'presence', 'yield'):
        mmd, order, edges = render(BP, dbs[mode], 'mother', 'en')
        results[mode] = (mmd, order, edges)
        print('%s: %d nodes, %d reduced edges'
              % (mode, len(order), len(edges)))
    print('fidelity full==cur: %s' % (mmd_full == results['cur'][0]))

    base = set(results['cur'][0].splitlines())
    for mode in ('presence', 'yield'):
        other = set(results[mode][0].splitlines())
        print('')
        print('=== diff cur -> %s ===' % mode)
        for ln in sorted(base - other):
            print(('  LOST:  ' if '-->' not in ln else '  EDGE LOST: ') + ln)
        for ln in sorted(other - base):
            print(('  GAINED:  ' if '-->' not in ln else '  EDGE GAINED: ')
                  + ln)


if __name__ == '__main__':
    main()
