#!/usr/bin/env python3
"""make_pruned.py - write input/data.pruned.jsonl: the full dump with fields pruned to a JSONC sketch.

Streams input/data.jsonl and writes input/data.pruned.jsonl keeping EVERY
line (all entries, including redirect lines and non-English translations -
unlike the lite schema / make_lite.py, no records are filtered out) but
trimming each object to only the fields shown in the JSONC sketch
specs/dump-lite.schema.jsonc, recursively.

The keep-set is read dynamically from the sketch at runtime - no field name
is hardcoded here - so editing the sketch (or regenerating it with
make_jsonc.py after a schema change) changes what gets kept.

Sketch conventions relied on (all emitted by make_jsonc.py and documented in
the sketch header):
- // line comments; leaf values are "" placeholders (consts shown as-is)
- arrays show one example item: [""] for string items, [["", ""]] for pairs,
  [{...}] for object items
- open maps (template args) render as an inline { "1": "", "t": "" } object
  whose line comment contains "open map"   -> the value is kept whole
- recursive nodes render as [ {} ]          -> items are pruned with the
  enclosing object's shape ("same node structure as this object")
- any other object is closed: only its shown keys are kept, recursively;
  the input line's key order is preserved and values are never modified

Usage:
    python make_pruned.py [--dump input/data.jsonl]
                          [--out input/data.pruned.jsonl]
                          [--jsonc specs/dump-lite.schema.jsonc]
                          [--limit N]

--limit N processes only the first N lines (for tests).  The output is
written to a temporary file next to --out and renamed into place when the
run finishes, so an interrupted run never leaves a partial file behind.

Logs to logs/etylearn.log per project convention.
"""
import argparse
import json
import logging
import os
import re
import sys
import time

import logsetup

DEFAULT_DUMP = os.path.join('input', 'data.jsonl')
DEFAULT_OUT = os.path.join('input', 'data.pruned.jsonl')
DEFAULT_JSONC = os.path.join('specs', 'dump-lite.schema.jsonc')

# Sentinel skeleton value marking an open map (template args): the data
# value is kept whole.  The inline { "1": "", "t": "" } sketch object is
# replaced with this string before json.loads so the marker stays
# unambiguous (a parsed dict would look like a closed object with the
# example keys "1"/"t").
OPEN_MAP = '@@open-map@@'


def split_comment(line):
    """Split a JSONC line into (code, comment) at the first // outside strings."""
    in_str = esc = False
    for i, ch in enumerate(line):
        if esc:
            esc = False
        elif in_str and ch == '\\':
            esc = True
        elif ch == '"':
            in_str = not in_str
        elif ch == '/' and not in_str and line[i + 1:i + 2] == '/':
            return line[:i], line[i + 2:]
    return line, ''


def _walk_markers(node, path, opens, recs):
    """Collect paths of OPEN_MAP sentinels and recursive [ {} ] markers."""
    if isinstance(node, str):
        if node == OPEN_MAP:
            opens.append(path)
    elif isinstance(node, dict):
        for k, v in node.items():
            _walk_markers(v, '%s.%s' % (path, k), opens, recs)
    elif isinstance(node, list):
        if len(node) == 1 and isinstance(node[0], dict) and not node[0]:
            recs.append(path)
        else:
            for i, item in enumerate(node):
                _walk_markers(item, '%s[%d]' % (path, i), opens, recs)


def load_skeleton(jsonc_path, log):
    """Parse the JSONC sketch into a pruning skeleton (see module docstring).

    Open-map objects are replaced by the OPEN_MAP sentinel; recursive nodes
    stay as [ {} ] and are recognized structurally by prune().  Raises
    ValueError when the sketch deviates from the documented conventions.
    """
    code_lines = []
    n_open_comments = n_rec_comments = 0
    with open(jsonc_path, encoding='utf-8-sig') as f:
        for n, raw in enumerate(f, 1):
            code, comment = split_comment(raw.rstrip('\r\n'))
            if not code.strip():
                continue  # full-line comment
            if 'open map' in comment:
                n_open_comments += 1
                code, count = re.subn(r':\s*\{[^{}]*\}',
                                      ': ' + json.dumps(OPEN_MAP),
                                      code, count=1)
                if count != 1:
                    raise ValueError(
                        '%s:%d: "open map" comment without an inline object; '
                        'sketch conventions changed?\n  %s'
                        % (jsonc_path, n, raw.rstrip()))
            if 'recursive' in comment:
                n_rec_comments += 1
            code_lines.append(code)
    try:
        skeleton = json.loads('\n'.join(code_lines))
    except json.JSONDecodeError as exc:
        raise ValueError('%s: cannot parse sketch after stripping comments '
                         '(conventions changed?): %s' % (jsonc_path, exc))
    if not isinstance(skeleton, dict):
        raise ValueError('%s: root sketch is not an object' % jsonc_path)
    opens, recs = [], []
    _walk_markers(skeleton, 'root', opens, recs)
    if len(opens) != n_open_comments:
        raise ValueError('%s: %d "open map" comments but %d open-map objects '
                         'parsed; sketch conventions changed?'
                         % (jsonc_path, n_open_comments, len(opens)))
    if len(recs) != n_rec_comments:
        log.warning('%s: %d "recursive" comments but %d [ {} ] markers parsed',
                    jsonc_path, n_rec_comments, len(recs))
    log.info('sketch %s: %d root fields (%s)', jsonc_path, len(skeleton),
             ', '.join(skeleton))
    log.info('sketch markers: %d open map(s) at %s; %d recursive node(s) at %s',
             len(opens), ', '.join(opens) or '-', len(recs),
             ', '.join(recs) or '-')
    return skeleton


