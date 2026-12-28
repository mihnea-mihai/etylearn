#!/usr/bin/env python3
"""Impact analysis: suppressing all non-ety/etymon relation templates on dump
lines where an ety/etymon template is present.

Rule under test (per dump line = one entry's etymology_templates list):
  presence-based: if any template named ety/etymon is present, only ety/etymon
                  templates are processed; all other relation templates
                  (inh/bor/der/af/com/suffix/...) are ignored.
  yield-based variant: same, but only when the ety/etymon templates actually
                  yield >= 1 edge (softer variant).

Method: stream the dump once, buffer lines grouped by (lang_code, word)
(the dump is near-perfectly grouped; measured 5 valid revisits / 1.5M lines),
and per parser (main checkout + worktree) compute:
  cur  = union of all edges the line group produces today
  new  = union under the presence-based rule
  new2 = union under the yield-based rule
  loss = cur - new   (word-level projection; within-group rescue accounted)

Read-only: never writes to input/. Results -> JSON (default
logs/ety_suppression_results.json). Logs to logs/etylearn.log per convention.
"""
import argparse
import importlib.util
import json
import logging
import os
import sys
import time
from collections import Counter

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
sys.stderr.reconfigure(encoding='utf-8', errors='replace')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

MAIN_PARSER_PATH = os.path.join(ROOT, 'etylearn.py')
DEFAULT_WT_PARSER = ('C:/Users/Mihnea/.vibe/worktrees/etylearn-aaec89500f92/'
                     'list-all-entries-for-reconstruction/etylearn.py')

LOST_SET_CAP = 2000000
log = logging.getLogger('ety-suppression')


def setup_logging():
    os.makedirs('logs', exist_ok=True)
    fmt = logging.Formatter('%(asctime)s %(levelname)s %(message)s')
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fh = logging.FileHandler('logs/etylearn.log', encoding='utf-8')
    fh.setFormatter(fmt)
    root.addHandler(fh)
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(fmt)
    root.addHandler(ch)


