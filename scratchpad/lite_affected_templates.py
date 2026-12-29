#!/usr/bin/env python3
"""List, for every AFFECTED line in the lite dump (lines where ety/etymon
co-occurs with other relation templates), the full etymology_templates list
in order, marked [ETY] / [REL] / [ignored], with compact args, plus the
parents the suppression rule would lose on that line (main parser).

Read-only. Output: stdout + logs/lite_affected_templates.txt
"""
import importlib.util
import json
import os
import sys
from collections import Counter

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

spec = importlib.util.spec_from_file_location(
    'etylearn_main', os.path.join(ROOT, 'etylearn.py'))
E = importlib.util.module_from_spec(spec)
spec.loader.exec_module(E)

ETY = set(E.ETY_TEMPLATES)
REL = set(E.SHAPE_A_SINGLE) | set(E.SHAPE_A_MULTI) | set(E.SHAPE_B)
OUT = os.path.join(ROOT, 'logs', 'lite_affected_templates.txt')

_out = open(OUT, 'w', encoding='utf-8')


def emit(msg=''):
    print(msg)
    _out.write(msg + '\n')


def tname(t):
    return (t.get('name') or '').lower().rstrip('+').strip()


def compact_args(name, args):
    """Short readable arg summary for one template."""
    if not isinstance(args, dict):
        return ''
    nums = sorted((k for k in args if k.isdigit()), key=int)
    if name in ETY:
        # arg2 = ':rel' token (or bare component), arg3+ = components
        rel = args.get('2', '')
        comps = [args[k] for k in nums if int(k) >= 3][:4]
        s = 'arg2=%r' % rel
        if comps:
            s += ' comps=%s' % comps
        if args.get('id'):
            s += ' id=%r' % args['id']
        return s
    # relation templates: show first 4 numeric args
    vals = [args[k] for k in nums][:4]
    return 'args=%s' % vals


def main():
    path = os.path.join(ROOT, 'input', 'data.lite.jsonl')
    n_lines = n_affected = 0
    with open(path, encoding='utf-8') as f:
        for line in f:
            n_lines += 1
            obj = json.loads(line)
            ts = obj.get('etymology_templates') or []
            if not isinstance(ts, list):
                continue
            tl = [t for t in ts if isinstance(t, dict)]
            names = [tname(t) for t in tl]
            has_ety = any(n in ETY for n in names)
            has_rel = any(n in REL for n in names)
            if not (has_ety and has_rel):
                continue
            n_affected += 1
            word = obj.get('word')
            lang = obj.get('lang_code')
            pos = obj.get('pos') or ''
            emit('')
            emit('--- line %d: %s/%s pos=%r  (%d templates)'
                 % (n_lines, word, lang, pos, len(tl)))
            # ety edges vs rel edges (main parser), for loss info
            ety_ts = [t for t in tl if tname(t) in ETY]
            full = E.extract_entry(obj)[1]
            syn = {'lang_code': obj.get('lang_code'),
                   'word': obj.get('word'),
                   'etymology_templates': ety_ts}
            ety = E.extract_entry(syn)[1]
            c_full = Counter((e[2], e[3], e[4], e[5], e[6]) for e in full)
            c_ety = Counter((e[2], e[3], e[4], e[5], e[6]) for e in ety)
            rel_keys = c_full - c_ety
            ety_loose = {(e[3], e[4]) for e in ety}
            lost = sorted({(k[1], k[2]) for k in rel_keys} - ety_loose)
            for i, t in enumerate(tl, 1):
                n = tname(t)
                mark = ('[ETY]' if n in ETY else
                        '[REL]' if n in REL else '[ignored]')
                emit('  %d. %s %s  %s'
                     % (i, mark, n, compact_args(n, t.get('args'))))
            emit('  ety yields %d edge(s); rel templates yield %d; '
                 'LOST under rule (line level): %s'
                 % (len(ety), sum(rel_keys.values()),
                    lost if lost else 'none'))
    emit('')
    emit('total lines: %d, affected: %d' % (n_lines, n_affected))
    _out.close()


if __name__ == '__main__':
    main()
