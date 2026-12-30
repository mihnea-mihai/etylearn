"""Investigate the 1,374 lost connections under the 'successful inh+' constraint.

For each lost connection, determine WHY the parent is unreachable:
1. Does the kept inh+ edge's parent have its own edges? (dead-end chain?)
2. Does the kept edge point to a DIFFERENT parent than the chain would suggest?
3. Is the lost parent a 'skip-level' ancestor (e.g. inh+ -> frm, inh -> la, skipping fro)?
"""

import json
import sqlite3
import sys
from collections import defaultdict

DUMP = 'input/data.pruned.jsonl'
DB = 'input/etym.db'

sys.path.insert(0, '.')
from etylearn import clean_term, norm_node_word

# Pass 1: same as v2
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
        inh_plus_targets = []  # specifically the inh+ targets
        for name, plang, pword in inh_templates:
            if name == 'inh+':
                seen_plus = True
                kept.append((plang, pword))
                inh_plus_targets.append((plang, pword))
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
                                   'inh_plus': inh_plus_targets,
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

# Find lost connections and categorize why
lost = []
for (lang, pw), info in candidates.items():
    child_ids = entry_lookup.get((lang, pw), [])
    if not child_ids:
        continue

    # Check if inh+ resolves
    inh_plus_resolves = False
    inh_plus_parent_ids = []
    for plang, pword in info['inh_plus']:
        pids = resolve(plang, pword)
        if pids:
            for cid in child_ids:
                for pid, rel in edges_adj.get(cid, []):
                    if pid in pids and rel == 'inherited':
                        inh_plus_resolves = True
                        inh_plus_parent_ids.extend(pids)
                        break
                if inh_plus_resolves:
                    break
        if inh_plus_resolves:
            break

    if not inh_plus_resolves:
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
            cid, pid = found_edge
            # Investigate: what does the inh+ parent's own ancestry look like?
            inh_plus_info = []
            for ipid in inh_plus_parent_ids:
                ipl, ipw, ipos = entry_details.get(ipid, ('?','?','?'))
                own_edges = edges_adj.get(ipid, [])
                own_targets = []
                for epid, erel in own_edges[:5]:
                    epl, epw, epos = entry_details.get(epid, ('?','?','?'))
                    own_targets.append(f'{epl}:{epw} ({erel})')
                inh_plus_info.append({
                    'node': f'{ipl}:{ipw}',
                    'n_own_edges': len(own_edges),
                    'own_targets': own_targets,
                })
            
            # Lost parent info
            lpl, lpw, lpos = entry_details.get(pid, ('?','?','?'))
            lost_parent_edges = len(edges_adj.get(pid, []))
            
            lost.append({
                'child': f'{lang}:{info["raw_word"]}',
                'lost_parent': f'{plang}:{pword}',
                'lost_parent_db': f'{lpl}:{lpw}',
                'lost_parent_n_edges': lost_parent_edges,
                'inh_plus_parents': inh_plus_info,
                'all_suppressed': info['suppressed'],
                'all_inh_plus': info['inh_plus'],
            })

conn.close()

print(f'Total lost (successful inh+ constraint): {len(lost)}')
print()

# Categorize
cat_inh_plus_dead_end = 0   # inh+ parent has no own edges
cat_inh_plus_wrong_path = 0  # inh+ parent has edges but they don't lead to lost target
cat_skip_level = 0           # lost parent is a 'skip-level' ancestor

for d in lost:
    if not d['inh_plus_parents']:
        continue
    all_dead = all(p['n_own_edges'] == 0 for p in d['inh_plus_parents'])
    if all_dead:
        cat_inh_plus_dead_end += 1
    else:
        cat_inh_plus_wrong_path += 1

print('WHY lost (when inh+ resolves):')
print(f'  inh+ parent(s) are dead ends (no own edges):  {cat_inh_plus_dead_end}')
print(f'  inh+ parent has edges but wrong path:          {cat_inh_plus_wrong_path}')
print()

print('DETAILED EXAMPLES (first 20):')
print('=' * 70)
for i, d in enumerate(lost[:20]):
    print(f"\n{i+1}. {d['child']} --x--> {d['lost_parent']}")
    print(f"   Lost parent in DB: {d['lost_parent_db']} (own edges: {d['lost_parent_n_edges']})")
    print(f"   inh+ targets: {d['all_inh_plus']}")
    print(f"   All suppressed: {d['all_suppressed']}")
    for ip in d['inh_plus_parents']:
        print(f"   inh+ parent {ip['node']}: {ip['n_own_edges']} own edges")
        for t in ip['own_targets']:
            print(f"      -> {t}")
