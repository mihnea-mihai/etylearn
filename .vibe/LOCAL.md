# Local session tasks — integer-ids refactoring

## Done (2026-12-30 evening, local session: form_of upward-only + sync robustness)

- **form_of upward-only** (user spec: "exclude form_of when going down,
  keep only when going up"): bfs_descendants always skips rel 'form_of';
  bfs_ancestry keeps it; bfs_bidirectional down half inherits. Commit
  c329068. +6 tests. Query-time only — webapp needs restart to load.
  get_children/get_parents/cmd_info remain raw (flagged to user).
- **3 LiteSyncTests errors diagnosed as pre-existing** (A/B vs HEAD):
  caused by uncommitted webapp auto-append ('vind','nn') (user's 15:52
  /ancestry query); fixture DBs built from data.lite.jsonl lack 'nn'.
- **Sync robustness fix** (user spec: tests must not fail after adding
  a trigger; chose "skip unknown langs in sync"): make_lite
  ._resolve_trigger_lang warns+skips; compute_closure/write_examples use
  it; LiteSyncTests iterate resolvable_triggers only; new
  UnknownLangTriggerTests. Commit e7d60c7 (also commits the ('vind','nn')
  trigger line). Suite: 212 tests, 0 failures.
- **Lite sync re-run** against existing full DB so artifacts match
  TRIGGERS incl. vind/nn (data.lite.jsonl + vind_nn.md + etym.lite.db).

## Done (2026-12-30 afternoon, local session: form_of edge capture)

- **Task: capture the PIE wédōr → wódr̥ "collective of" edge** (user
  report: wédōr was a dead-end leaf in en:water's ancestry graph). Root
  cause: the link exists only as `senses[].form_of` — wédōr's line has no
  etymology templates, and pass 2 skipped template-less lines. User
  decision (asked via structured question): capture ALL form_of edges
  (sense-level + word-level) with rel `form_of`, excludable at query time.
- Implemented in etylearn.py (extract_entry + has_form_of/iter_form_of_targets
  helpers + relaxed pass-2 guard), webapp.py (`?exclude=` param on /ancestry
  + /api/ancestry), tests (+12: FormOfEdgeTests, FormOfBuildTests). Commit
  0024eac. Suite 205 tests / 0 failures, re-run OK post-build.
- Full DB rebuilt (498.6s): 9,175,921 edges (was 3,509,333). Lite sync:
  data.lite.jsonl 829 lines (was 761), 588 nodes, 96 examples; 17 example
  files changed. Verified: `wédōr --form_of--> wódr̥` in full + lite DBs
  and in CLI/webapp output; `--exclude-rels form_of` / `?exclude=form_of`
  removes it. Transitive reduction now prunes direct watōr→wódr̥
  (reachable via wédōr) — intended. wédōr→wédr̥ dangling (wédr̥ has no
  own entry; substring scans match nested form_of items — match the
  top-level "word" field when checking entry existence).
- Survey scripts + results committed in scratchpad/ (scan_form_of.py,
  form_of_full_survey.txt, form_of_lite_survey.txt).

## Done (2026-12-30, local session: test rewrite + full rebuild)

- **Task 1 — rewrite broken tests**: all 38 old-schema failures fixed in
  test_etylearn.py (commit 81d90e1, via sub-session). Rewritten to the
  integer source_id schema via the `_make_id_db()` helper; deleted as
  obsolete: GlossOverrideTests (5 tests, gloss_overrides removed) and 5
  query-time disambiguate_parent tests (covered by
  BuildTimeDisambiguationTests). Suite: **193 tests, 0 failures**
  (baseline was 203 tests / 38 failing). Latent observation (not fixed):
  bfs_ancestry/bfs_descendants do not validate edge endpoints against
  entries — a hand-built DB with dangling edges yields nonexistent
  source_ids in results. Unreachable via the two-pass build.
- **Task 2 — full dump build + verification**: `python build_db.py` from
  input/data.pruned.jsonl, 309s (pass 1: 131s, pass 2: 178s).
  5,162 langs / 11,071,367 entries / 3,509,333 edges / 10,561,260 glosses.
  Pass 2: 4,795,337 edges resolved, **1,096,598 dangling skipped**
  (~18.6% of all parent refs; lite dump was ~14.5%, old query-time drop
  on full dump was ~26.5%), 1,273,633 disambiguated at build.
  Lite sync auto-ran: data.lite.jsonl 761 lines, 544 closure nodes,
  96 examples (95 triggers + modren/enm), ALL with edges.
  Verified: CLI `ancestry Zeit --lang de` → 14 nodes / 13 edges
  (noun + surname separate nodes); suite re-run post-build 193 OK.

## Open tasks

### 4. Webapp tests for bidirectional graph (partially addressed)

The webapp shows a single combined `flowchart TD` graph (ancestors above,
queried node highlighted in middle, descendants below).
WebAppDisambiguationTests was rewritten for the new UI during the
2026-12-30 test rewrite, but dedicated coverage is still missing for:
- `ancestry_data()` returns `nodes`/`edges` counts (not
  `desc_nodes`/`desc_edges`)
- `render_ancestry_page()` renders single graph (not two sections)
- `bfs_bidirectional()` edge orientation (all parent→child)
- Root node highlighting (`classDef root` in Mermaid output)

### 5. Downward query CLI support (future)

`bfs_descendants()` and `get_children()` are implemented and tested. The
webapp uses them via `bfs_bidirectional()`. Consider adding:
- `etylearn.py descendants <word> --lang <lang>` CLI subcommand
- `etylearn.py graph <word> --lang <lang>` for the combined bidirectional view

## Reference: integer-ids schema/API (merged as 967005b)

### Schema
- `entries`: `source_id INTEGER PRIMARY KEY` + `line_no` + `byte_offset`
  (+ lang, word, pos, etym_id, gloss); `entry_source` table removed
- `edges`: `(child_source_id, parent_source_id, rel, gloss)` — integer
  endpoints, resolved at build time
- New index: `idx_entries_lookup ON entries(lang, word, etym_id)`

### API changes (old → new)
- `get_parents(conn, lang, word, etym_id, source_id)` → `get_parents(conn, source_id)`
- `get_children()` — new, `get_children(conn, source_id)`
- `bfs_ancestry(conn, (lang,word,etym_id,source_id), ...)` → `bfs_ancestry(conn, source_id_or_list, ...)`
- `bfs_descendants()` — new, mirrors bfs_ancestry downward
- `resolve_entry_nodes()` — removed, replaced by `find_entry_source_ids(conn, lang, word, etym_id)`
- `disambiguate_parent()` — removed (build-time `_disambiguate_at_build`)
- `entry_storage_ids()` — removed
- `emit_mermaid(root, order, edges, ...)` — takes `root_source_id`, looks up display via `get_entry_display()`
- `fetch_glosses(conn, order, overrides)` → `fetch_glosses(conn, order)`
- `fetch_dump_line()` — queries `entries` instead of `entry_source`
- `get_entry_info(conn, source_id)` — new
- `get_entry_display(conn, source_ids)` — new

### Semantic changes
- Each dump line is a separate graph node (de:Zeit noun vs surname are
  distinct nodes); `gloss_overrides` removed from webapp
- CLI `ancestry` starts BFS from ALL matching source_ids
- Mermaid node IDs include POS (e.g. `mother_en_female_parent_noun`)
- Test helper: `_make_id_db(entries, edges)` at end of test_etylearn.py
- New-test patterns: IntegerIdSchemaTests, BuildTimeDisambiguationTests,
  TwoPassBuildTests (end of test_etylearn.py)
