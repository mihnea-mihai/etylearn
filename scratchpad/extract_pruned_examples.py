#!/usr/bin/env python3
"""extract_pruned_examples.py - example entries of the pruned dump covering every schema field.

Scans input/data.pruned.jsonl and picks a minimal set of entries (full
lines) that together cover every leaf field path of the JSONC sketch
specs/dump-lite.schema.jsonc: root fields, senses[]/forms[]/translations[]/
etymology_templates[]/descendants[] subfields, linkage word fields,
redirects[], etymology_links[] pairs.  Recursive descendants subfields
count at any depth, plus one nesting marker for descendants[].descendants[].

Coverage semantics: a line covers a field path when the field is present
with a non-trivial value (non-empty string/list/dict) at that path; array
item fields count when any item has them.

The field list is derived dynamically from the JSONC sketch at runtime
(same parser as make_pruned.py), so sketch edits change what is covered.

Outputs (defaults, overridable via flags):
- pruned-examples.jsonl - the chosen entries, full lines, ascending dump order
- pruned-examples.md   - example overview, field -> example mapping with
                         occurrence counts, and a display snippet per field

Usage:
    python extract_pruned_examples.py [--dump input/data.pruned.jsonl]
        [--jsonc specs/dump-lite.schema.jsonc]
        [--out-jsonl pruned-examples.jsonl] [--out-md pruned-examples.md]
        [--candidates 100] [--limit N]

--candidates K keeps the first K candidate lines per field for the greedy
cover.  --limit N scans only the first N lines (tests; the markdown gets a
LIMITED RUN banner and uncovered fields are reported).  Exits 1 when any
field path has no covering entry.

Logs to logs/etylearn.log per project convention.
"""
import argparse
import json
import logging
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import etylearn
import logsetup
import make_pruned

DEFAULT_DUMP = os.path.join('input', 'data.pruned.jsonl')
DEFAULT_JSONC = os.path.join('specs', 'dump-lite.schema.jsonc')
DEFAULT_OUT_JSONL = 'pruned-examples.jsonl'
DEFAULT_OUT_MD = 'pruned-examples.md'


def _join(path, key):
    return path + '.' + key if path else key


def nontrivial(v):
    if isinstance(v, str):
        return v != ''
    if isinstance(v, (list, dict)):
        return len(v) > 0
    return v is not None


def enum_paths(node, path, out, enclosing_shape, enclosing_path):
    """Collect canonical field paths from the skeleton.

    Mirrors cover()'s add-points exactly.  Recursive [ {} ] nodes emit one
    nesting marker; their subfields share the enclosing canonical paths.
    """
    if isinstance(node, str):
        kind = 'open-map' if node == make_pruned.OPEN_MAP else 'leaf'
        out.append((path, kind))
        return
    if isinstance(node, dict):
        for k in node:
            enum_paths(node[k], _join(path, k), out, node, path)
        return
    item = node[0] if len(node) == 1 else None
    if isinstance(item, dict):
        if item:
            for k in item:
                enum_paths(item[k], path + '[].' + k, out, item, path + '[]')
        else:
            out.append((path + '[]', 'nesting'))
    elif isinstance(item, list):
        out.append((path + '[]', 'pair'))
    else:
        out.append((path + '[]', 'string-array'))


def cover(node, data, path, out, enclosing_shape, enclosing_path):
    """Add the canonical field paths present (non-trivial) in data to out."""
    if isinstance(node, str):
        # leaf scalar or OPEN_MAP sentinel
        if nontrivial(data):
            out.add(path)
        return
    if isinstance(node, dict):
        if not isinstance(data, dict):
            return
        for k in node:
            if k in data:
                cover(node[k], data[k], _join(path, k), out, node, path)
        return
    # list node
    if not isinstance(data, list) or not data:
        return
    item = node[0] if len(node) == 1 else None
    if isinstance(item, dict):
        if item:
            for el in data:
                if not isinstance(el, dict):
                    continue
                for k in item:
                    if k in el:
                        cover(item[k], el[k], path + '[].' + k, out,
                              item, path + '[]')
        else:
            # recursive [ {} ]: nesting marker, then recurse at any depth
            # with the enclosing shape (canonical paths stay the same)
            out.add(path + '[]')
            shape, base = enclosing_shape, enclosing_path
            if shape is None:
                return
            for el in data:
                if isinstance(el, dict):
                    cover(shape, el, base, out, shape, base)
    else:
        # string-array or pair item
        out.add(path + '[]')


