#!/usr/bin/env python3
"""Concrete demo: build two TEMP dbs from the lite dump with the main parser
- current rule vs ety/etymon-suppression rule - and diff the ancestry
Graphviz DOT output for the project's trigger words. Temp dbs only; the main
DB and dump are never touched."""
import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

spec = importlib.util.spec_from_file_location(
    'etylearn_main', os.path.join(ROOT, 'etylearn.py'))
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)

TRIGGERS = [('mother', 'en'), ('father', 'en'), ('brother', 'en'),
            ('sister', 'en'), ('modren', 'enm')]


def nm(t):
    return (t.get('name') or '').lower().rstrip('+').strip()


def build(db_path, suppress):
    orig = E.extract_entry
    if suppress:
        def patched(obj):
            ts = obj.get('etymology_templates') or []
            if isinstance(ts, list) and any(
                    isinstance(t, dict) and nm(t) in E.ETY_TEMPLATES
                    for t in ts):
                obj = dict(obj)
                obj['etymology_templates'] = [
                    t for t in ts
                    if isinstance(t, dict) and nm(t) in E.ETY_TEMPLATES]
            return orig(obj)
        E.extract_entry = patched
    try:
        E.cmd_build(argparse.Namespace(dump='input/data.lite.jsonl',
                                       db=db_path, limit=0))
    finally:
        E.extract_entry = orig


def ancestry(db_path, word, lang):
    res = subprocess.run(
        [sys.executable, '-X', 'utf8', 'etylearn.py', 'ancestry', word,
         '--lang', lang, '--db', db_path],
        capture_output=True, text=True, encoding='utf-8', errors='replace')
    return res.stdout, res.returncode


def nodes_edges(dot):
    nodes = set()
    edges = set()
    for ln in dot.splitlines():
        ln = ln.strip()
        if ' -> ' in ln:
            edges.add(ln)
        elif ln.startswith('"') and ' [label=' in ln:
            nodes.add(ln)
    return nodes, edges


def main():
    tmp = tempfile.mkdtemp(prefix='etyrule_')
    try:
        db_cur = os.path.join(tmp, 'cur.db')
        db_new = os.path.join(tmp, 'new.db')
        build(db_cur, suppress=False)
        build(db_new, suppress=True)
        for word, lang in TRIGGERS:
            dot_cur, rc1 = ancestry(db_cur, word, lang)
            dot_new, rc2 = ancestry(db_new, word, lang)
            n1, e1 = nodes_edges(dot_cur)
            n2, e2 = nodes_edges(dot_new)
            print('=== %s/%s (rc %d/%d)' % (word, lang, rc1, rc2))
            print('  current rule: %d nodes, %d edges'
                  % (len(n1), len(e1)))
            print('  suppression : %d nodes, %d edges'
                  % (len(n2), len(e2)))
            gone_nodes = n1 - n2
            gone_edges = e1 - e2
            if gone_nodes:
                print('  nodes lost:')
                for x in sorted(gone_nodes):
                    print('    -', x)
            if gone_edges:
                print('  edges lost: %d' % len(gone_edges))
                for x in sorted(gone_edges)[:12]:
                    print('    -', x)
            if not gone_nodes and not gone_edges:
                print('  IDENTICAL graph')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
