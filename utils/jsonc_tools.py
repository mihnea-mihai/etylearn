#!/usr/bin/env python3
"""jsonc_tools - generic JSONC (JSON with comments) parsing utilities.

Extracted from make_pruned.py so any script can parse JSONC sketch files.

JSONC conventions supported:
- // line comments (stripped before json.loads)
- Leaf values are "" placeholders (consts shown as-is)
- Arrays show one example item: [""] for string items, [["", ""]] for pairs,
  [{...}] for object items
- Open maps (template args) render as an inline { "1": "", "t": "" } object
  whose line comment contains "open map"  -> replaced with OPEN_MAP sentinel
- Recursive nodes render as [ {} ]          -> items share the enclosing
  object's shape
"""
import json
import re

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


def strip_jsonc(text):
    """Strip // comments from JSONC text, returning parseable JSON text."""
    code_lines = []
    for raw in text.splitlines():
        code, _ = split_comment(raw)
        if code.strip():
            code_lines.append(code)
    return '\n'.join(code_lines)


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
    """Parse a JSONC sketch into a pruning skeleton.

    Open-map objects (inline { ... } with an "open map" line comment) are
    replaced by the OPEN_MAP sentinel; recursive nodes stay as [ {} ] and
    are recognized structurally.  Raises ValueError when the sketch deviates
    from the documented conventions.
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
