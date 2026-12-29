# -*- coding: utf-8 -*-
"""Node count under the RECOMMENDED conflation rule: within each (lang,word),
edgeless lines each stay their own node; edged lines group by identical sigA.

Compare against: rows (webapp candidates today), etym_id nodes (query nodes
today), and the literal-rule sig nodes (empty sigs conflated)."""
import sqlite3
import io
import sys
from collections import defaultdict

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

conn = sqlite3.connect("D:/etylearn/input/etym.db")

# pass 1: sigA hash per line (edged lines only)
sig = {}
cur = None
acc = defaultdict(list)

def flush():
    for sid, edges in acc.items():
        sig[sid] = hash(frozenset((pl, pw, rel) for pl, pw, pid, rel, gl in edges))
    acc.clear()

for cl, cw, cs, pl, pw, pid, rel, gl in conn.execute(
    "SELECT child_lang, child_word, child_source, parent_lang, parent_word, "
    "parent_id, rel, gloss FROM edges"
):
    block = (cl, cw)
    if block != cur:
        if cur is not None:
            flush()
        cur = block
    acc[cs].append((pl, pw, pid, rel, gl))
if cur is not None:
    flush()
print(f"pass 1: {len(sig):,} edged lines", flush=True)

# pass 2: per (lang,word) group
variant_nodes = 0
rows = 0
lines_total = 0
groups = 0
multi = 0
merged_lines = 0   # lines absorbed into a shared node under the variant rule
cur = None
grp = {}  # sid -> (hA or None, pos)

def flush_group():
    global variant_nodes, rows, lines_total, groups, multi, merged_lines
    if cur is None or not grp:
        return
    groups += 1
    n = len(grp)
    lines_total += n
    rows += sum(1 for _ in grp)  # placeholder, rows counted below properly
    edgeless = [sid for sid, v in grp.items() if v[0] is None]
    edged_sigs = {v[0] for sid, v in grp.items() if v[0] is not None}
    variant_nodes += len(edgeless) + len(edged_sigs)
    if n > 1:
        multi += 1
        merged_lines += n - (len(edgeless) + len(edged_sigs))

seen_rows = 0
for sid, lang, word, pos, etym_id in conn.execute(
    "SELECT source_id, lang, word, pos, etym_id FROM entries"
):
    seen_rows += 1
    key = (lang, word)
    if key != cur:
        flush_group()
        cur = key
        grp = {}
    if sid not in grp:
        grp[sid] = (sig.get(sid), pos)
flush_group()

print(f"entries rows (webapp candidates today): {seen_rows:,}")
print(f"dump lines: {lines_total:,}")
print(f"(lang,word) groups: {groups:,} (multi-line: {multi:,})")
print(f"query nodes today (lang,word,etym_id): 10,395,023")
print(f"literal-rule sig nodes (empty conflated): 10,483,333")
print(f"VARIANT nodes (edgeless stay separate): {variant_nodes:,}")
print(f"  vs rows: {seen_rows - variant_nodes:,} fewer "
      f"({100.0*(seen_rows-variant_nodes)/seen_rows:.1f}%)")
print(f"  vs query nodes today: {variant_nodes - 10395023:,} "
      f"({100.0*(variant_nodes-10395023)/10395023:+.1f}%)")
print(f"lines absorbed into shared nodes (variant): {merged_lines:,}")