def find_value(node, data, path, target, enclosing_shape, enclosing_path):
    """Return the data value at the add-point where path == target (DFS
    first match), else None.  Mirrors cover() exactly."""
    if isinstance(node, str):
        if path == target and nontrivial(data):
            return data
        return None
    if isinstance(node, dict):
        if not isinstance(data, dict):
            return None
        for k in node:
            if k in data:
                r = find_value(node[k], data[k], _join(path, k), target,
                               node, path)
                if r is not None:
                    return r
        return None
    if not isinstance(data, list) or not data:
        return None
    item = node[0] if len(node) == 1 else None
    if isinstance(item, dict):
        if item:
            for el in data:
                if not isinstance(el, dict):
                    continue
                for k in item:
                    if k in el:
                        r = find_value(item[k], el[k], path + '[].' + k,
                                       target, item, path + '[]')
                        if r is not None:
                            return r
            return None
        if path + '[]' == target:
            return data
        shape, base = enclosing_shape, enclosing_path
        if shape is None:
            return None
        for el in data:
            if isinstance(el, dict):
                r = find_value(shape, el, base, target, shape, base)
                if r is not None:
                    return r
        return None
    if path + '[]' == target:
        return data
    return None


def cap(v):
    """Trim a value for display: first 2 list items, first 4 dict keys,
    strings cut at 120 chars.  Result stays valid JSON."""
    if isinstance(v, str):
        return v if len(v) <= 120 else v[:120] + '…'
    if isinstance(v, list):
        return [cap(x) for x in v[:2]]
    if isinstance(v, dict):
        return {k: cap(x) for k, x in list(v.items())[:4]}
    return v


def scan(dump_path, skeleton, all_paths, K, limit, log):
    """One pass over the dump: per-field occurrence counts, first-K
    candidate line numbers per field, and stored (raw line, covered set)
    for every candidate line."""
    counts = {p: 0 for p in all_paths}
    cands = {p: [] for p in all_paths}
    stored = {}  # line no -> (raw line, covered set)
    n = 0
    t0 = time.time()
    with open(dump_path, encoding='utf-8') as f:
        for line in f:
            if limit and n >= limit:
                break
            n += 1
            if n % 1000000 == 0:
                dt = time.time() - t0
                log.info('... %d lines, %.1fs (%.0f lines/s)',
                         n, dt, n / dt)
            line = line.rstrip('\n')
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                log.warning('line %d: invalid JSON, skipped', n)
                continue
            if not isinstance(obj, dict):
                continue
            cov = set()
            cover(skeleton, obj, '', cov, None, '')
            if not cov:
                continue
            is_cand = False
            for p in cov:
                counts[p] += 1
                if len(cands[p]) < K:
                    cands[p].append(n)
                    is_cand = True
            if is_cand:
                stored[n] = (line, cov)
    return n, counts, cands, stored


def greedy_cover(stored, all_paths):
    """Greedy set cover over stored candidate lines.  Returns (chosen line
    numbers, uncovered paths)."""
    uncovered = set(all_paths)
    chosen = []
    remaining = dict(stored)
    while uncovered:
        best, best_cov = None, set()
        for n, (_raw, cov) in remaining.items():
            c = cov & uncovered
            if len(c) > len(best_cov):
                best, best_cov = n, c
        if best is None:
            break
        chosen.append(best)
        uncovered -= best_cov
        del remaining[best]
    return chosen, uncovered


def entry_label(obj):
    w = obj.get('word')
    if w is None:
        return '(no word; pos=%s)' % obj.get('pos', '?')
    return '%s (%s, %s)' % (w, obj.get('lang_code', '?'), obj.get('pos', '?'))


