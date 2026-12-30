# Etymology-entry conflation — feasibility investigation

**Date:** 2026-12-28 · **DB:** `D:/etylearn/input/etym.db`, regenerated the same
day with the current (source_id) schema — 11,121,531 dump lines → 11,071,756
entries rows, 4,430,112 edges. **Raw numbers:** `logs/conflation_stats.txt`.
**Scripts:** `scratchpad/measure_conflation.py`, `scratchpad/count_edgeless_groups.py`,
`scratchpad/variant_nodes.py`.

## 1. The proposal

Conflate dump entries whose **ascending edges are identical** into a single
"etymology entry" node; graph edges should point to etymology entries, not to
individual entries. Motivation: the 3 entries of
`Reconstruction:Proto-Indo-European/-éh₂` have non-identical templates but
identical generated edges, so they should be one node.

## 2. Why the problem exists (current model)

- One dump line = one entry, stored under **each** of its template `id`s
  (plus `''` in some cases) → entries rows = line × etym_id.
- Query-time nodes are `(lang, word, etym_id)` DISTINCT — `pos` and `source_id`
  are collapsed, and **non-root nodes union the edges of all lines sharing that
  etym_id** (`get_parents` without `source_id`). Only the root keeps its
  `source_id`, so only the root is per-line accurate today.
