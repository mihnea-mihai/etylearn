# TODO

## Done (2027-01-02)

- **Inline `<ety:...>` etymologies on ety/etymon term args (hendō → gʰed-).**
  Module:etymon tree notation written right in the wikitext (e.g.
  itc-pro:hendō's `ine-pro:<alt:*gʰnédti><ety:af<*gʰed-><*-né-><*-ti<id:verb>>>`,
  user report: /ancestry?word=hendō&lang=itc-pro should point to
  ine-pro:gʰed-) is now parsed nested-aware (`split_term_mods`) instead of
  breaking the component loop on bracket artifacts: direct terms are
  recovered, and when the direct term does not resolve to an entry the
  inline tree is walked (stop-at-resolvable per branch, depth-capped)
  emitting fallback edges with the INLINE keyword's rel (user spec
  2027-01-02: scope = direct recovery + fallback only; rel = inline
  keyword). Build pass 2 hands extraction a resolver bound to the lookup
  (`extract_entry_tagged(obj, resolve)`); `resolve=None` keeps pure
  direct-only extraction. Full-dump scan: 29,495 lines / 78,659 arg
  occurrences (15,967 direct-resolvable, 39,845 inline-only ~ the hendō
  pattern, 22,847 neither). Lite-closure impact measured by rebuild diff:
  +16 edges, 0 removed. FULL DB REBUILD STILL PENDING (user runs it); the
  committed etym.lite.db/examples are stale until then — note the committed
  lite DB had already drifted 8 edges from a HEAD-code rebuild before this
  change (pre-existing, incl. 3 self-loops via the itc-ola→la lang
  fallback; the full DB has 88 self-loops — separate pre-existing issue,
  not fixed here). Scan scripts/reports: scratchpad/scan_inline_ety*.py
  (gitignored). 260 tests pass; 2 pre-existing failures
  (ReconstructionEntryScriptTests need the uncommitted
  scratchpad/list_reconstruction_entries.py).

## Done (Graphviz migration)

- Replaced Mermaid generation and browser rendering with Graphviz DOT and
  Viz.js. The CLI and JSON API now expose DOT source.
- Generated examples use Markdown with absolute `main`-branch SVG URLs and
  fenced DOT. SVGs live under `examples/data/`; lite sync compares both
  formats, and `check_dot.py` validates the DOT and local SVG files.
- Node labels use normal-size language + POS, large bold lemmas, and small
  italic glosses.
- Example regeneration requires the Graphviz `dot` executable on `PATH`.
- Verification: 234 tests pass, all 99 examples pass `check_dot.py`, and
  CLI/Viz.js SVG rendering smoke tests pass.

## Done (2026-12-28)

- **One main etymology ID per dump line.** Main ID = id of the first
  ety/etymon template with a non-empty `id`; one entries row per dump line;
  all of a line's edges remapped to that ID. `-éh₂`: 9 webapp candidates -> 3
  (`collective nouns` / `o-grade` / `zero-grade`). Only 230 dump lines had
  >1 template ID; every other line is unchanged. Full DB rebuilt.
  (Conflation investigation parked — see `etymology-entry-conflation.md`.)
- **Bare arg-2 ety/etymon components / `-éh₂ → *-h₂`.** Bare arg 2 is now
  parsed as the first component with default relation `derived`; consecutive
  non-colon components are included, while header-only and bracket-artifact
  serializations remain skipped. All 3 `-éh₂` sections have one resolved edge
  to `ine-pro/-h₂` (`parent_id='collective nouns'`). Full DB rebuilt:
  11,071,367 entries / 4,479,678 edges after the final integrated rebuild;
  77 tests and webapp checks pass.

## 1. (Done 2026-12-28) Add the missing `-éh₂ → *-h₂` etymology link (ety/etymon arg-2 component shape)

**Observed:** 2026-12-28 while listing the entries of
`Reconstruction:Proto-Indo-European/-éh₂` (see `logs/eh2_page_entries.txt`).

**Problem.** All 3 dump entries of that page have `etymology_text: "From *-h₂"`
and `ety`/`etymon` templates whose **arg 2 is the parent component itself**,
not a `:rel` marker, e.g.:

