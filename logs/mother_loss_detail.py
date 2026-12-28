#!/usr/bin/env python3
"""Exact mother/en loss detail under the ety-suppression rule, on FULL data.

1. Extract the exact parser that built the current DB (worktree @58efd81).
2. Compute mother/en's ascendant closure from the full DB with that parser.
3. Stream data.jsonl once, keep every line of every closure word.
4. Build two TEMP DBs from those lines with that parser: current rule vs
   suppression rule (extract_entry monkeypatched to drop non-ety templates
   on lines where ety/etymon is present).
5. Fidelity check: current-rule temp DB must reproduce the full-DB
   mother/en ancestry byte-identically.
6. Diff the two ancestry Mermaid outputs; attribute every lost edge to the
   line + template that produced it and show what the ety tree covers.

Temp files only; input/ is never written. Output also saved to
logs/mother_loss_detail.txt.
"""
import argparse
import importlib.util
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
sys.stderr.reconfigure(encoding='utf-8', errors='replace')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
WT_REPO = ('C:/Users/Mihnea/.vibe/worktrees/etylearn-aaec89500f92/'
           'list-all-entries-for-reconstruction')
FULL_DB = os.path.join(ROOT, 'input', 'etym.db')
DUMP = os.path.join(ROOT, 'input', 'data.jsonl')
KEEP = ('word', 'lang', 'lang_code', 'pos', 'etymology_templates')
OUT_TXT = os.path.join(ROOT, 'logs', 'mother_loss_detail.txt')

log = logging.getLogger('mother-detail')
_out = open(OUT_TXT, 'w', encoding='utf-8')


def emit(msg=''):
    print(msg)
    _out.write(msg + '\n')
    _out.flush()


def setup_logging():
    os.makedirs('logs', exist_ok=True)
    fmt = logging.Formatter('%(asctime)s %(levelname)s %(message)s')
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fh = logging.FileHandler('logs/etylearn.log', encoding='utf-8')
    fh.setFormatter(fmt)
    root.addHandler(fh)


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tname(t):
    return (t.get('name') or '').lower().rstrip('+').strip()


