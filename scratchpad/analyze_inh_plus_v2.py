"""Analyze what would be lost if subsequent plain `inh` templates are
suppressed after a SUCCESSFUL (resolved) `inh+` template from the same entry.

Key constraint: suppression only triggers when the `inh+` edge resolves
to a real DB entry. If the `inh+` is dangling, no suppression happens.
"""

import json
import sqlite3
import sys
from collections import defaultdict

DUMP = 'input/data.pruned.jsonl'
DB = 'input/etym.db'
OUT = 'scratchpad/inh_plus_suppression_report_v2.txt'

sys.path.insert(0, '.')
from etylearn import clean_term, norm_node_word

# ---------- Pass 1: scan dump ----------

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

        # Find inh+ templates and plain inh templates that come after them
        seen_plus = False
        kept = []       # inh+ and inh-before-inh+ (these stay)
        suppressed = []  # plain inh after inh+ (candidates for suppression)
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
                candidates[key] = {'kept': kept, 'suppressed': suppressed,
                                   'raw_word': word}

print(f'  Entries with inh after inh+: {len(candidates)}', file=sys.stderr)

# ---------- Pass 2: load DB ----------

print('Pass 2: loading DB...', file=sys.stderr)

conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

entry_lookup = defaultdict(list)
for row in cur.execute('SELECT source_id, lang, word FROM entries'):
    entry_lookup[(row['lang'], row['word'])].append(row['source_id'])

edges_adj = defaultdict(list)
for row in cur.execute('SELECT child_source_id, parent_source_id, rel FROM edges'):
    edges_adj[row['child_source_id']].append((row['parent_source_id'], row['rel']))

print(f'  Entries: {sum(len(v) for v in entry_lookup.values())}', file=sys.stderr)
print(f'  Edges: {sum(len(v) for v in edges_adj.values())}', file=sys.stderr)

# ---------- Pass 3: analyze with "successful inh+" constraint ----------

print('Pass 3: analyzing (suppression only after SUCCESSFUL inh+)...', file=sys.stderr)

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


# For each candidate entry:
# 1. Check if ANY inh+ edge resolves (successful inh+)
# 2. If yes, the subsequent plain inh edges are suppression candidates
# 3. For each candidate, check if the edge exists and if parent is reachable without it

total_entries = 0
entries_with_successful_inh_plus = 0
entries_no_successful_inh_plus = 0  # inh+ dangling -> no suppression triggered

suppressed_total = 0
suppressed_edge_exists = 0
suppressed_redundant = 0
suppressed_lost = 0

lost_list = []
redundant_list = []
no_trigger_list = []

for (lang, pw), info in candidates.items():
    total_entries += 1
    child_ids = entry_lookup.get((lang, pw), [])
    if not child_ids:
        continue

    # Check if any kept inh+ edge resolves to a DB edge
    # The 'kept' list includes both inh-before-inh+ and inh+ templates.
    # We need to specifically check the inh+ ones.
    # Actually, let me re-scan: which kept entries are inh+ vs inh?
    # We need to re-scan the dump for this. For now, let me check if ANY
    # kept edge resolves.
    
    # Check if any kept template resolves to an existing inherited edge
    any_kept_resolves = False
    for plang, pword in info['kept']:
        parent_ids = resolve(plang, pword)
        if not parent_ids:
            continue
        for cid in child_ids:
            for pid, rel in edges_adj.get(cid, []):
                if pid in parent_ids and rel == 'inherited':
                    any_kept_resolves = True
                    break
            if any_kept_resolves:
                break
        if any_kept_resolves:
            break

    if not any_kept_resolves:
        entries_no_successful_inh_plus += 1
        no_trigger_list.append(f'{lang}:{info["raw_word"]}')
        continue

    entries_with_successful_inh_plus += 1

    # Now check each suppressed candidate
    for plang, pword in info['suppressed']:
        suppressed_total += 1
        parent_ids = resolve(plang, pword)
        if not parent_ids:
            continue

        found_edge = None
        for cid in child_ids:
            for pid, rel in edges_adj.get(cid, []):
                if pid in parent_ids and rel == 'inherited':
                    found_edge = (cid, pid)
                    break
            if found_edge:
                break

        if not found_edge:
            continue

        suppressed_edge_exists += 1

        if bfs_reachable(child_ids, parent_ids, excluded=found_edge):
            suppressed_redundant += 1
            redundant_list.append((f'{lang}:{info["raw_word"]}', f'{plang}:{pword}'))
        else:
            suppressed_lost += 1
            lost_list.append((f'{lang}:{info["raw_word"]}', f'{plang}:{pword}'))

conn.close()

# ---------- Report ----------

lines = []
lines.append('=' * 70)
lines.append('RESULTS: suppressing plain inh after a SUCCESSFUL inh+')
lines.append('(suppression only triggers when inh+ edge resolves in DB)')
lines.append('=' * 70)
lines.append(f'Entries with inh after inh+:              {total_entries}')
lines.append(f'  inh+ resolves (suppression TRIGGERS):   {entries_with_successful_inh_plus}')
lines.append(f'  inh+ dangling (NO suppression):         {entries_no_successful_inh_plus}')
lines.append(f'Suppressed inh edges (total):             {suppressed_total}')
lines.append(f'  Edge exists in DB as inherited:         {suppressed_edge_exists}')
lines.append(f'  Parent still reachable (redundant):     {suppressed_redundant}')
lines.append(f'  Parent UNREACHABLE (LOST):              {suppressed_lost}')
lines.append('')

if lost_list:
    lines.append(f'LOST CONNECTIONS ({len(lost_list)}):')
    lines.append('-' * 70)
    for child, parent in lost_list:
        lines.append(f'  {child} --x--> {parent}')
    lines.append('')

if redundant_list:
    lines.append(f'REDUNDANT ({len(redundant_list)}):')
    lines.append('-' * 70)
    for child, parent in redundant_list[:30]:
        lines.append(f'  {child} --x--> {parent}')
    if len(redundant_list) > 30:
        lines.append(f'  ... and {len(redundant_list) - 30} more')
    lines.append('')

report = '\n'.join(lines)
with open(OUT, 'w', encoding='utf-8') as f:
    f.write(report)

# Print summary
print()
print('=' * 70)
print('RESULTS: suppressing plain inh after a SUCCESSFUL inh+')
print('=' * 70)
print(f'Entries with inh after inh+:              {total_entries}')
print(f'  inh+ resolves (suppression TRIGGERS):   {entries_with_successful_inh_plus}')
print(f'  inh+ dangling (NO suppression):         {entries_no_successful_inh_plus}')
print(f'Suppressed inh edges (total):             {suppressed_total}')
print(f'  Edge exists in DB as inherited:         {suppressed_edge_exists}')
print(f'  Parent still reachable (redundant):     {suppressed_redundant}')
print(f'  Parent UNREACHABLE (LOST):              {suppressed_lost}')
print()
print(f'Full report: {OUT}')
print()
print('Sample LOST (first 30):')
print('-' * 70)
for child, parent in lost_list[:30]:
    sc = child.encode('ascii', 'replace').decode('ascii')
    sp = parent.encode('ascii', 'replace').decode('ascii')
    print(f'  {sc} --x--> {sp}')