```json
{"name": "ety", "args": {"1": "ine-pro", "id": "collective nouns",
  "2": "*-h₂<id:collective nouns><pos:suffix originally used to form collective nouns, ...>",
  "pos": "suffix"}}
```

`extract_entry()` (etylearn.py, `ETY_TEMPLATES` branch) requires arg 2 to start
with `:`; otherwise the whole template is skipped. Net effect: node
`(ine-pro, -éh₂)` has **0 ascending edges** in the DB even though the target
`(ine-pro, -h₂, suffix, etym_id='collective nouns')` exists as an entry, and
every one of the page's entries says "From *-h₂".

**Impact (measured by full-dump scan, `scan_ety_arg2.py` → `logs/ety_arg2_scan.txt`):**

- 8,314 templates with the arg-2-component shape (5,158 `ety` + 3,156 `etymon`),
  on **5,447 dump lines / 4,656 distinct (lang,word)** — small but real.
- Top languages: la 1,301 · pl 1,064 · en 795 · pt 697 · grc 490 · ar 415 ·
  sa 342 · tl 312 · ine-pro 267.
- `-éh₂` is the single most-affected word (10 templates, tied with en `pog`),
  because all 3 of its entries carry the duplicated template pool.
- For contrast: 1,436,113 ety/etymon templates have a proper `:rel` marker in
  arg 2 and are parsed fine.
- The 423,099 arg2-**missing** ety/etymon templates were sampled
  (`sample_ety_arg2missing.py`): all are header-only section markers
  (e.g. `{"1":"en","id":"baked"}`, `{"1":"pt","nl":"1"}`) with no components
  in args 3+ — skipping them is correct, no action needed. (Kaikki numbers
  positional args contiguously, so arg2-missing implies no args 3+.)

**Resolution (2026-12-28).** Implemented in `etylearn.py`: when arg 2 does not
start with `:`, it is the first component (extraction starts at arg 2), with
default relation `derived` per Wiktionary's no-keyword convention. Consecutive
non-colon components are included; explicit `:rel` behavior is unchanged.
Arg2-missing/header-only templates remain skipped. `<id:...>` / `<pos:...>` /
`<t:...>` annotations still use `clean_term` / `referenced_id`. Nested/list
serializations that leave bracket artifacts are skipped rather than turned
into bogus word nodes (2,525 templates in `logs/arg2_candidates.txt`).

**Verification.** All 3 saved `-éh₂` lines generate the *identical* signature
`{(ine-pro, -h₂, collective nouns, derived)}` even though their raw template
lists differ (3 vs 4 vs 3 raw edges, different `child_id`s, duplicates). The
rebuilt full DB contains exactly one deduplicated edge per section, and each
section's BFS/webapp ancestry resolves to 2 nodes / 1 edge. The lite regression
build added exactly those 3 edges and removed none; 77 unit tests pass in the
final integrated state.
Directly relevant to the parked etymology-entry conflation proposal — see
`etymology-entry-conflation.md` (compare edge *sets*, ignoring `child_id` and
duplicates).

**Lite/example sync (done 2026-12-28).** Full `data.jsonl` builds now
automatically regenerate the lite dump, lite DB, and examples under the current
project root (`--no-sync-lite` opts out; limited runs are dry-runs). The sync
builds in a temporary directory and verifies dump coverage, full-depth
main/lite ancestry graphs, and byte-identical examples before publishing.
Latest verified state: main DB 11,071,367 entries / 4,479,678 edges; lite dump
80 lines; lite DB 80 entries / 177 edges; 53 closure nodes. All four trigger
graphs and example files match the main DB exactly; 77 tests and Mermaid
validation pass.

## 2. (Parked) Dangling parent references

Measured while investigating conflation (20,000 sampled edges): **26.5% of
edges point to a parent (word[, etym_id]) that has no matching entries row**;
`bfs_ancestry` silently drops those edges at query time. Pre-existing data
issue, independent of conflation — worth its own investigation someday
(normalization mismatches? referenced forms that have no lemma page?).
