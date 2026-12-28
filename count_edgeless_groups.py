# -*- coding: utf-8 -*-
"""Exact count of all-edgeless multi-line (lang,word) groups.

collapse_to_1 (from measure_conflation) = A + E where
  A = multi-line groups whose lines are ALL edgeless (empty signature)
  E = multi-line groups whose lines all have edges and share one sigA
(mixed groups never collapse to 1). This script computes A exactly, plus how
many of A span multiple pos.
"""
import sqlite3
import io
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

conn = sqlite3.connect("D:/etylearn/input/etym.db")

edged = set()
for (cs,) in conn.execute("SELECT DISTINCT child_source FROM edges"):
    edged.add(cs)
print(f"lines with edges: {len(edged):,}", flush=True)

A = 0            # all-edgeless multi-line groups
A_pos = 0        # of those, spanning >1 pos
multi = 0        # sanity: all multi-line groups
cur = None
n_lines = 0
n_edgeless = 0
pos_all = set()

def flush():
    global A, A_pos, multi, n_lines, n_edgeless, pos_all
    if cur is None or n_lines <= 1:
        return
    multi += 1
    if n_edgeless == n_lines:
        A += 1
        if len(pos_all) > 1:
            A_pos += 1

for sid, lang, word, pos in conn.execute(
    "SELECT source_id, lang, word, pos FROM entries"
):
    key = (lang, word)
    if key != cur:
        flush()
        cur = key
        n_lines = 0
        n_edgeless = 0
        pos_all = set()
        seen = set()
    if sid in seen:
        continue
    seen.add(sid)
    n_lines += 1
    pos_all.add(pos)
    if sid not in edged:
        n_edgeless += 1
flush()

print(f"multi-line groups (sanity, expect 579,144): {multi:,}")
print(f"A = all-edgeless multi-line groups: {A:,}")
print(f"A spanning >1 pos: {A_pos:,}")
print(f"=> E = collapse on identical NON-EMPTY sigs: {491226 - A:,}")
print(f"=> share of collapse_to_1 that is empty-sig: {100.0*A/491226:.1f}%")
