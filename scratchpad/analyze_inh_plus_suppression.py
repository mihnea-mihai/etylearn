"""Analyze what would be lost if subsequent plain `inh` templates are
suppressed after a successful `inh+` template from the same entry.

For each entry where a plain `inh` template appears AFTER an `inh+` template:
1. Resolve the suppressed inh edge (child -> parent) against the DB.
2. If the edge exists in the DB, check if the parent is still reachable
   from the child via BFS WITHOUT that specific edge.
3. If not reachable, the connection would be lost.
"""

import json
import sqlite3
import sys
from collections import defaultdict

DUMP = 'input/data.pruned.jsonl'
DB = 'input/etym.db'
OUT = 'scratchpad/inh_plus_suppression_report.txt'

sys.path.insert(0, '.')
from etylearn import clean_term, norm_node_word

# ---------- Pass 1: scan dump for affected entries ----------

print('Pass 1: scanning dump...', file=sys.stderr)

candidates = {}

with open(DUMP, 'r', encoding='utf-8') as f:
    for line in f:
        obj = json.loads(line)
        templates = obj.get('etymology_templates') or []
        if not templates:
            continue
        lang = obj.get('lang_code') or ''
        word = obj.get('word') or ''
        if not lang or not word:
            continue

        inh_templates = []
        for tidx, t in enumerate(templates):
            if not isinstance(t, dict):
                continue
            name = (t.get('name') or '').lower().strip()
            if name not in ('inh', 'inh+'):
                continue
            args = t.get('args') or {}
            if not isinstance(args, dict):
                continue
            plang = (args.get('2') or '').strip()
            pword = (args.get('3') or '').strip()
            if not pword:
                for k in sorted(args.keys()):
                    if k.isdigit() and int(k) >= 4:
                        v = (args.get(k) or '').strip()
                        if v:
                            pword = v
                            break
            if not plang or not pword:
                continue
            inh_templates.append((name, plang, pword))

        if not inh_templates:
            continue

        seen_plus = False
        kept = []
        suppressed = []
        for name, plang, pword in inh_templates:
            if name == 'inh+':
                seen_plus = True
                kept.append((plang, pword))
            elif name == 'inh':
                if seen_plus:
                    suppressed.append((plang, pword))
                else:
                    kept.append((plang, pword))

        if suppressed:
            cw = clean_term(word)
            if not cw:
                continue
            pw, _ = norm_node_word(cw)
            if not pw:
                continue
            key = (lang, pw)
            if key not in candidates:
                candidates[key] = {'kept': kept, 'suppressed': suppressed}

print(f'  Affected entries: {len(candidates)}', file=sys.stderr)

# ---------- Pass 2: load DB ----------

print('Pass 2: loading DB...', file=sys.stderr)

conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

entry_lookup = defaultdict(list)
for row in cur.execute('SELECT source_id, lang, word FROM entries'):
    entry_lookup[(row['lang'], row['word'])].append(row['source_id'])

n_entries = sum(len(v) for v in entry_lookup.values())
print(f'  Entries: {n_entries}', file=sys.stderr)

edges_adj = defaultdict(list)
for row in cur.execute('SELECT child_source_id, parent_source_id, rel FROM edges'):
    edges_adj[row['child_source_id']].append((row['parent_source_id'], row['rel']))

n_edges = sum(len(v) for v in edges_adj.values())
print(f'  Edges: {n_edges}', file=sys.stderr)

# ---------- Pass 3: analyze impact ----------

print('Pass 3: analyzing...', file=sys.stderr)

def resolve(plang, pword):
    cw = clean_term(pword)
    if not cw:
        return []
    pw, _ = norm_node_word(cw)
    if not pw:
        return []
    pl = clean_term(plang)
    return entry_lookup.get((pl, pw), [])


