"""Investigate WHY the lost connections are unreachable.

For a sample of lost connections, check:
1. What are the kept edges from the child?
2. Do the kept edges' parents exist in the DB?
3. Do those parents have their own edges leading to the lost target?
4. Is the lost target itself present in the DB?
"""

import json
import sqlite3
import sys
from collections import defaultdict

DUMP = 'input/data.pruned.jsonl'
DB = 'input/etym.db'

sys.path.insert(0, '.')
from etylearn import clean_term, norm_node_word

# Re-run pass 1 to get candidates (same logic as before)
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
                candidates[key] = {'kept': kept, 'suppressed': suppressed,
                                   'raw_word': word}

conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

entry_lookup = defaultdict(list)
for row in cur.execute('SELECT source_id, lang, word FROM entries'):
    entry_lookup[(row['lang'], row['word'])].append(row['source_id'])

edges_adj = defaultdict(list)
for row in cur.execute('SELECT child_source_id, parent_source_id, rel FROM edges'):
    edges_adj[row['child_source_id']].append((row['parent_source_id'], row['rel']))

# Also get entry details for display
entry_details = {}
for row in cur.execute('SELECT source_id, lang, word, pos FROM entries'):
    entry_details[row['source_id']] = (row['lang'], row['word'], row['pos'])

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

# Find lost connections and investigate why
lost_details = []
for (lang, pw), info in candidates.items():
    child_ids = entry_lookup.get((lang, pw), [])
    if not child_ids:
        continue
    for plang, pword in info['suppressed']:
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
        if not bfs_reachable(child_ids, parent_ids, excluded=found_edge):
            # This is a lost connection. Investigate why.
            cid, pid = found_edge
            
            # What kept edges does the child have?
            kept_edge_targets = []
            for kplang, kpword in info['kept']:
                kparent_ids = resolve(kplang, kpword)
                for kpid in kparent_ids:
                    # Check if this edge exists in DB
                    for c, p, r in [(cid, kpid, 'inherited')]:
                        for epid, erel in edges_adj.get(cid, []):
                            if epid == kpid:
                                pl, pw2, pos = entry_details.get(epid, ('?','?','?'))
                                kept_edge_targets.append({
                                    'target': f'{pl}:{pw2}',
                                    'rel': erel,
                                    'has_own_edges': len(edges_adj.get(epid, [])) > 0,
                                    'n_own_edges': len(edges_adj.get(epid, [])),
                                })
                                break
            
            # Does the lost parent have its own edges?
            pl, pw2, pos = entry_details.get(pid, ('?','?','?'))
            parent_own_edges = len(edges_adj.get(pid, []))
            
            lost_details.append({
                'child': f'{lang}:{info["raw_word"]}',
                'lost_parent': f'{plang}:{pword}',
                'lost_parent_in_db': f'{pl}:{pw2}',
                'lost_parent_own_edges': parent_own_edges,
                'kept_edge_targets': kept_edge_targets,
                'kept_templates': info['kept'],
                'suppressed_templates': info['suppressed'],
            })

conn.close()

print(f'Total lost connections: {len(lost_details)}')
print()

# Categorize WHY they are lost
cat_no_kept_edges = 0       # Child has no kept inh edges that resolved
cat_kept_dead_end = 0       # Kept edge parent exists but has no further edges
cat_kept_wrong_direction = 0  # Kept edges exist but don't lead to lost parent
cat_parent_no_edges = 0     # Lost parent exists but has no own edges (dead end anyway)

for d in lost_details:
    if not d['kept_edge_targets']:
        cat_no_kept_edges += 1
    elif all(not t['has_own_edges'] for t in d['kept_edge_targets']):
        cat_kept_dead_end += 1
    if d['lost_parent_own_edges'] == 0:
        cat_parent_no_edges += 1

print('WHY connections are lost:')
print(f'  Child has NO resolved kept inh edges:        {cat_no_kept_edges}')
print(f'  Kept edge parents are dead ends (no edges):  {cat_kept_dead_end}')
print(f'  Lost parent itself has no own edges:         {cat_parent_no_edges}')
print()

# Show some detailed examples
print('DETAILED EXAMPLES (first 15):')
print('=' * 70)
for i, d in enumerate(lost_details[:15]):
    print(f"\n{i+1}. {d['child']} --x--> {d['lost_parent']}")
    print(f"   Lost parent in DB as: {d['lost_parent_in_db']}")
    print(f"   Lost parent's own edge count: {d['lost_parent_own_edges']}")
    print(f"   Kept templates: {d['kept_templates']}")
    print(f"   Suppressed templates: {d['suppressed_templates']}")
    if d['kept_edge_targets']:
        print(f"   Kept edges resolve to:")
        for t in d['kept_edge_targets']:
            print(f"      -> {t['target']} ({t['rel']}, own_edges={t['n_own_edges']})")
    else:
        print(f"   Kept edges: NONE resolved in DB")