def load_parser(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tname(t):
    # must match the parsers exactly: lower().rstrip('+').strip()
    return (t.get('name') or '').lower().rstrip('+').strip()


def ekey(e):
    # edge identity for multiset diffs: (child_id, plang, pw, parent_id, rel)
    return (e[2], e[3], e[4], e[5], e[6])


def loose(e):
    return (e[3], e[4])


def strict(e):
    return (e[3], e[4], e[6])


class Ctx:
    """Per-parser state."""

    def __init__(self, label, mod):
        self.label = label
        self.P = mod
        self.ETY = set(mod.ETY_TEMPLATES)
        self.REL = (set(mod.SHAPE_A_SINGLE) | set(mod.SHAPE_A_MULTI)
                    | set(mod.SHAPE_B))
        self.st = {
            'lines_with_ety': 0, 'lines_with_rel': 0, 'lines_with_both': 0,
            'affected_lines': 0,
            'rel_edges_on_affected': 0, 'ety_edges_on_affected': 0,
            'line_loss_loose_sum': 0, 'line_loss_strict_sum': 0,
            'lines_with_line_loss_loose': 0,
            'affected_ety_empty': 0, 'affected_ety_empty_rel_edges': 0,
            'ety_only_info_sum': 0, 'lines_with_ety_only_info': 0,
            'section_same': 0, 'section_diff': 0,
            'groups_with_edges': 0, 'groups_with_ety': 0,
            'groups_with_affected': 0, 'groups_with_loss': 0,
            'groups_with_loss_yieldbased': 0,
            'lost_loose_events': 0, 'lost_strict_events': 0,
            'lost_loose_events_yieldbased': 0,
            'lost_strict_events_yieldbased': 0,
            'lost_loose_overflow': 0, 'lost_strict_overflow': 0,
            'attr_unknown': 0, 'extract_errors': 0,
        }
        self.lost_loose_set = set()
        self.lost_strict_set = set()
        self.lost_by_template = Counter()
        self.lost_by_rel = Counter()
        self.lost_by_childlang = Counter()
        self.affected_rel_template_presence = Counter()
        self.ety_template_names = Counter()
        self.examples = []
        self.example_lang_count = Counter()
        self.examples_yield = []
        self.example_yield_lang_count = Counter()
        self.crosscheck = []


def new_gb():
    return {
        'cur_loose': set(), 'cur_strict': set(),
        'new_loose': set(), 'new_strict': set(),
        'new2_loose': set(), 'new2_strict': set(),
        'ety_loose_union': set(),
        'attr': [],  # (tname, loose_key, strict_key, child_id, rel)
        'has_ety': False,
        'affected_lines': 0,
    }


def finalize_group(key, gbs, ctxs, g, args):
    for ctx in ctxs:
        gb = gbs[ctx.label]
        st = ctx.st
        if gb['cur_strict']:
            st['groups_with_edges'] += 1
        if gb['has_ety']:
            st['groups_with_ety'] += 1
        if gb['affected_lines']:
            st['groups_with_affected'] += 1
        loss_loose = gb['cur_loose'] - gb['new_loose']
        loss_strict = gb['cur_strict'] - gb['new_strict']
        loss2_loose = gb['cur_loose'] - gb['new2_loose']
        loss2_strict = gb['cur_strict'] - gb['new2_strict']
        if loss_loose or loss_strict:
            st['groups_with_loss'] += 1
        if loss2_loose or loss2_strict:
            st['groups_with_loss_yieldbased'] += 1
        st['lost_loose_events'] += len(loss_loose)
        st['lost_strict_events'] += len(loss_strict)
        st['lost_loose_events_yieldbased'] += len(loss2_loose)
        st['lost_strict_events_yieldbased'] += len(loss2_strict)
        for k in loss_loose:
            if len(ctx.lost_loose_set) < LOST_SET_CAP:
                ctx.lost_loose_set.add((key[0], key[1], k[0], k[1]))
            else:
                st['lost_loose_overflow'] += 1
        for k in loss_strict:
            if len(ctx.lost_strict_set) < LOST_SET_CAP:
                ctx.lost_strict_set.add((key[0], key[1], k[0], k[1], k[2]))
            else:
                st['lost_strict_overflow'] += 1
        # attribution: which rel templates produced the lost edges
        if loss_strict:
            prod = {}
            for (tn, _lk, sk, _cid, _rel) in gb['attr']:
                if sk in loss_strict:
                    prod.setdefault(sk, set()).add(tn)
            for sk, tns in prod.items():
                for tn in tns:
                    ctx.lost_by_template[tn] += 1
                ctx.lost_by_rel[sk[2]] += 1
                ctx.lost_by_childlang[key[0]] += 1
            st['attr_unknown'] += len(loss_strict) - len(prod)
        # examples (capped, max 10 per child lang)
        if loss_strict and len(ctx.examples) < args.examples \
                and ctx.example_lang_count[key[0]] < 10:
            templates = sorted({tn for (tn, _lk, sk, _cid, _rel) in gb['attr']
                                if sk in loss_strict})
            ctx.examples.append({
                'child_lang': key[0], 'child_word': key[1],
                'n_lost': len(loss_strict),
                'lost': sorted([list(k) for k in loss_strict])[:20],
                'ety_parents_present': sorted(
                    [list(k) for k in gb['ety_loose_union']])[:20],
                'templates': templates,
                'affected_lines_in_group': gb['affected_lines'],
            })
            ctx.example_lang_count[key[0]] += 1
        # yield-based examples (rule fires only when ety yields >=1 edge)
        if loss2_strict and len(ctx.examples_yield) < args.examples \
                and ctx.example_yield_lang_count[key[0]] < 10:
            templates = sorted({tn for (tn, _lk, sk, _cid, _rel) in gb['attr']
                                if sk in loss2_strict})
            ctx.examples_yield.append({
                'child_lang': key[0], 'child_word': key[1],
                'n_lost': len(loss2_strict),
                'lost': sorted([list(k) for k in loss2_strict])[:20],
                'ety_parents_present': sorted(
                    [list(k) for k in gb['ety_loose_union']])[:20],
                'templates': templates,
                'affected_lines_in_group': gb['affected_lines'],
            })
            ctx.example_yield_lang_count[key[0]] += 1
        # crosscheck sample vs the built db (capped)
        if gb['cur_strict'] and len(ctx.crosscheck) < args.crosscheck_sample:
            ctx.crosscheck.append({
                'child_lang': key[0], 'child_word': key[1],
                'has_ety': gb['has_ety'],
                'affected_lines': gb['affected_lines'],
                'cur_strict': sorted([list(k) for k in gb['cur_strict']]),
                'new_strict': sorted([list(k) for k in gb['new_strict']]),
                'new2_strict': sorted([list(k) for k in gb['new2_strict']]),
            })
    # revisit detection (only ety-bearing groups are tracked)
    if any(gbs[c.label]['has_ety'] for c in ctxs):
        if key in g['ety_seen']:
            g['revisits'] += 1
            if g['revisits'] <= 20:
                log.info('revisit of ety child %r', (key,))
        else:
            g['ety_seen'].add(key)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dump', default='input/data.jsonl')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--out', default='logs/ety_suppression_results.json')
    ap.add_argument('--examples', type=int, default=150)
    ap.add_argument('--crosscheck-sample', type=int, default=150)
    ap.add_argument('--wt-parser', default=DEFAULT_WT_PARSER)
    args = ap.parse_args()
    setup_logging()
    t0 = time.time()

    ctxs = [Ctx('main', load_parser('etylearn_main', MAIN_PARSER_PATH))]
    if args.wt_parser and os.path.exists(args.wt_parser):
        ctxs.append(Ctx('worktree', load_parser('etylearn_wt', args.wt_parser)))
    else:
        log.warning('worktree parser not found at %s; main only',
                    args.wt_parser)
    if len(ctxs) > 1 and (ctxs[0].ETY != ctxs[1].ETY
                          or ctxs[0].REL != ctxs[1].REL):
        log.warning('ETY/REL template key sets differ between parsers')

    g = {'lines': 0, 'json_errors': 0, 'redirect_lines': 0,
         'lines_with_templates': 0, 'revisits': 0, 'ety_seen': set(),
         'groups': 0}
    cur_key = None
    gbs = {c.label: new_gb() for c in ctxs}
    log.info('starting scan of %s (limit=%s, parsers=%s)',
             args.dump, args.limit or 'none', [c.label for c in ctxs])

    with open(args.dump, 'r', encoding='utf-8') as f:
        for line in f:
            g['lines'] += 1
            if args.limit and g['lines'] > args.limit:
                break
            if g['lines'] % 1000000 == 0:
                el = time.time() - t0
                log.info('progress: %d lines (%.0f l/s) groups=%d revisits=%d '
                         'affected(main)=%d lost_strict_events(main)=%d',
                         g['lines'], g['lines'] / el, g['groups'],
                         g['revisits'], ctxs[0].st['affected_lines'],
                         ctxs[0].st['lost_strict_events'])
            try:
                obj = json.loads(line)
            except Exception:
                g['json_errors'] += 1
                continue
            lang = (obj.get('lang_code') or '').strip()
            word = (obj.get('word') or '').strip()
            if not lang or not word:
                g['redirect_lines'] += 1
                continue
            key = (lang, word)
            if key != cur_key:
                if cur_key is not None:
                    finalize_group(cur_key, gbs, ctxs, g, args)
                    g['groups'] += 1
                cur_key = key
                gbs = {c.label: new_gb() for c in ctxs}
            templates = obj.get('etymology_templates') or []
            if not isinstance(templates, list):
                templates = []
            tlist = [t for t in templates if isinstance(t, dict)]
            if tlist:
                g['lines_with_templates'] += 1
            for ctx in ctxs:
                P = ctx.P
                st = ctx.st
                gb = gbs[ctx.label]
                ety_ts = [t for t in tlist if tname(t) in ctx.ETY]
                rel_ts = [t for t in tlist if tname(t) in ctx.REL]
                has_ety = bool(ety_ts)
                has_rel = bool(rel_ts)
                if has_ety:
                    st['lines_with_ety'] += 1
                    for t in ety_ts:
                        ctx.ety_template_names[tname(t)] += 1
                if has_rel:
                    st['lines_with_rel'] += 1
                if has_ety and has_rel:
                    st['lines_with_both'] += 1
                if not (has_ety or has_rel):
                    continue
                try:
                    full = P.extract_entry(obj)[1]
                    if has_ety:
                        syn = {'lang_code': obj.get('lang_code'),
                               'word': obj.get('word'),
                               'etymology_templates': ety_ts}
                        ety = P.extract_entry(syn)[1]
                    else:
                        ety = []
                except Exception:
                    st['extract_errors'] += 1
                    continue
                c_full = Counter(ekey(e) for e in full)
                c_ety = Counter(ekey(e) for e in ety)
                c_rel = c_full - c_ety
                rel_list = list(c_rel.elements())  # ekeys, not edges
                full_loose = {loose(e) for e in full}
                full_strict = {strict(e) for e in full}
                ety_loose = {loose(e) for e in ety}
                ety_strict = {strict(e) for e in ety}
                # ekey = (child_id, plang, pw, parent_id, rel)
                rel_loose = {(k[1], k[2]) for k in c_rel}
                rel_strict = {(k[1], k[2], k[4]) for k in c_rel}
                gb['cur_loose'] |= full_loose
                gb['cur_strict'] |= full_strict
                gb['has_ety'] = gb['has_ety'] or has_ety
                if has_ety:
                    # presence-based rule: only ety edges survive on this line
                    gb['new_loose'] |= ety_loose
                    gb['new_strict'] |= ety_strict
                    gb['ety_loose_union'] |= ety_loose
                    if ety:
                        gb['new2_loose'] |= ety_loose
                        gb['new2_strict'] |= ety_strict
                    else:
                        gb['new2_loose'] |= full_loose
                        gb['new2_strict'] |= full_strict
                else:
                    gb['new_loose'] |= full_loose
                    gb['new_strict'] |= full_strict
                    gb['new2_loose'] |= full_loose
                    gb['new2_strict'] |= full_strict
                if has_ety and has_rel:
                    st['affected_lines'] += 1
                    gb['affected_lines'] += 1
                    for t in rel_ts:
                        ctx.affected_rel_template_presence[tname(t)] += 1
                    st['rel_edges_on_affected'] += len(rel_list)
                    st['ety_edges_on_affected'] += len(ety)
                    ll = rel_loose - ety_loose
                    ls = rel_strict - ety_strict
                    st['line_loss_loose_sum'] += len(ll)
                    st['line_loss_strict_sum'] += len(ls)
                    if ll:
                        st['lines_with_line_loss_loose'] += 1
                    if not ety:
                        st['affected_ety_empty'] += 1
                        st['affected_ety_empty_rel_edges'] += len(rel_list)
                    rev = ety_loose - rel_loose
                    st['ety_only_info_sum'] += len(rev)
                    if rev:
                        st['lines_with_ety_only_info'] += 1
                    if ctx.label == 'main':
                        ety_cids = {e[2] for e in ety}
                        for k in c_rel:
                            if (k[1], k[2], k[4]) in ls:
                                if k[0] in ety_cids:
                                    st['section_same'] += 1
                                else:
                                    st['section_diff'] += 1
                    # per-template edges for attribution
                    for t in rel_ts:
                        try:
                            syn2 = {'lang_code': obj.get('lang_code'),
                                    'word': obj.get('word'),
                                    'etymology_templates': ety_ts + [t]}
                            e2 = P.extract_entry(syn2)[1]
                        except Exception:
                            st['extract_errors'] += 1
                            continue
                        c2 = Counter(ekey(e) for e in e2) - c_ety
                        for k in c2.elements():
                            # k = (child_id, plang, pw, parent_id, rel)
                            gb['attr'].append(
                                (tname(t), (k[1], k[2]), (k[1], k[2], k[4]),
                                 k[0], k[4]))
    if cur_key is not None:
        finalize_group(cur_key, gbs, ctxs, g, args)
        g['groups'] += 1

    elapsed = time.time() - t0
    results = {
        'meta': {
            'dump': os.path.abspath(args.dump),
            'limit': args.limit,
            'lines_scanned': g['lines'],
            'elapsed_sec': round(elapsed, 1),
            'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
            'main_parser': MAIN_PARSER_PATH,
            'wt_parser': args.wt_parser if len(ctxs) > 1 else None,
            'rule_presence_based': ('if any ety/etymon template is present in '
                                    'a line, only ety/etymon templates are '
                                    'processed'),
            'rule_yield_based': ('same, but only when ety/etymon templates '
                                 'yield >= 1 edge'),
            'grouping_note': ('dump grouped by (lang_code, word); ety-child '
                              'revisits detected: %d' % g['revisits']),
            'edge_keys': ('loose=(parent_lang,parent_word); '
                          'strict=(parent_lang,parent_word,rel); child keyed '
                          'by raw (lang_code, word)'),
        },
        'global': {k: v for k, v in g.items() if k != 'ety_seen'},
        'parsers': {},
    }
    for ctx in ctxs:
        st = dict(ctx.st)
        st['lost_loose_distinct'] = len(ctx.lost_loose_set)
        st['lost_strict_distinct'] = len(ctx.lost_strict_set)
        results['parsers'][ctx.label] = {
            'stats': st,
            'lost_by_template': ctx.lost_by_template.most_common(40),
            'lost_by_rel': ctx.lost_by_rel.most_common(40),
            'lost_by_childlang': ctx.lost_by_childlang.most_common(30),
            'affected_rel_template_presence':
                ctx.affected_rel_template_presence.most_common(40),
            'ety_template_names': ctx.ety_template_names.most_common(10),
            'examples': ctx.examples,
            'examples_yield': ctx.examples_yield,
            'crosscheck_sample': ctx.crosscheck,
        }
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=1)
    log.info('done in %.1fs; results -> %s', elapsed, args.out)
    for ctx in ctxs:
        st = results['parsers'][ctx.label]['stats']
        log.info('[%s] affected_lines=%d groups_with_loss=%d '
                 'lost_strict_events=%d lost_strict_distinct=%d '
                 'lost_loose_distinct=%d yieldbased_lost_strict=%d',
                 ctx.label, st['affected_lines'], st['groups_with_loss'],
                 st['lost_strict_events'], st['lost_strict_distinct'],
                 st['lost_loose_distinct'],
                 st['lost_strict_events_yieldbased'])


if __name__ == '__main__':
    main()