def bfs_reachable(start_ids, target_ids, excluded=None):
    target_set = set(target_ids)
    visited = set()
    queue = list(start_ids)
    while queue:
        sid = queue.pop(0)
        if sid in visited:
            continue
        visited.add(sid)
        if sid in target_set:
            return True
        for parent_sid, rel in edges_adj.get(sid, []):
            if excluded and (sid, parent_sid) == excluded:
                continue
            if parent_sid not in visited:
                queue.append(parent_sid)
    return False


total_suppressed = 0
resolved_suppressed = 0
edge_exists_in_db = 0
still_reachable = 0
lost = []
redundant = []
not_in_db = []

for (lang, pw), info in candidates.items():
    child_ids = entry_lookup.get((lang, pw), [])
    if not child_ids:
        continue

    for plang, pword in info['suppressed']:
        total_suppressed += 1
        parent_ids = resolve(plang, pword)
        if not parent_ids:
            continue
        resolved_suppressed += 1

        found_edge = None
        for cid in child_ids:
            for pid, rel in edges_adj.get(cid, []):
                if pid in parent_ids and rel == 'inherited':
                    found_edge = (cid, pid)
                    break
            if found_edge:
                break

        if not found_edge:
            not_in_db.append((f'{lang}:{pw}', f'{plang}:{pword}'))
            continue

        edge_exists_in_db += 1

        if bfs_reachable(child_ids, parent_ids, excluded=found_edge):
            still_reachable += 1
            redundant.append((f'{lang}:{pw}', f'{plang}:{pword}'))
        else:
            lost.append((f'{lang}:{pw}', f'{plang}:{pword}'))

conn.close()

# ---------- Report ----------

lines = []
lines.append('=' * 70)
lines.append('RESULTS: suppressing plain inh after a resolved inh+')
lines.append('=' * 70)
lines.append(f'Affected entries (inh after inh+):     {len(candidates)}')
lines.append(f'Suppressed inh edges (total):           {total_suppressed}')
lines.append(f'  Resolved to a DB parent:              {resolved_suppressed}')
lines.append(f'  Edge exists in DB as inherited:       {edge_exists_in_db}')
lines.append(f'  Parent still reachable (redundant):   {still_reachable}')
lines.append(f'  Parent UNREACHABLE (LOST):            {len(lost)}')
lines.append(f'  Resolved but edge not in DB:          {len(not_in_db)}')
lines.append('')

if lost:
    lines.append(f'LOST CONNECTIONS ({len(lost)}):')
    lines.append('-' * 70)
    for child, parent in lost:
        lines.append(f'  {child} --x--> {parent}')
    lines.append('')

if redundant:
    lines.append(f'REDUNDANT (still reachable via chain) ({len(redundant)}):')
    lines.append('-' * 70)
    for child, parent in redundant[:30]:
        lines.append(f'  {child} --x--> {parent}')
    if len(redundant) > 30:
        lines.append(f'  ... and {len(redundant) - 30} more')
    lines.append('')

report = '\n'.join(lines)
with open(OUT, 'w', encoding='utf-8') as f:
    f.write(report)

# Print summary to stdout (ASCII-only to avoid encoding issues)
print()
print('=' * 70)
print('RESULTS: suppressing plain inh after a resolved inh+')
print('=' * 70)
print(f'Affected entries (inh after inh+):     {len(candidates)}')
print(f'Suppressed inh edges (total):           {total_suppressed}')
print(f'  Resolved to a DB parent:              {resolved_suppressed}')
print(f'  Edge exists in DB as inherited:       {edge_exists_in_db}')
print(f'  Parent still reachable (redundant):   {still_reachable}')
print(f'  Parent UNREACHABLE (LOST):            {len(lost)}')
print(f'  Resolved but edge not in DB:          {len(not_in_db)}')
print()
print(f'Full report written to: {OUT}')
print()
print('Sample LOST connections (first 30, ASCII-safe):')
print('-' * 70)
for child, parent in lost[:30]:
    safe_child = child.encode('ascii', 'replace').decode('ascii')
    safe_parent = parent.encode('ascii', 'replace').decode('ascii')
    print(f'  {safe_child} --x--> {safe_parent}')
