#!/usr/bin/env python3
"""make_pruned.py - write input/data.pruned.jsonl: the full dump with fields pruned to a JSONC sketch.

Streams input/data.jsonl and writes input/data.pruned.jsonl keeping EVERY
line (all entries, including redirect lines and non-English translations)
but trimming each object to only the fields shown in the JSONC sketch
specs/dump-lite.schema.jsonc, recursively.

The keep-set is read dynamically from the sketch at runtime - no field name
is hardcoded here - so editing the sketch changes what gets kept.

Sketch conventions relied on (documented in the sketch header):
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
    python make_pruned.py

Paths and limits are constants below.  The output is written to a temporary
file next to OUT_PATH and renamed into place when the run finishes, so an
interrupted run never leaves a partial file behind.

Logs to logs/etylearn.log per project convention.
"""
import json
import logging
import os
import sys
import time

import logsetup
from utils.jsonc_tools import load_skeleton

# --- Configuration -----------------------------------------------------------
DUMP_PATH = os.path.join('input', 'data.jsonl')
OUT_PATH = os.path.join('input', 'data.pruned.jsonl')
JSONC_PATH = os.path.join('specs', 'dump-lite.schema.jsonc')
LIMIT = 0  # process only the first N lines (0 = all); for tests only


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
    for stream in (sys.stdout, sys.stderr):  # log lines may contain non-ASCII
        try:
            stream.reconfigure(encoding='utf-8')
        except Exception:
            pass
    logsetup.setup_logging()
    log = logging.getLogger('make_pruned')

    if os.path.abspath(DUMP_PATH) == os.path.abspath(OUT_PATH):
        log.error('OUT_PATH must not overwrite DUMP_PATH')
        sys.exit(1)
    try:
        skeleton = load_skeleton(JSONC_PATH, log)
    except ValueError as exc:
        log.error('%s', exc)
        sys.exit(1)
    log.info('pruning %s -> %s (limit %s)',
             DUMP_PATH, OUT_PATH, LIMIT or 'none')
    stats = prune_dump(DUMP_PATH, OUT_PATH, skeleton, LIMIT, log)

    dt = stats['seconds']
    size_mb = os.path.getsize(OUT_PATH) / (1024 * 1024)
    print('scanned : %d lines in %.1fs (%.0f lines/s)'
          % (stats['in'], dt, stats['in'] / dt if dt else 0))
    print('wrote   : %d lines -> %s (%.1f MB)'
          % (stats['out'], OUT_PATH, size_mb))
    if stats['blank'] or stats['invalid'] or stats['non_object'] \
            or stats['emptied']:
        print('notes   : %d blank, %d invalid-JSON, %d non-object, '
              '%d pruned to {}'
              % (stats['blank'], stats['invalid'], stats['non_object'],
                 stats['emptied']))
    log.info('done: %d in, %d out, %.1fs', stats['in'], stats['out'], dt)


if __name__ == '__main__':
    main()