def prune(node, data, enclosing=None):
    """Return data trimmed to the fields shown at skeleton node.

    node      - skeleton node: dict (closed object), single-item list
                (array example item), or a scalar placeholder/const/OPEN_MAP
                sentinel (value kept whole)
    data      - value from the dump line
    enclosing - skeleton of the enclosing object; used by recursive [ {} ]
                markers, whose items share the enclosing object's shape
    """
    if isinstance(node, str):
        # scalar placeholder, const, or OPEN_MAP sentinel: keep value whole
        return data
    if isinstance(node, dict):
        if not isinstance(data, dict):
            return data
        return {k: prune(node[k], v, node)
                for k, v in data.items() if k in node}
    # list: the single example item describes the array elements
    if not isinstance(data, list) or len(node) != 1:
        return data
    item = node[0]
    if not isinstance(item, dict):
        # string or pair example item: nothing inside to prune
        return data
    if item:
        shape = item
    else:
        # [ {} ] recursive marker: same shape as the enclosing object
        shape = enclosing
        if shape is None:
            return data
    return [prune(shape, el, shape) if isinstance(el, dict) else el
            for el in data]


def prune_dump(dump_path, out_path, skeleton, limit, log):
    """Stream dump_path, write pruned lines to out_path via a temp file.

    Returns a stats dict.
    """
    stats = {'in': 0, 'out': 0, 'blank': 0, 'invalid': 0,
             'non_object': 0, 'emptied': 0}
    out_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(out_dir, exist_ok=True)
    tmp_path = os.path.join(
        out_dir, '.%s.tmp-%d' % (os.path.basename(out_path), os.getpid()))
    t0 = time.time()
    try:
        with open(dump_path, 'r', encoding='utf-8') as fin, \
                open(tmp_path, 'w', encoding='utf-8', newline='\n') as fout:
            for line in fin:
                if limit and stats['in'] >= limit:
                    break
                stats['in'] += 1
                if stats['in'] % 1000000 == 0:
                    dt = time.time() - t0
                    log.info('... %d lines, %.1fs (%.0f lines/s)',
                             stats['in'], dt, stats['in'] / dt)
                line = line.strip()
                if not line:
                    stats['blank'] += 1
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    stats['invalid'] += 1
                    log.warning('line %d: invalid JSON, passed through '
                                'unchanged', stats['in'])
                    fout.write(line + '\n')
                    stats['out'] += 1
                    continue
                if not isinstance(obj, dict):
                    stats['non_object'] += 1
                    fout.write(json.dumps(obj, ensure_ascii=False) + '\n')
                    stats['out'] += 1
                    continue
                pruned = prune(skeleton, obj)
                if not pruned:
                    stats['emptied'] += 1
                fout.write(json.dumps(pruned, ensure_ascii=False) + '\n')
                stats['out'] += 1
        os.replace(tmp_path, out_path)
    except BaseException:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise
    stats['seconds'] = time.time() - t0
    return stats


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dump', default=DEFAULT_DUMP,
                    help='source dump (default: %(default)s)')
    ap.add_argument('--out', default=DEFAULT_OUT,
                    help='pruned output (default: %(default)s)')
    ap.add_argument('--jsonc', default=DEFAULT_JSONC,
                    help='JSONC sketch to take the kept fields from '
                         '(default: %(default)s)')
    ap.add_argument('--limit', type=int, default=0,
                    help='process only the first N dump lines (for tests)')
    args = ap.parse_args()

    for stream in (sys.stdout, sys.stderr):  # log lines may contain non-ASCII
        try:
            stream.reconfigure(encoding='utf-8')
        except Exception:
            pass
    logsetup.setup_logging()
    log = logging.getLogger('make_pruned')

    if os.path.abspath(args.dump) == os.path.abspath(args.out):
        ap.error('--out must not overwrite --dump')
    try:
        skeleton = load_skeleton(args.jsonc, log)
    except ValueError as exc:
        log.error('%s', exc)
        sys.exit(1)
    log.info('pruning %s -> %s (limit %s)',
             args.dump, args.out, args.limit or 'none')
    stats = prune_dump(args.dump, args.out, skeleton, args.limit, log)

    dt = stats['seconds']
    size_mb = os.path.getsize(args.out) / (1024 * 1024)
    print('scanned : %d lines in %.1fs (%.0f lines/s)'
          % (stats['in'], dt, stats['in'] / dt if dt else 0))
    print('wrote   : %d lines -> %s (%.1f MB)'
          % (stats['out'], args.out, size_mb))
    if stats['blank'] or stats['invalid'] or stats['non_object'] \
            or stats['emptied']:
        print('notes   : %d blank, %d invalid-JSON, %d non-object, '
              '%d pruned to {}'
              % (stats['blank'], stats['invalid'], stats['non_object'],
                 stats['emptied']))
    log.info('done: %d in, %d out, %.1fs', stats['in'], stats['out'], dt)


if __name__ == '__main__':
    main()