def render(BP, db_path, word, lang, depth=40, max_nodes=400):
    """Replicate cmd_ancestry's render path in-process."""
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
    ap = argparse.ArgumentParser()
    ap.add_argument('--build-rev', default='019c709',
                    help='worktree git rev whose etylearn.py built the '
                         'current full DB')
    args = ap.parse_args()
    setup_logging()
    t0 = time.time()
    tmp = tempfile.mkdtemp(prefix='motherloss_')
    emit('temp dir: %s' % tmp)

    # 1. exact build parser
    parser_path = os.path.join(tmp, 'etylearn_build.py')
    with open(parser_path, 'w', encoding='utf-8', newline='') as f:
        subprocess.run(['git', '-C', WT_REPO, 'show',
                        '%s:etylearn.py' % args.build_rev],
                       stdout=f, check=True)
    BP = load_module('etylearn_build', parser_path)
    emit('build parser: worktree @%s' % args.build_rev)

    # 2. closure from the full DB
    conn = sqlite3.connect('file:%s?mode=ro&immutable=1' % FULL_DB,
                           uri=True)
    conn.row_factory = sqlite3.Row
    langs = BP.load_langs(conn)
    code = BP.resolve_lang(conn, langs, 'en')
    w, _ = BP.norm_node_word(BP.clean_term('mother'))
    order, edges = BP.bfs_ancestry(conn, (code, w), 100, 100000)
    conn.close()
    closure_words = {(n[0], n[1]) for n in order}
    emit('closure: %d nodes, %d raw edges, langs=%s'
         % (len(order), len(edges),
            sorted({l for l, _w in closure_words})))

    # 3. scan the dump for closure lines
    closure_langs = sorted({l for l, _w in closure_words})
    pre = re.compile(r'"lang_code": ?"(?:'
                     + '|'.join(re.escape(c) for c in closure_langs)
                     + r'")')
    kept = []
    n = 0
    ts = time.time()
    with open(DUMP, 'r', encoding='utf-8') as f:
        for line in f:
            n += 1
            if n % 2000000 == 0:
                log.info('scan: %d lines, %d kept, %.0fs', n, len(kept),
                         time.time() - ts)
            if not pre.search(line):
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            lc = obj.get('lang_code')
            w0 = obj.get('word')
            if not lc or not w0:
                continue
            cw = BP.clean_term(w0)
            if not cw:
                continue
            cw, _ = BP.norm_node_word(cw)
            if (lc, cw) not in closure_words:
                continue
            kept.append({k: obj[k] for k in KEEP if k in obj})
    emit('scan: %d lines in %.0fs, kept %d closure lines'
         % (n, time.time() - ts, len(kept)))
    closure_path = os.path.join(tmp, 'closure.jsonl')
    with open(closure_path, 'w', encoding='utf-8') as f:
        for obj in kept:
            f.write(json.dumps(obj, ensure_ascii=False) + '\n')

    # 4. build cur + new temp DBs
    def build(db_path, suppress):
        orig = BP.extract_entry
        if suppress:
            def patched(obj):
                ts_ = obj.get('etymology_templates') or []
                if isinstance(ts_, list) and any(
                        isinstance(t, dict)
                        and tname(t) in BP.ETY_TEMPLATES for t in ts_):
                    obj = dict(obj)
                    obj['etymology_templates'] = [
                        t for t in ts_
                        if isinstance(t, dict)
                        and tname(t) in BP.ETY_TEMPLATES]
                return orig(obj)
            BP.extract_entry = patched
        try:
            BP.cmd_build(argparse.Namespace(dump=closure_path,
                                            db=db_path, limit=0))
        finally:
            BP.extract_entry = orig

    cur_db = os.path.join(tmp, 'cur.db')
    new_db = os.path.join(tmp, 'new.db')
    build(cur_db, False)
    build(new_db, True)

    # 5. render + fidelity check
    mmd_full, order_full, edges_full = render(BP, FULL_DB, 'mother', 'en')
    mmd_cur, order_cur, edges_cur = render(BP, cur_db, 'mother', 'en')
    mmd_new, order_new, edges_new = render(BP, new_db, 'mother', 'en')
    emit('')
    emit('fidelity: full-DB render == cur-temp-DB render: %s'
         % (mmd_full == mmd_cur))
    emit('nodes: full=%d cur=%d new=%d | reduced edges: full=%d cur=%d new=%d'
         % (len(order_full), len(order_cur), len(order_new),
            len(edges_full), len(edges_cur), len(edges_new)))
    if mmd_full != mmd_cur:
        emit('WARNING: fidelity mismatch; diff (full vs cur):')
        for ln in sorted(set(mmd_full.splitlines())
                         - set(mmd_cur.splitlines()))[:20]:
            emit('  full-only: ' + ln)
        for ln in sorted(set(mmd_cur.splitlines())
                         - set(mmd_full.splitlines()))[:20]:
            emit('  cur-only:  ' + ln)

    # 6. graph diff cur vs new
    emit('')
    emit('=== graph diff (current rule -> suppression rule) ===')
    lc_ = set(mmd_cur.splitlines())
    ln_ = set(mmd_new.splitlines())
    lost = sorted(lc_ - ln_)
    gained = sorted(ln_ - lc_)
    emit('lines lost: %d, lines gained: %d' % (len(lost), len(gained)))
    for ln in lost:
        emit(('  EDGE LOST: ' if '-->' in ln else '  NODE LOST: ') + ln)
    for ln in gained:
        emit(('  EDGE GAINED: ' if '-->' in ln else '  NODE GAINED: ') + ln)

    # 7. per-line attribution
    emit('')
    emit('=== per-line attribution (build parser) ===')
    ETY = set(BP.ETY_TEMPLATES)
    REL = (set(BP.SHAPE_A_SINGLE) | set(BP.SHAPE_A_MULTI)
           | set(BP.SHAPE_B))

    def ekey(e):
        # (child_lang, child_word, child_id, plang, pw, parent_id, rel)
        return (e[0], e[1], e[2], e[3], e[4], e[5], e[6])

    # group lines by word
    by_word = defaultdict(list)
    for obj in kept:
        lc = obj.get('lang_code') or ''
        cw = BP.clean_term(obj.get('word') or '')
        cw, _ = BP.norm_node_word(cw)
        by_word[(lc, cw)].append(obj)

    total_lost = 0
    for (lc, cw), objs in sorted(by_word.items()):
        cur_keys = set()
        new_keys = set()
        producers = defaultdict(list)  # lost key -> [(pos, template)]
        line_info = []
        for obj in objs:
            ts_ = obj.get('etymology_templates') or []
            if not isinstance(ts_, list):
                ts_ = []
            tl = [t for t in ts_ if isinstance(t, dict)]
            ety_ts = [t for t in tl if tname(t) in ETY]
            rel_ts = [t for t in tl if tname(t) in REL]
            if not ety_ts and not rel_ts:
                continue
            full = BP.extract_entry(obj)[1]
            if ety_ts:
                syn = {'lang_code': obj.get('lang_code'),
                       'word': obj.get('word'),
                       'etymology_templates': ety_ts}
                ety = BP.extract_entry(syn)[1]
            else:
                ety = []
            c_full = Counter(ekey(e) for e in full)
            c_ety = Counter(ekey(e) for e in ety)
            rel_counts = c_full - c_ety
            for k in c_full:
                cur_keys.add(k)
            if ety_ts:
                for k in c_ety:
                    new_keys.add(k)
            else:
                for k in c_full:
                    new_keys.add(k)
            if ety_ts and rel_ts:
                # per-template attribution
                ety_parents = sorted({(e[3], e[4]) for e in ety})
                rel_desc = []
                for t in rel_ts:
                    syn2 = {'lang_code': obj.get('lang_code'),
                            'word': obj.get('word'),
                            'etymology_templates': ety_ts + [t]}
                    e2 = BP.extract_entry(syn2)[1]
                    c2 = Counter(ekey(e) for e in e2) - c_ety
                    for k in c2:
                        rel_desc.append((tname(t), k))
                        producers[k].append((obj.get('pos') or '',
                                             tname(t)))
                line_info.append({
                    'pos': obj.get('pos') or '',
                    'ety_parents': ety_parents,
                    'rel': rel_desc,
                })
        loss = cur_keys - new_keys
        if not loss:
            continue
        total_lost += len(loss)
        emit('')
        emit('WORD %s/%s — %d edge(s) lost:' % (cw, lc, len(loss)))
        for k in sorted(loss):
            _cl, _cw, child_id, pl, pw, parent_id, rel = k
            star = '*' if pl.endswith('-pro') else ''
            prods = producers.get(k) or [('?', '?')]
            emit('  - %s%s/%s [%s] rel=%s child_id=%r parent_id=%r'
                 % (star, pw, pl, parent_id or '', rel, child_id,
                    parent_id))
            for pos, tn in sorted(set(prods)):
                emit('      from template %r on %s/%s pos=%r'
                     % (tn, cw, lc, pos))
        for li in line_info:
            emit('  line pos=%r: ety tree covers %s'
                 % (li['pos'], li['ety_parents']))
            by_t = defaultdict(list)
            for tn, k in li['rel']:
                by_t[tn].append((k[3], k[4], k[6]))
            for tn, pcs in sorted(by_t.items()):
                emit('    template %r points to: %s'
                     % (tn, sorted(set(pcs))))
    emit('')
    emit('total id-level edges lost across closure words: %d' % total_lost)
    emit('elapsed: %.0fs' % (time.time() - t0))
    _out.close()


if __name__ == '__main__':
    main()
