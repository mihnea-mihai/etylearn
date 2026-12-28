# -*- coding: utf-8 -*-
"""Feasibility measurements for conflating entries with identical ascending
edges into single "etymology entry" nodes.

Runs against a DB built with the current (source_id) schema. Units:
- "line"      = one dump line (source_id) — an individual entry
- "sig"       = the line's ascending edge set, as a frozenset; variants:
                A = (parent_lang, parent_word, rel)
                B = A + parent_id   (individual-entry pointer kept)
                C = A + gloss
- "node"      = proposed etymology-entry: group of lines within one
                (lang, word) sharing the same sig A

Writes logs/conflation_stats.txt; logs key numbers to logs/etylearn.log.
"""
import sqlite3
import io
import sys
import datetime
from collections import defaultdict

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

DB = sys.argv[1] if len(sys.argv) > 1 else "D:/etylearn/input/etym.db"
OUT = "logs/conflation_stats.txt"
LOG = "logs/etylearn.log"
SAMPLE_EDGES = 20000

def log(msg):
    stamp = datetime.datetime.now().isoformat(timespec="seconds")
    line = f"{stamp} [conflation] {msg}"
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line, flush=True)

H_EMPTY = hash(frozenset())

def main():
    conn = sqlite3.connect(DB)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(entries)")}
    ecols = {r[1] for r in conn.execute("PRAGMA table_info(edges)")}
    assert "source_id" in cols and "child_source" in ecols, \
        "DB too old: rebuild with current etylearn.py first"
    log(f"connected to {DB} (new schema OK)")

    # ---- pass 1: per-line edge signatures (iterate edges in PK order,
    # process one (child_lang, child_word) block at a time) ----
    log("pass 1: computing per-line edge signatures from edges ...")
    sig = {}          # source_id -> (hA, hB, hC, n_edges)
    cur_block = None  # (child_lang, child_word)
    acc = defaultdict(list)  # source_id -> list of (pl, pw, pid, rel, gloss)
    n_edges = 0

    def flush_block():
        for sid, edges in acc.items():
            setA = frozenset((pl, pw, rel) for pl, pw, pid, rel, gl in edges)
            setB = frozenset((pl, pw, pid, rel) for pl, pw, pid, rel, gl in edges)
            setC = frozenset((pl, pw, rel, gl) for pl, pw, pid, rel, gl in edges)
            sig[sid] = (hash(setA), hash(setB), hash(setC), len(edges))
        acc.clear()

    for row in conn.execute(
        "SELECT child_lang, child_word, child_source, parent_lang, parent_word, "
        "parent_id, rel, gloss FROM edges"
    ):
        cl, cw, cs, pl, pw, pid, rel, gl = row
        n_edges += 1
        block = (cl, cw)
        if block != cur_block:
            if cur_block is not None:
                flush_block()
            cur_block = block
        acc[cs].append((pl, pw, pid, rel, gl))
    if cur_block is not None:
        flush_block()
    log(f"pass 1 done: {n_edges:,} edges, {len(sig):,} lines with edges")

    # ---- pass 2: iterate entries in PK order, process per (lang, word) ----
    log("pass 2: grouping lines per (lang, word) ...")
    stats = defaultdict(int)
    examples_collapse = []   # (n_lines, lang, word, n_nodes, sigs repr)
    examples_empty = []     # homograph risk: multi-line, all empty sig
    examples_pos = []       # conflated node spanning multiple pos
    examples_b_sens = []    # sig A same but sig B differs
    cross = {}              # hA -> [first (lang,word), n_words(capped), ex words]
    cur_key = None
    lines = {}              # source_id -> dict(pos, etym_ids, hA, hB, hC, n_edges)
    n_rows = 0

    def get_sig(sid):
        return sig.get(sid, (H_EMPTY, H_EMPTY, H_EMPTY, 0))

    def flush_group():
        if cur_key is None or not lines:
            return
        lang, word = cur_key
        n = len(lines)
        stats["groups"] += 1
        stats["lines"] += n
        stats["rows"] += sum(len(v["etym_ids"]) for v in lines.values())
        etym_nodes = set()
        for v in lines.values():
            etym_nodes.update(v["etym_ids"])
        stats["etym_id_nodes"] += len(etym_nodes)
        # conflation by sig A
        byA = defaultdict(list)
        for sid, v in lines.items():
            byA[v["hA"]].append(sid)
        stats["sig_nodes"] += len(byA)
        # cross-word signature sharing (cap memory); skip the empty signature —
        # it means "no parsed edges", not "identical etymology"
        for hA, sids in byA.items():
            if lines[sids[0]]["n_edges"] == 0:
                continue
            ent = cross.get(hA)
            if ent is None:
                cross[hA] = [(lang, word), 1, [(lang, word)]]
            else:
                if (lang, word) != ent[0] and all((lang, word) != w for w in ent[2]):
                    ent[1] += 1
                    if len(ent[2]) < 4:
                        ent[2].append((lang, word))
        if n == 1:
            stats["single_line_groups"] += 1
            return
        stats["multi_line_groups"] += 1
        stats["lines_in_multi"] += n
        if len(byA) == 1:
            stats["multi_collapse_to_1"] += 1
            stats["lines_collapsed"] += n - 1
        else:
            stats["multi_keep_separate"] += 1
        # empty-sig homograph risk
        empty = [sid for sid, v in lines.items() if v["n_edges"] == 0]
        if len(empty) >= 2:
            stats["groups_with_2plus_empty"] += 1
            stats["empty_lines_in_risk_groups"] += len(empty)
            if len(examples_empty) < 15:
                examples_empty.append((lang, word, n, len(empty),
                                       sorted({v["pos"] for v in lines.values()})))
        # mixed empty/non-empty
        if empty and len(empty) < n:
            stats["groups_mixed_empty"] += 1
        # pos spread inside sig-A nodes
        for hA, sids in byA.items():
            poss = {lines[s]["pos"] for s in sids}
            if len(poss) > 1 and len(sids) > 1:
                stats["nodes_spanning_pos"] += 1
                if len(examples_pos) < 10:
                    examples_pos.append((lang, word, len(sids), sorted(poss)))
        # sig B sensitivity: same A-group but different B
        byB = defaultdict(list)
        for sid, v in lines.items():
            byB[v["hB"]].append(sid)
        if len(byB) != len(byA):
            stats["groups_A_vs_B_differ"] += 1
            if len(examples_b_sens) < 10:
                examples_b_sens.append((lang, word, n, len(byA), len(byB)))
        # collapse examples (largest groups)
        if len(byA) < n and len(examples_collapse) < 25:
            examples_collapse.append((n, lang, word, len(byA),
                                      sorted({v["n_edges"] for v in lines.values()})))

    for row in conn.execute(
        "SELECT source_id, lang, word, pos, etym_id FROM entries"
    ):
        sid, lang, word, pos, etym_id = row
        n_rows += 1
        key = (lang, word)
        if key != cur_key:
            flush_group()
            cur_key = key
            lines = {}
        v = lines.get(sid)
        if v is None:
            hA, hB, hC, ne = get_sig(sid)
            v = lines[sid] = {"pos": pos, "etym_ids": set(),
                              "hA": hA, "hB": hB, "hC": hC, "n_edges": ne}
        v["etym_ids"].add(etym_id)
    flush_group()
    log(f"pass 2 done: {n_rows:,} entries rows")

    # ---- pass 3: parent-resolution ambiguity (sampled edges) ----
    log(f"pass 3: sampling {SAMPLE_EDGES:,} edges for parent-resolution ambiguity ...")
    amb = defaultdict(int)
    amb_examples = []
    for row in conn.execute(
        "SELECT parent_lang, parent_word, parent_id, rel FROM edges "
        "ORDER BY RANDOM() LIMIT ?", (SAMPLE_EDGES,)
    ):
        pl, pw, pid, rel = row
        amb["sampled"] += 1
        if pid:
            q = ("SELECT DISTINCT source_id FROM entries WHERE lang=? AND word=? "
                 "AND etym_id=?", (pl, pw, pid))
        else:
            q = ("SELECT DISTINCT source_id FROM entries WHERE lang=? AND word=?",
                 (pl, pw))
        sids = [r[0] for r in conn.execute(*q)]
        if not sids:
            amb["dangling_parent_ref"] += 1
            continue
        hs = {get_sig(s)[0] for s in sids}
        if len(hs) > 1:
            amb["ambiguous_parent_ref"] += 1
            if len(amb_examples) < 10:
                amb_examples.append((pl, pw, pid, rel, len(sids), len(hs)))
        else:
            amb["unambiguous_parent_ref"] += 1
        if len(sids) > 1:
            amb["multi_line_parent"] += 1

    # ---- -éh₂ worked example ----
    eh2 = []
    for row in conn.execute(
        "SELECT source_id, pos, etym_id FROM entries WHERE lang='ine-pro' "
        "AND word='-éh₂' ORDER BY source_id, etym_id"
    ):
        eh2.append(row)
    eh2_lines = defaultdict(list)
    for sid, pos, etym_id in eh2:
        eh2_lines[sid].append(etym_id)
    eh2_sig = {sid: get_sig(sid) for sid in eh2_lines}

    # ---- report ----
    def pct(a, b):
        return f"{100.0 * a / b:.1f}%" if b else "n/a"

    out = []
    out.append("# Conflation feasibility stats (entries -> etymology entries)\n")
    out.append(f"DB: {DB}\n")
    out.append("## totals")
    out.append(f"entries rows (source_id x etym_id): {stats['rows']:,}")
    out.append(f"dump lines (distinct source_id):     {stats['lines']:,}")
    out.append(f"(lang,word) groups:                  {stats['groups']:,}")
    out.append(f"query-time nodes today (lang,word,etym_id): {stats['etym_id_nodes']:,}")
    out.append(f"proposed nodes (lang,word,sigA):     {stats['sig_nodes']:,}")
    out.append(f"reduction vs etym_id nodes: {stats['etym_id_nodes'] - stats['sig_nodes']:,} "
               f"({pct(stats['etym_id_nodes'] - stats['sig_nodes'], stats['etym_id_nodes'])})")
    out.append(f"reduction vs rows: {stats['rows'] - stats['sig_nodes']:,} "
               f"({pct(stats['rows'] - stats['sig_nodes'], stats['rows'])})")
    out.append("")
    out.append("## multi-line (lang,word) groups")
    out.append(f"single-line groups:        {stats['single_line_groups']:,}")
    out.append(f"multi-line groups:         {stats['multi_line_groups']:,} "
               f"({stats['lines_in_multi']:,} lines)")
    out.append(f"  collapse to 1 sig-node:  {stats['multi_collapse_to_1']:,} "
               f"({stats['lines_collapsed']:,} lines merged away)")
    out.append(f"  keep >1 sig-node:        {stats['multi_keep_separate']:,}")
    out.append(f"  A-vs-B signature differ: {stats['groups_A_vs_B_differ']:,} "
               f"(parent_id changes the grouping)")
    out.append("")
    out.append("## empty-signature (no parsed edges) risk")
    out.append(f"groups with >=2 edgeless lines: {stats['groups_with_2plus_empty']:,} "
               f"({stats['empty_lines_in_risk_groups']:,} lines) — these would conflate "
               f"homographs whose etymology is simply unparsed")
    out.append(f"groups mixing edgeless and edged lines: {stats['groups_mixed_empty']:,}")
    out.append("")
    out.append("## pos spread inside conflated nodes")
    out.append(f"sig-nodes spanning >1 pos: {stats['nodes_spanning_pos']:,}")
    out.append("")
    out.append("## cross-word signature sharing (global conflation check, non-empty sigs only)")
    shared = {h: e for h, e in cross.items() if e[1] > 1}
    out.append(f"distinct sigA values seen: {len(cross):,}")
    out.append(f"sigA values shared by >1 (lang,word): {len(shared):,}")
    top_shared = sorted(shared.items(), key=lambda kv: -kv[1][1])[:15]
    for h, e in top_shared:
        out.append(f"  shared by {e[1]} words, e.g. {e[2]}")
    out.append("")
    out.append("## parent-resolution ambiguity (sampled edges)")
    for k in ("sampled", "unambiguous_parent_ref", "ambiguous_parent_ref",
              "dangling_parent_ref", "multi_line_parent"):
        out.append(f"{k}: {amb[k]:,}")
    for e in amb_examples:
        out.append(f"  ambiguous example: parent={e[0]}/{e[1]!r} id={e[2]!r} rel={e[3]} "
                   f"-> {e[4]} lines, {e[5]} distinct sigs")
    out.append("")
    out.append("## -éh₂ worked example (current DB, pre-arg2-fix)")
    out.append(f"entries rows: {len(eh2)}; lines: {len(eh2_lines)}")
    for sid, ids in sorted(eh2_lines.items()):
        hA, hB, hC, ne = eh2_sig[sid]
        out.append(f"  line source_id={sid}: etym_ids={sorted(ids)} edges={ne} "
                   f"sigA={'EMPTY' if ne == 0 else hA}")
    out.append("")
    out.append("## examples: multi-line groups collapsing to 1 node")
    for n, lang, word, nn, edgeses in sorted(examples_collapse, reverse=True)[:25]:
        out.append(f"  {lang}/{word!r}: {n} lines -> {nn} node(s), edges/line={edgeses}")
    out.append("")
    out.append("## examples: homograph risk (>=2 edgeless lines same word)")
    for lang, word, n, ne, poss in examples_empty:
        out.append(f"  {lang}/{word!r}: {n} lines, {ne} edgeless, pos={poss}")
    out.append("")
    out.append("## examples: conflated node spanning multiple pos")
    for lang, word, ns, poss in examples_pos:
        out.append(f"  {lang}/{word!r}: {ns} lines, pos={poss}")
    out.append("")
    out.append("## examples: sig A same but sig B (with parent_id) differs")
    for lang, word, n, na, nb in examples_b_sens:
        out.append(f"  {lang}/{word!r}: {n} lines, {na} A-groups vs {nb} B-groups")

    text = "\n".join(out)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    log(f"wrote {OUT}")
    print("\n" + text)

if __name__ == "__main__":
    main()
