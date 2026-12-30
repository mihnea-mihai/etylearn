# Local session tasks — integer-ids refactoring (cloud session 2026-12-30)

## URGENT: Rewrite broken tests before next full DB build

**36 old tests are broken** (they construct the old text-based schema in
`setUp`). The new schema uses integer `source_id` PKs. Do NOT run a full
database build until tests are rewritten — the webapp and CLI depend on
the new schema and the old tests will give false confidence.

See "What needs to be done" section below for the full list.

## Recent additions (same branch)

- **Bidirectional webapp graph**: `bfs_bidirectional()` merges ancestry +
  descendants from one root into a single `flowchart TD` Mermaid graph.
  Ancestors at top, queried node (highlighted with `classDef root`) in
  middle, descendants at bottom. All edges oriented parent→child.
- **Closure table investigation**: `scratchpad/closure_size.py` measures
  transitive closure size on lite DB. Results: 4,720 entries (3.9× edges),
  32.8% reduction when excluding affix/prefix/suffix edges. Full DB
  extrapolation suggests depth-limited closure or recursive CTEs preferred.

## What was done (cloud session, branch `vibe/integer-ids-707d55`)

The entire graph schema was refactored from text-based node identifiers to
integer `source_id` identifiers. Core functionality is verified working
end-to-end on the lite dump (build → ancestry → info → sync_lite all pass,
28 new tests pass).

### Schema changes
- `entries`: `source_id INTEGER PRIMARY KEY` + `line_no` + `byte_offset`
  (merged old `entry_source` table into `entries`)
- `edges`: `(child_source_id, parent_source_id, rel, gloss)` — both endpoints
  are integer source_ids, resolved at build time
- `entry_source` table: **removed** (merged into `entries`)
- New index: `idx_entries_lookup ON entries(lang, word, etym_id)`

### Build process changes
- **Two-pass build**: Pass 1 streams dump → entries + in-memory lookup
  `{(lang, word): [(source_id, pos, gloss, etym_id), ...]}`. Pass 2 streams
  dump again → resolves each parent ref to source_id via lookup +
  `query_word_variants` fallback chain, disambiguates multi-match refs at
  build time, skips dangling refs.
- **Dangling refs skipped at build time** (~14.5% on lite dump, was ~26.5%
  silently dropped at query time on full dump)
- **Disambiguation at build time**: `_disambiguate_at_build()` uses same
  strategy as old `disambiguate_parent()` (etym_id → gloss similarity →
  POS → prefer noun → first by source_id)

### API changes (old → new)
- `get_parents(conn, lang, word, etym_id, source_id)` → `get_parents(conn, source_id)`
- `get_children()` — **new**, `get_children(conn, source_id)`
- `bfs_ancestry(conn, (lang,word,etym_id,source_id), ...)` → `bfs_ancestry(conn, source_id_or_list, ...)`
- `bfs_descendants()` — **new**, mirrors bfs_ancestry downward
- `resolve_entry_nodes()` — **removed**, replaced by `find_entry_source_ids(conn, lang, word, etym_id)`
- `disambiguate_parent()` — **removed** (moved to build time as `_disambiguate_at_build`)
- `entry_storage_ids()` — **removed** (no longer needed)
- `emit_mermaid(root, order, edges, ...)` — now takes `root_source_id`,
  looks up display info via `get_entry_display()`
- `fetch_glosses(conn, order, overrides)` → `fetch_glosses(conn, order)`
  (no more overrides — each source_id has its own gloss)
- `fetch_dump_line()` — now queries `entries` instead of `entry_source`
- `get_entry_info(conn, source_id)` — **new**
- `get_entry_display(conn, source_ids)` — **new**

### Semantic changes
- **Each dump line is a separate graph node.** de:Zeit noun and de:Zeit
  surname are now distinct nodes (was: shared node with gloss_overrides).
- `gloss_overrides` mechanism **removed** from webapp (no longer needed).
- CLI `ancestry` starts BFS from ALL matching source_ids (matches old behavior).
- Webapp still shows entry choice page for initial word lookup.
- Mermaid node IDs now include POS (e.g. `mother_en_female_parent_noun`).

## What needs to be done (local session)

### 1. Rewrite existing tests in `test_etylearn.py` (~32 broken tests)

The following test classes use the old schema and need rewriting:

- **AncestryQueryTests** — setUp creates old schema; update to use
  `_make_id_db()` helper (added at end of test file)
- **LatinDiacriticsFallbackTests** — same
- **GreekBreathingFallbackTests** — same
- **GmhKeepUmlautFallbackTests** — same
- **LetterSubstitutionFallbackTests** — same
- **SourceAwareAncestryTests** — tests old source_id filtering behavior
- **WebAppDisambiguationTests** — update for new webapp.py
- **WebAppRootGlossTests** — gloss_overrides removed; these tests are obsolete
- **GlossOverrideTests** — gloss_overrides removed; these tests are obsolete
- **DisambiguationTests** — `disambiguate_parent` removed; replaced by
  `BuildTimeDisambiguationTests` (already added)
- **EtymologyIdTests** — `entry_storage_ids` removed; update or remove
- **MermaidGlossTests** — `emit_mermaid` signature changed; update
- **ExampleWriteTests** — `write_examples` updated; verify
- **LiteSyncTests** — `compute_closure`/`scan_dump` updated; verify
- **EntrySourceTests** — `entry_source` table removed; update to check
  `entries.line_no`/`entries.byte_offset` instead
- **RebuildSentinelTests** — should still work
- **WebAppRebuildWarningTests** — should still work
- **WebAppAncestryPageTests** — update for new webapp.py

### 2. Full dump build + verification

```
python build_db.py  # full rebuild with new schema (~10 min for two passes)
python make_lite.py # verify lite sync with new schema
```

Check:
- Dangling ref rate on full dump (expected ~26.5% based on TODO #2)
- Build time (two passes = ~2x I/O, but pass 2 is simpler)
- Memory usage of in-memory lookup dict (~2-4 GB expected for 11M entries)
- All 95 example graphs generate correctly

### 3. New tests already added (28 tests, all passing)

- `IntegerIdSchemaTests` — get_parents/get_children/bfs/find_entry_source_ids/
  get_entry_info/get_entry_display/fetch_glosses/emit_mermaid/transitive_reduction
- `BuildTimeDisambiguationTests` — _resolve_parent_at_build/_disambiguate_at_build
- `TwoPassBuildTests` — end-to-end build with new schema, dangling ref skipping,
  edge resolution

Helper: `_make_id_db(entries, edges)` at end of test file creates in-memory
DB with new schema.

### 4. Webapp tests for bidirectional graph

The webapp now shows a single combined `flowchart TD` graph (ancestors above,
queried node highlighted in middle, descendants below). The following need
test coverage:
- `ancestry_data()` returns `nodes`/`edges` counts (not `desc_nodes`/`desc_edges`)
- `render_ancestry_page()` renders single graph (not two sections)
- `bfs_bidirectional()` edge orientation (all parent→child)
- Root node highlighting (`classDef root` in Mermaid output)
- Old `WebAppDisambiguationTests`, `WebAppRootGlossTests`,
  `WebAppAncestryPageTests` need rewriting for the new single-graph UI

### 5. Downward query CLI support (future)

`bfs_descendants()` and `get_children()` are implemented and tested. The
webapp uses them via `bfs_bidirectional()`. Consider adding:
- `etylearn.py descendants <word> --lang <lang>` CLI subcommand
- `etylearn.py graph <word> --lang <lang>` for the combined bidirectional view

## Local session note (2026-12-30, webapp-TRIGGERS feature session)

- Re-applied the webapp→TRIGGERS auto-append feature on the integer-ids
  code (marker in make_lite.py TRIGGERS + webapp.record_queried_trigger +
  WebAppRecordTriggerTests, 8 tests). Verified: full suite 203 tests,
  38 failing = exactly the pre-existing old-schema set measured at
  baseline (195 tests, 6 failures + 32 errors) — zero new failures;
  make_lite.py md5 identical before/after the suite (HTTP-test pollution
  guards in WebAppRebuildWarningTests/WebAppAncestryPageTests).
- Tasks 1/2/4/5 above remain OPEN (test rewrite, full build, bidirectional
  webapp tests, descendants CLI). Measured baseline for task 1: 38 failing
  tests, not ~32.
- Local input/etym.db is a stale pre-integer-ids build; rebuild only after
  task 1. Backup of the superseded local line (5-field node refactor +
  earlier feature version): branch vibe/5field-node-identity (local only).