def write_outputs(out_jsonl, out_md, dump_path, jsonc_path, skeleton, paths,
                  counts, stored, chosen, uncovered, n_scanned, limit, log):
    all_paths = [p for p, _kind in paths]
    kind_of = dict(paths)
    dump_disp = dump_path.replace(os.sep, '/')
    jsonc_disp = jsonc_path.replace(os.sep, '/')
    chosen.sort()
    ex_of_line = {n: i + 1 for i, n in enumerate(chosen)}  # dump line -> example #
    objs = {n: json.loads(stored[n][0]) for n in chosen}

    # field -> first chosen example covering it
    field_ex = {}
    for p in all_paths:
        for n in chosen:
            if p in stored[n][1]:
                field_ex[p] = n
                break

    with open(out_jsonl, 'w', encoding='utf-8', newline='\n') as f:
        for n in chosen:
            f.write(stored[n][0] + '\n')

    lines = []
    a = lines.append
    a('# Pruned-dump examples covering every schema field')
    a('')
    a('Generated by `extract_pruned_examples.py` from `%s`' % dump_disp)
    a('(field paths parsed dynamically from `%s`).' % jsonc_disp)
    a('')
    if limit:
        a('> **LIMITED RUN** - only the first %d dump lines were scanned.' % limit)
        a('')
    if uncovered:
        a('> **WARNING: %d field paths have no covering entry** (see bottom).'
          % len(uncovered))
        a('')
    a('%d example entries in `%s` together cover %d of %d leaf field paths.'
      % (len(chosen), os.path.basename(out_jsonl),
         len(all_paths) - len(uncovered), len(all_paths)))
    a('Snippets are trimmed for display (first array items, long strings cut);')
    a('the full entries are in the .jsonl.  "Dump line" is the 1-based line')
    a('number in %s.' % dump_disp)
    a('')
    a('## Examples')
    a('')
    a('| # | Dump line | Entry | Fields covered |')
    a('|---|-----------|-------|----------------|')
    for n in chosen:
        a('| %d | %d | %s | %d |'
          % (ex_of_line[n], n, entry_label(objs[n]), len(stored[n][1])))
    a('')
    a('## Field coverage')
    a('')
    a('| Field path | Kind | Lines with field | Example | Dump line |')
    a('|---|---|---|---|---|')
    for p in all_paths:
        n = field_ex.get(p)
        if n is None:
            a('| `%s` | %s | %d | **NONE** | - |'
              % (p, kind_of[p], counts[p]))
        else:
            a('| `%s` | %s | %d | %d | %d |'
              % (p, kind_of[p], counts[p], ex_of_line[n], n))
    a('')
    a('## Snippets')
    a('')
    for p in all_paths:
        n = field_ex.get(p)
        a('### `%s`' % p)
        a('')
        if n is None:
            a('No entry in the scanned dump carries this field '
              '(%d lines scanned).' % n_scanned)
            a('')
            continue
        a('Example %d · dump line %d · present in %d lines · *%s*'
          % (ex_of_line[n], n, counts[p], entry_label(objs[n])))
        a('')
        value = find_value(skeleton, objs[n], '', p, None, '')
        if value is None:
            log.error('snippet lookup failed for %s on line %d', p, n)
            a('_(snippet lookup failed)_')
            a('')
            continue
        key = p.split('.')[-1]
        if key.endswith('[]'):
            key = key[:-2]
        a('```json')
        a(json.dumps({key: cap(value)}, ensure_ascii=False, indent=2))
        a('```')
        a('')
    if uncovered:
        a('## Uncovered field paths')
        a('')
        for p in sorted(uncovered):
            a('- `%s` (%s) - 0 occurrences in %d scanned lines'
              % (p, kind_of[p], n_scanned))
        a('')
    with open(out_md, 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(lines))


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dump', default=DEFAULT_DUMP,
                    help='pruned dump to scan (default: %(default)s)')
    ap.add_argument('--jsonc', default=DEFAULT_JSONC,
                    help='JSONC sketch to take the field paths from '
                         '(default: %(default)s)')
    ap.add_argument('--out-jsonl', default=DEFAULT_OUT_JSONL,
                    help='output examples file (default: %(default)s)')
    ap.add_argument('--out-md', default=DEFAULT_OUT_MD,
                    help='output markdown report (default: %(default)s)')
    ap.add_argument('--candidates', type=int, default=100,
                    help='first K candidate lines kept per field '
                         '(default: %(default)s)')
    ap.add_argument('--limit', type=int, default=0,
                    help='scan only the first N dump lines (for tests)')
    args = ap.parse_args()

    for stream in (sys.stdout, sys.stderr):  # log lines may contain non-ASCII
        try:
            stream.reconfigure(encoding='utf-8')
        except Exception:
            pass
    logsetup.setup_logging()
    log = logging.getLogger('extract_pruned_examples')

    skeleton = make_pruned.load_skeleton(args.jsonc, log)
    paths = []
    enum_paths(skeleton, '', paths, None, '')
    all_paths = [p for p, _kind in paths]
    log.info('%d canonical field paths from %s', len(all_paths), args.jsonc)

    t0 = time.time()
    n_scanned, counts, _cands, stored = scan(
        args.dump, skeleton, all_paths, args.candidates,
        args.limit, log)
    log.info('scanned %d lines in %.1fs; %d candidate lines stored',
             n_scanned, time.time() - t0, len(stored))

    chosen, uncovered = greedy_cover(stored, all_paths)
    log.info('greedy cover: %d examples, %d uncovered paths',
             len(chosen), len(uncovered))

    write_outputs(args.out_jsonl, args.out_md, args.dump, args.jsonc,
                  skeleton, paths, counts, stored, chosen, uncovered,
                  n_scanned, args.limit, log)

    print('scanned  : %d lines%s' % (n_scanned,
                                     ' (LIMITED to %d)' % args.limit if args.limit else ''))
    print('examples : %d -> %s' % (len(chosen), args.out_jsonl))
    print('report   : %s' % args.out_md)
    print('coverage : %d/%d field paths' % (len(all_paths) - len(uncovered),
                                            len(all_paths)))
    if uncovered:
        print('UNCOVERED: %s' % ', '.join(sorted(uncovered)))
        log.error('uncovered field paths: %s', sorted(uncovered))
        sys.exit(1)
    log.info('done: %d examples cover all %d field paths',
             len(chosen), len(all_paths))


if __name__ == '__main__':
    main()