- The webapp shows **one disambiguation candidate per entries row**.
- `-éh₂` today: 3 lines → 9 rows → 9 webapp candidates / 3 query nodes, all
  with 0 edges (the arg-2 gap, TODO #1).

## 3. The `-éh₂` worked example

- 3 lines (source_ids 8219363–8219365), template lists differ (4 vs 5 vs 5
  templates, different order/ids), currently 0 edges each.
- Simulated arg-2 fix (TODO #1): all 3 lines generate the **identical**
  signature `{(ine-pro, -h₂, <rel>)}` — raw edge lists differ (3/4/3 edges,
  different `child_id`s, duplicates), but as *sets* of
  (parent_lang, parent_word, rel) they are equal. Confirms the premise:
  compare edge sets, not templates, and ignore `child_id`/duplicates.
- Under conflation: 1 node instead of 3 query nodes / 9 webapp candidates.

## 4. Full-DB measurements

Definition used: **sigA** = frozenset of (parent_lang, parent_word, rel) per
dump line; **sigB** = sigA + parent_id. Conflation groups lines within one
(lang, word) by identical sigA.

| metric | value |
|---|---|
| entries rows (webapp candidates today) | 11,071,756 |
| dump lines (distinct source_id) | 11,071,367 |
| (lang,word) groups | 10,383,781 |
| query nodes today (lang,word,etym_id) | 10,395,023 |
| multi-line (lang,word) groups | 579,144 (1,266,730 lines) |
| …collapsing to 1 sig-node (literal rule) | 491,226 (556,307 lines merged) |
| …keeping >1 node (genuinely different etymologies) | 87,918 |
| of the collapsing groups: **all lines edgeless (empty sig)** | **379,442 (77.2%)** |
| of the collapsing groups: identical **non-empty** sigs | 111,784 (22.8%) |
| all-edgeless collapsing groups spanning >1 pos | 225,476 |
| groups where sigB (with parent_id) changes grouping | 1,243 (0.2%) |
| non-empty sigs shared across **different** words | 147,584 (one sig shared by 1,237 fi words) |
| pos-spanning sig-nodes (literal rule) | 344,398 (225,476 from all-edgeless groups) |
| sampled edges (20,000): parent ref → unique sig / fan-out / dangling | 63.7% / 9.8% / 26.5% |

Node counts under three rules:

| rule | nodes | vs rows | vs query nodes today |
|---|---|---|---|
| today (lang,word,etym_id) | 10,395,023 | −676,733 | — |
| literal (empty sigs conflated) | 10,483,333 | −588,423 (−5.3%) | +88,310 (+0.8%) |
| **recommended (edgeless lines stay separate)** | **10,933,541** | **−138,215 (−1.2%)** | **+538,518 (+5.2%)** |

## 5. Findings

**F1 — Mechanically feasible.** A line's sig is computable at build time
(`extract_entry` already produces all of the line's edges) or in a post-build
pass; grouping is a hash join. No parsing changes needed.

**F2 — The headline "win" is mostly an empty-signature artifact.** 77.2% of the
groups that collapse under the literal rule merge only because **no edges were
parsed** for any of their lines — "no information", not "identical etymology".
225,476 of them span multiple POS (noun/verb homographs like `aa/abal`). The
literal rule would assert etymological identity where the data is silent.
**Recommendation: never conflate empty signatures** — each edgeless line stays
its own node. `-éh₂` still converges, because after TODO #1 its three lines
share an identical *non-empty* sig (verified by simulation). The genuine
conflation set is then the **111,784 groups** with identical non-empty sigs.

**F3 — It is not a node-count reduction vs today's query model.** Today's
`(lang,word,etym_id)` nodes already merge lines *by label*, unioning their
edges — which mixes distinct etymologies into one composite node (e.g.
`enm/-en`: 10 lines, mostly `etym_id=''`, become 1 node today but 7 sig-nodes).
Edge-set identity splits those. Net effect under the recommended rule:
**+538,518 nodes (+5.2%)** vs today, while vs the webapp's per-row candidates
it is a modest **−138,215 (−1.2%)**. The real trade-off is **correctness vs
compactness**: sig-nodes never show ancestry paths that no single entry
actually has; today's union nodes can.

**F4 — `parent_id` can be excluded from the signature safely.** Only 1,243
groups (0.2% of multi-line groups) group differently when parent_id is
included. Consistent with the proposal that edges should not point to
individual entries.

**F5 — Conflation must be scoped per (lang, word).** 147,584 non-empty sigs are
shared across different words (one sig covers 1,237 Finnish `-inen` surnames,
another 480 English `-ite` minerals…). Global conflation would merge distinct
lexemes into one node.

**F6 — Parent-side resolution behaves like today, with better targets.**
Edges reference parents by (word, parent_id). Under conflation the parent
etymology-entry is resolved from the parent word's lines: 63.7% of sampled
edges resolve to a unique sig, 9.8% fan out to several sigs (today they fan out
to several etym_id nodes — same behavior, more precise targets), and **26.5%
are dangling** (no matching entries row; those edges are silently dropped at
query time today as well — parked as TODO #2).

**F7 — POS must become a set on the node.** Conflated nodes can legitimately
span pos (noun+verb `father` share one etymology). 344,398 pos-spanning nodes
under the literal rule, 225,476 of them artifacts of F2.

## 6. Impact on the codebase (if implemented)

- **Schema:** new `etym_entries(id, lang, word, sig_hash)` + membership
  (etym_entry_id → source_ids). Edges would reference etym_entry ids on the
  child side; the parent side needs (parent_lang, parent_word, parent_id) →
  parent lines → sig. **Build-time resolution is impossible in the current
  single streaming pass** (a parent's lines may appear later in the dump) —
  so either a post-build migration pass, or query-time resolution through a
  sig map. A post-build migration that *adds* ids without touching the raw
  tables keeps full provenance and is reversible.
- **etylearn.py:** node identity in `bfs_ancestry` / `resolve_entry_nodes` /
  `get_parents` changes from (lang,word,etym_id) to etym_entry; `emit_dot`
  disambiguator (currently `etym_id`) becomes sig-based; `cmd_info`.
- **webapp.py:** `entry_candidates` groups rows by sig → one candidate per
  etymology-entry (label: pos set + parent summary); selection passes the
  etym_entry id instead of (source_id, etym_id).
- **make_lite.py:** closure nodes become sig nodes; `scan_dump` matches by
  (lang,word) only, so lite-dump line selection is mostly unaffected.
- **tests/examples:** `SourceAwareAncestryTests` encode per-line root
  semantics (those lines have *different* sigs, so they stay separate — but
  candidate-count assertions may change); `examples/*.md` files with embedded
  DOT and absolute SVG URLs, plus `examples/data/*.svg`, would need regeneration
  (`make_lite.write_examples` + `check_dot.py`).
- **Preserved:** pos (as a set), etym_id labels (as node attributes), source_id
  provenance (member list). **Lost:** nothing etymological, provided the
  signature excludes only ids/gloss.

## 7. Open design questions

1. Empty signatures: conflate or not? — **recommend: not** (F2).
2. Scope: per (lang,word) only? — **recommend: yes** (F5).
3. Signature contents: (parent_lang, parent_word, rel); exclude parent_id
   (F4) and gloss (annotation, not identity).
4. Parent fan-out: keep today's fan-out-to-all-matching behavior, or pick one?
5. Implementation route: post-build migration vs query-time resolution.
6. The 26.5% dangling parent refs — separate TODO (parked as TODO #2).

## 8. Recommendation

Feasible, with modifications. Conflate **only non-empty identical sigs**,
**scoped per (lang,word)**, signature = (parent_lang, parent_word, rel);
implement as a **post-build migration** that adds etymology-entry ids while
keeping the raw entries/edges tables (provenance + reversibility), then switch
query node identity. Expected effect: the 111,784 genuinely-identical groups
merge (plus `-éh₂` once TODO #1 lands), webapp candidates drop modestly
(−1.2%), and — the main gain — **no node ever unions edges of entries that
differ etymologically**. Decide the open questions in §7 before implementing;
happy to measure any specific variant rule exactly (the scripts make that a
~1-minute run).
