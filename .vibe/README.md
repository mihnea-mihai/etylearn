# etylearn — project breadcrumbs

## Session note (2027-01-02, local: Wiktionary special lang code aliases — committed, pushed)

- Fetched https://en.wiktionary.org/wiki/Wiktionary:List_of_languages/special,
  parsed 742 special language codes (la-lat, en-US, de-AT, etc.) with their
  parent languages. Saved full table as `input/wiktionary_special_languages.csv`
  and 411 resolved code→parent_code aliases as `input/lang_code_aliases.csv`.
- Added `LANG_ALIASES` dict + `lang_fallback_chain()` to etylearn.py. Fallback
  is transitive (la-eme → la-med → la) and cycle-safe. Original lang always
  tried first; fallbacks only kick in on zero results.
- Integrated into `_resolve_parent_at_build` (build time) and `resolve_entry_word`,
  `find_entry_source_ids`, `find_first_entry_source_id` (query time).
- All 239 tests pass. Commit e0f052b.
- **ro:seară → la:sera disambiguation NOT fixed** (user decision: leave as is).
  The correct Late Latin sēra noun entry doesn't exist in the dump; the 3 la:sera
  candidates are noun "bar/bolt" (from serō), adj "inflection of sērus", adj
  "ablative of sērus". POS-match tier picks the noun (wrong). Fixing would need
  etymology_text mining for disambiguation hints (e.g. "sērus" in child's text).

## Session note (2027-01-01, local: full DB rebuild + lite sync — committed, not pushed)

- Rebuilt `input/etym.db` from `input/data.pruned.jsonl`: 11,121,531 lines,
  5,162 langs, 11,071,367 entries, 9,093,444 edges (5,666,588 form_of).
  Pass 2 resolved 9,409,783 edges, skipped 1,112,918 dangling refs,
  disambiguated 1,636,260, and suppressed 1,120,576 secondary affixes.
  la:carnem 2914940 now correctly points form_of -> 182590, completing the
  previously pending 4d199e9 rebuild.
- Graphviz 16.1.3 is installed at `C:\Program Files\Graphviz\bin` but was not
  on the default PATH. The main build succeeded; only its first post-build
  lite sync failed for that reason. Re-running `python make_lite.py` with
  `export PATH="/c/Program Files/Graphviz/bin:$PATH"` completed the sync;
  no second full build was needed.
- Final artifacts include webapp-added `seară`/`ro`: 100 triggers (74 render,
  26 skip), 548 closure nodes, 793 lite dump lines/entries, 1,206 lite edges,
  and exactly 74 Markdown + 74 SVG examples. The 52 deleted files are exactly
  the 26 render=false .md/SVG pairs.
- Commit 6d9bb4b aligns `logs/verify_lite.py` with single-root example
  semantics. Commit 2335082 keeps source-aware test fixtures independent of
  the intentionally reduced single-root lite closure.
- Final checks: `logs/verify_lite.py` 100/100 PASS; `check_dot.py` 75/75 OK
  (74 examples + architecture.md); full suite 239 tests OK; webapp status
  responsive with no rebuild sentinel. Parser fixes for audited BAD graphs,
  parked inh+ analysis, and on-hold etymology_links work remain untouched.

## Session note (2026-12-31, cloud: triggers.json refactor + example audit — committed, not pushed)

- **TRIGGERS moved out of make_lite.py into `triggers.json`** (repo root).
  Format: list of `{"word": ..., "lang": ..., "render": ...,
  "reason": ...}` objects. The initial refactor preserved all 99
  (word, lang) pairs byte-exact with render=true/reason=""; the follow-up
  audit now marks 26 OK entries render=false/reason="all good" and keeps 73
  BAD entries render=true with specific evidence-backed reasons. `reason`
  defaults to "" in `load_triggers`; webapp auto-appends set
  reason="webapp-queried" (`webapp.TRIGGER_AUTO_REASON`) and render=true.
  Dedup never overwrites an existing entry's render/reason.
- **render semantics (user spec)**: render=false skips example .md/SVG
  generation only — the trigger still contributes its full ascendant closure
  to the lite dump (compute_closure ignores the flag). Any pre-existing
  example file for a render=false trigger is removed as stale on the next
  sync.
- **Mechanism changes**: `make_lite.load_triggers(path)` reads the JSON
  (render defaults to true when missing); module-level `TRIGGERS` is a list
  of dicts, with iteration sites updated in make_lite, tests,
  logs/verify_lite.py, and scratchpad/preflight_triggers.py. Webapp uses
  `webapp.TRIGGERS_PATH` and JSON parse/append/re-serialize with dedup on
  word+lang (ensure_ascii=False, indent=2).
- **Example audit (current)**: all 99 graphs were compared with root and
  ancestor `etymology_text`, raw/reduced edges, and terminal templates.
  Result: **26 OK / 73 BAD**. Full table, evidence, recurring root causes,
  and judgment calls are in `scratchpad/example_audit.md`;
  `scratchpad/audit_examples.py` regenerates raw evidence and
  `scratchpad/review_examples.py` validates/applies the exact classification.
  Direct root shortcuts supported by source templates and uncertainty alone
  were not treated as failures; concrete contradictions and unresolved
  explicit ancestry were.
- **Artifacts**: committed `examples/*.md` were intentionally NOT regenerated
  in this cloud session. The next lite sync will remove the 26 OK examples
  and retain the 73 BAD examples; all 99 triggers still contribute closure.
- **Verification**: 239 tests OK after the audit with user-local Graphviz
  2.42.4; raw audit regeneration covered 99 triggers with 0 errors; JSON
  validation confirmed unchanged pair order, 26 `all good`, and 73 nonempty
  BAD reasons. check_dot.py passed all 99 existing examples + architecture.md.
  Webapp append/dedup smoke tests passed.
- **Scope**: audit metadata only; no graph construction or parser code was
  changed. The original de:groß wrong-parent issue is documented as BAD but
  NOT fixed.
- **Local follow-up**: completed 2027-01-01; see the session note above and
  `.vibe/LOCAL.md`. Parser fixes for the documented BAD classes remain open.

## Cloud session: Graphviz setup without root (2026-12-31, verified working)

Cloud sandboxes lack Graphviz. This procedure installs it user-locally via
`apt download` + `dpkg -x` (no root needed). Verified: **all 234 tests pass**
including LiteSyncTests byte-identity and ExampleWriteTests.

```bash
# 1. Set up user-writable apt directories
mkdir -p /tmp/apt/lists/partial /tmp/apt/cache/archives/partial
APT_OPTS="-o Dir::State::Lists=/tmp/apt/lists -o Dir::Cache=/tmp/apt/cache"

# 2. Update package lists and download graphviz + ALL recursive deps (~72MB, ~102 packages)
apt $APT_OPTS update
cd /tmp && apt $APT_OPTS download $(apt $APT_OPTS depends graphviz \
  --recurse --no-recommends --no-suggests --no-conflicts --no-breaks \
  --no-replaces --no-enhances 2>/dev/null | grep '^\w' | sort -u)

# 3. Extract all .deb files
mkdir -p /tmp/graphviz-local
for f in /tmp/*.deb; do dpkg -x "$f" /tmp/graphviz-local/; done

# 4. Generate the plugin config (critical step — without it, "Format: svg not recognized")
export LD_LIBRARY_PATH=/tmp/graphviz-local/usr/lib/x86_64-linux-gnu:/tmp/graphviz-local/lib/x86_64-linux-gnu:$LD_LIBRARY_PATH
cd /tmp/graphviz-local/usr/lib/x86_64-linux-gnu/graphviz && /tmp/graphviz-local/usr/bin/dot -c
cp config6a config6

# 5. Put dot on PATH
export PATH=/tmp/graphviz-local/usr/bin:$PATH

# 6. Verify
dot -V  # should print "dot - graphviz version 2.42.4 (0)"
echo 'digraph { a -> b; }' | dot -Tsvg | head -5  # should output SVG
```

**Known limitation**: SVGs render ~39% wider than committed artifacts (956pt vs
688pt for go_en) because the sandbox lacks Helvetica/s proper fonts. The
byte-identity tests still pass (main and lite DBs render consistently with
the same font metrics). The committed SVGs were generated on a machine with
proper fonts. viz.js via npm (`npm install @viz-js/viz` in a local dir) is an
alternative that bundles its own font metrics (~5% width difference) but
requires modifying `render_dot_svg` to shell out to a Node wrapper.

## Current state (Graphviz migration)
- **Edge orientation (user spec 2026-12-31)**: all BFS functions return edges
  as `(parent_source_id, child_source_id, rel)` — arrows point from ancestor
  to descendant. `emit_dot` defaults to `rankdir=TB` (ancestors on top).
  The DB `edges` table still stores `(child_source_id, parent_source_id, rel)`;
  only query-time/rendering orientation changed. Webapp output unchanged
  (it already used this convention via `bfs_bidirectional`).
- **Rendering changed from Mermaid to Graphviz**: `emit_dot()` produces DOT;
  the CLI and webapp API expose `dot` instead of `mmd`; the webapp renders
  through pinned Viz.js; `render_dot_svg()` uses the Graphviz `dot` executable.
- **Examples**: every trigger publishes one `.md` file with an absolute
  `raw.githubusercontent.com/.../main/examples/data/` image URL and a fenced
  DOT block. SVGs live under `examples/data/`; main/lite sync compares both
  formats byte-for-byte. `check_dot.py` replaces `check_mmd.py`;
  `architecture.md` remains self-contained.
- **Node labels**: language + POS are 10pt, lemmas are 16pt bold, and glosses
  are 8pt italic using Graphviz HTML-like labels.
- **Dependency**: example regeneration and tests that render SVG require
  Graphviz on `PATH`. Browser rendering uses Viz.js from a CDN and does not
  require server-side Graphviz.
- **Verification (updated 2027-01-01)**: 239 tests pass; all 74 current
  renderable examples plus `architecture.md` pass `check_dot.py`;
  `logs/verify_lite.py` passes 100/100 against the local full DB.

## Session conclusion (2026-12-30 evening, "No-edge m template fallback" local session — NO code changes)

**User report (scamnum/la): "if no edges are found, m templates should be taken
into consideration" — retracted by the user ("my bad").** The report assumed
`{{m}}` mention templates appear in etymology_templates; kaikki does not
extract them there — they surface only via **etymology_links**, which the
prune schema drops entirely. Session was investigation + coordination only;
nothing implemented, no rebuild run. Verified findings (la:scamnum
source_id 2608585 has 0 edges — its inh parents *skaβnom/*skabʰ-no-m are not
in the dump; PIE skabʰ- = source_id 8374034 does exist; 2,871,251 dump lines
carry etymology_links; cognate-link risk via sa:स्कम्भ) plus the open design
decisions for a possible future etymology_links fallback are recorded in
.vibe/LOCAL.md (PENDING ON HOLD section, which supersedes the ossum session's
assumption that this session would ship the fallback). Survey script committed
at scratchpad/survey_etym_links.py.

## Session conclusion (2026-12-30, "la:ossum etymology link" local session — NO code changes)

**User report:** template `{{ety|la|:from<text:variant of>|os<id:bone>|text=+}}` —
"la:ossum should point to la:os". **Resolution: concluded without changes** —
user confirmed (2026-12-30) they were checking live Wiktionary, which is ahead
of the local Dec 19 kaikki dump; per the current dump the link is solved by the
"No-edge m template fallback" session's etymology_links fallback (user decision).
This session was investigation + coordination only.

Findings worth keeping:
- **The `ety` `:from<text:...>` / `<id:...>` template shape already parses and
  resolves correctly.** Synthetic check: `extract_entry_tagged` on
  `{name:'ety', args:{'1':'la','2':':from<text:variant of>','3':'os<id:bone>','text':'+'}}`
  yields `('la','ossum','','la','os','bone','derived',None)`, and
  `_resolve_parent_at_build` with parent_id='bone' filters to the correct entry.
  No parser change needed for this shape.
- **la:ossum (data.jsonl line 4703147) has NO etymology_templates** — only
  `etymology_text: "Popular variant of os."` + `etymology_links: [["os","os#Latin"]]`.
  The prune schema drops `etymology_links` entirely (0 occurrences in
  data.pruned.jsonl) and the pass-2 build guard skips template-less/no-form_of
  lines — both must change for any links-based fallback (owned by the
  m-fallback session).
- **la:os has two entries**: etym_id 'bone' (source_id 6116) and 'mouth'
  (source_id 6115). Dump links carry no `<id:bone>` annotation, so a fallback
  edge (la,ossum)->(la,os) resolves to 2 candidates and relies on build-time
  disambiguation (gloss similarity should pick 'bone'; ossum gloss "bone (dead);
  kernel, stone (of a nut, fruit)"). Good test case for the fallback session.
- **Known issue (unassigned): variety-code parent refs dangle.** 149 `la-cla:`
  refs in the pruned dump, 0 `la-cla` entries (e.g. la:retundus, data.jsonl line
  8967123, has `ety` arg3 `la-cla:rotundus`; edge extracted but dropped at
  build). Candidate fix: map variety codes (la-cla) to base lang (la) at
  extraction or resolution. Reported to the m-fallback session; not claimed
  by anyone yet.

---

## Session conclusion (2026-12-30, integer-ids cloud session — MERGED)

**Branch `vibe/integer-ids-707d55` merged to main** (merge commit `967005b`).

### What this session shipped
- **Integer `source_id` graph schema**: `entries.source_id INTEGER PRIMARY KEY`
  (merged old `entry_source`); `edges(child_source_id, parent_source_id, rel, gloss)`.
  Two-pass build with in-memory lookup, build-time disambiguation, dangling
  refs skipped (~14.5% on lite dump).
- **Bidirectional queries**: `get_parents`/`get_children`/`bfs_ancestry`/
  `bfs_descendants`/`bfs_bidirectional` — all source_id-based.
- **Webapp**: single combined `rankdir=TB` graph — ancestors above, queried
  node (thick-border highlight) in middle, descendants below.
- **28 new tests** (`IntegerIdSchemaTests`, `BuildTimeDisambiguationTests`,
  `TwoPassBuildTests`).
- **Closure investigation** (`scratchpad/closure_size.py`): lite DB closure =
  4,720 entries (3.9× edges), 32.8% smaller without affix/prefix/suffix edges.

### Follow-up done by local session (same day)
- Test rewrite for old-schema tests (`81d90e1`)
- Full DB rebuild with new schema (`a0ef3c1`)
- Webapp-to-TRIGGERS auto-append re-applied (`607e5ca`)
- See `.vibe/LOCAL.md` for any remaining items.

---

## What this is
Derive etymological relationships + full word ancestry from the Wiktionary
dump (kaikki.org JSONL) and render ancestry as Graphviz DOT/SVG diagrams.
SQLite graph index + CLI + webapp.

## Pipeline (see architecture.md for diagram)
`unzip_dump.py` → `make_pruned.py` → `build_db.py` → `make_lite.py`
- **unzip**: raw .gz → `input/data.jsonl` (~26.6 GB, gitignored)
- **prune**: `data.jsonl` → `input/data.pruned.jsonl` (~4.15 GiB, gitignored).
  Fields kept are driven dynamically by `specs/dump-lite.schema.jsonc`.
- **build**: `data.pruned.jsonl` → `input/etym.db` (~1.07 GB, gitignored).
  `build_db.py` is a thin wrapper over `etylearn.py build`.
- **lite**: computes ascendant closure of TRIGGERS (100 word/lang pairs),
  copies matching lines byte-identically → `input/data.lite.jsonl` (committed,
  793 lines). Builds `etym.lite.db` + `examples/*.md`. Auto-syncs after full
  builds unless `--no-sync-lite`.
- **webapp**: `webapp.py` queries `etym.db`, serves ancestry graphs + pruned
  JSON at `/ancestry`. Warns when a DB rebuild is in progress (sentinel file).

## Key technical decisions
- **Integer source_id graph (2026-12-30, branch `vibe/integer-ids-707d55`).**
  Schema refactored from text-based nodes to integer source_ids. `entries`
  has `source_id INTEGER PRIMARY KEY` (merged old `entry_source`); `edges`
  is `(child_source_id, parent_source_id, rel, gloss)`. Two-pass build:
  pass 1 builds entries + in-memory lookup, pass 2 resolves parent refs to
  source_ids with build-time disambiguation. Dangling refs skipped at build
  time. Each dump line is a separate graph node (no more shared
  (lang,word,etym_id) nodes). `get_parents`/`get_children`/`bfs_ancestry`/
  `bfs_descendants` all take source_id(s). See `.vibe/LOCAL.md` for the
  test rewrite needed. **Merged to main as 967005b (2026-12-30); test
  rewrite + full DB rebuild both completed 2026-12-30 (see Current state).**
- **Star-style edges + query-time recursion.** Templates repeat the entry lang
  as arg 1; direct edges stored, true chain reconstructed at query time via
  BFS + transitive reduction. Tree JSON parsing was dropped (~40% malformed).
- **One main etymology ID per dump line.** First ety/etymon template with
  non-empty `id` wins; all of a line's edges get that child_id.
- **Bare arg-2 ety/etymon** (no `:rel` marker) → parsed as first component
  with default relation `derived`. Bracket-artifact serializations skipped.
- **Affix/base roles.** `af`/`suffix`/`prefix`/`confix` etc. distinguish
  `affix` from `affix-base` via inline/`typeN` overrides and hyphenation.
- **Diacritic-insensitive lookup.** Fallback chain: exact → per-lang
  normalized → per-lang letter substitutions (query-time only; exact
  always wins first, later tiers never reorder earlier ones).
  STRIP_DIACRITICS_LANGS (16 langs, Mn marks are notation),
  STRIP_MARK_CODEPOINTS (ru/uk/be/bg: stress acutes only),
  KEEP_MARK_CODEPOINTS (gmh: drop all marks EXCEPT umlaut U+0308 —
  umlaut is contrastive in Middle High German; user spec 2026-12-29),
  LETTER_SUBSTITUTIONS (gmh/goh: ȥ→z, Ȥ→Z — letter equivalences Unicode
  does not encode as decompositions; EXTENDABLE per-lang dict, add pairs
  as found, measure conflation first), grc keeps tonos+breathings.
  Unsafe langs pinned in tests: ar sh lt ro yo sa.
- **Build performance.** BATCH=500000, PRAGMA journal_mode=MEMORY,
  synchronous=OFF, cache_size=-200000 (build-time only). ~15 min → ~5 min.
- **entry_source table** stores (source_id, line_no, byte_offset) into the
  pruned dump; webapp fetches original JSON via seek+readline (~0.1 ms).
  Replaces the old entry_json text store.
- **Cognate templates excluded** (cog/ncog/doublet/dbt) — not ancestry.
- **form_of linkage captured as rel `form_of`** (user spec 2026-12-30:
  capture ALL, exclude at query time if needed). Sense-level
  (`senses[].form_of`) and word-level `form_of` both yield edges; parent
  lang = entry lang, no etym_id, sense gloss as edge gloss, dedup by
  normalized parent word, self-refs skipped. Motivating case: ine-pro
  wédōr → wódr̥ "collective of" exists ONLY as sense-level form_of (no
  etymology templates), so pass 2's old template-only guard skipped it.
  Pass-2 guard is now `not etymology_templates and not has_form_of(obj)`.
  Exclusion: CLI `--exclude-rels form_of`; webapp `?exclude=form_of`
  (comma-separated) on /ancestry + /api/ancestry; BFS functions take
  `exclude_rels`. Full-dump survey (scratchpad/scan_form_of.py):
  5,727,349 sense-level + 3,491 word-level form_of lines, mostly
  inflection (1.2M "inflection of", 700k "plural of"); 12 "collective
  of". NOTE: substring scans for entry existence must match the
  top-level "word" field — `"word": "wédr̥"` also matches nested
  form_of items (wédr̥ has NO own entry; wédōr→wédr̥ is dangling).
- **form_of is UPWARD-ONLY** (user spec 2026-12-30): bfs_descendants
  always skips rel 'form_of' (plus exclude_rels); bfs_ancestry keeps it.
  bfs_bidirectional inherits this for its down half — lemma pages no
  longer drown in inflected forms. Query-time only (no rebuild; webapp
  restart needed to load). get_children/get_parents/cmd_info stay raw.
  SUPERSEDED by the DOWNWARD_ALLOWED_RELS allowlist below (the form_of
  skip is subsumed — form_of is simply not an allowed downward rel).
- **Downward rel allowlist** (user spec 2026-12-30): bfs_descendants
  follows ONLY DOWNWARD_ALLOWED_RELS = {inherited, derived, borrowed,
  learned borrowing, semi-learned borrowing, root, back-formation,
  calque, partial calque} — "inh/bor/der and similar, and ety/etymon;
  no affix family, no compound, etc". Bare ety/etymon edges are stored
  as rel 'derived' (ETY_DEFAULT_REL) so they are covered; ety:af /
  ety:com edges carry affix/compound rels and are excluded like all
  affix/compound edges (user chose rel-allowlist over tracking source
  templates). Upward (bfs_ancestry) keeps ALL rels; exclude_rels
  applies on top; get_children/get_parents/cmd_info stay raw.
  Query-time only, no rebuild.
- **Lite sync skips triggers with unknown langs** (user spec
  2026-12-30): make_lite._resolve_trigger_lang warns + returns None;
  compute_closure + write_examples skip such triggers (symmetric with
  unknown-word skip). Adding a webapp-queried trigger can never crash
  the sync or break LiteSyncTests (fixture DBs are built from
  data.lite.jsonl and lack most langs). LiteSyncTests iterate only
  resolvable triggers (resolvable_triggers helper).

## Session note (2026-12-30, local session: webapp→TRIGGERS feature)
- **Feature (re-applied on integer-ids main)**: every `/ancestry` and
  `/api/ancestry` query attempt (successful, ambiguous, or failed) appends
  its (word, lang) pair to the trigger list. SUPERSEDED 2026-12-31: the list
  now lives in `triggers.json` (see session note at top); appends go there
  as `{"word", "lang", "render": true}` objects via JSON
  parse/append/re-serialize, dedup on word+lang.
- **Verified**: 8/8 `WebAppRecordTriggerTests`; both HTTP test classes pass
  with `MAKE_LITE_PATH` temp-copy guards (make_lite.py md5 identical
  before/after the full suite — no test pollution). Full suite: 203 tests,
  same 38 pre-existing old-schema failures as baseline, zero new.
- **Divergence handled**: this feature + the vindr session's 5-field node
  refactor were first built on the old schema (local line); when the cloud
  integer-ids refactor reached origin/main first, the user chose "remote
  wins". The old line is preserved on local branch
  `vibe/5field-node-identity` (43215d4, not pushed). The feature was
  re-implemented on the integer-ids code in this session.
- **Local DB rebuilt** (2026-12-30 ~11:53): the stale old-schema
  `input/etym.db` was replaced with an integer-ids build from
  `data.pruned.jsonl`; lite sync ran automatically. Details in Current
  state below.

## File organization
- Root: pipeline scripts + `etylearn.py` (core engine) + `webapp.py` +
  `logsetup.py` (shared logging) + `test_etylearn.py` + `check_dot.py`
  + schema tools (`make_lite_schema.py`, `validate_lite_schema.py`, `make_jsonc.py`)
- `scratchpad/`: one-off analysis/scan/bench scripts (not part of the flow)
- `logs/`: log output + `verify_lite.py` / `verify_fetch.py` (reusable verifiers)
- `specs/`: JSON schemas + JSONC sketches (dump.schema, dump-lite.schema)
- `examples/`: Markdown with absolute SVG URLs, fenced DOT, pruned JSON, and `data/*.svg`
- `input/`: gitignored except `data.lite.jsonl` and `.gitkeep`

## Current state (2027-01-01, form_of lemma disambiguation shipped + rebuild verified)

- **User report**: la:carnem (acc. sg. of carō) had its form_of edge
  pointing at la:caro source_id 182591 ("dative/ablative singular of
  caros" — itself an inflected form) instead of 182590 (the "flesh,
  meat" lemma). Root cause: ref "carō" normalizes to "caro" matching 3
  entries; build-time gloss similarity scored the inflection glosses
  higher (0.167/0.125 vs 0.0 for the lemma) because inflection glosses
  resemble each other.
- **Fix** (commit 4d199e9; user decision: form_of edges ONLY, rebuild
  batched later): `_disambiguate_at_build` gained a tier between etym_id
  match and gloss similarity — for rel == form_of, prefer candidates
  that are not themselves form_of entries (pass-1 lookup tuples gained a
  5th `is_form` element via `has_form_of`). Falls through when all
  candidates are forms; multiple non-forms continue to gloss similarity;
  other rels keep the old ordering. Tradeoff: a lemma that itself
  carries form_of ("alternative form of") is flagged is_form and loses
  the preference.
- **Tests**: +5 FormOfLemmaDisambiguationTests incl. an end-to-end
  two-pass build of the carnem scenario. Suite: **230 tests, 0
  failures**.
- **Full rebuild DONE 2027-01-01**: `input/etym.db` now stores carnem
  2914940 -> 182590. Final DB: 9,093,444 edges / 5,666,588 form_of;
  pass 2 disambiguated 1,636,260 refs. Full suite: 239 tests OK. Details
  in `.vibe/LOCAL.md` and the top session note.
- **Session concluded 2026-12-30**: commits 4d199e9 + 753bbe9 are on
  origin/main (pushed by the ossum session's conclude push,
  3f2daa5..4f2d471). Uncommitted at conclusion: the webapp-auto-appended
  TRIGGERS in make_lite.py (carne/os/scaun ro, bʰer- ine-pro) and the
  inh+ session's scratchpad files — not this session's work, left
  untouched.

## Current state (2026-12-30 evening, downward rel allowlist shipped)
- **DOWNWARD_ALLOWED_RELS allowlist shipped** (this session):
  bfs_descendants follows only {inherited, derived, borrowed, learned
  borrowing, semi-learned borrowing, root, back-formation, calque,
  partial calque}; everything else (form_of, affix family incl. -base
  variants, compound, surface analysis, blend, clipping) is not
  followed going down. Subsumes the form_of always-skip — folded into
  one rule as coordinated with the merge session. Upward unchanged;
  webapp lower half inherits via bfs_bidirectional. Query-time only —
  no rebuild; **webapp restart needed to load**.
- **Verified on the rebuilt full DB**: en:water (noun, source_id
  4258121) downward depth 3 went from 180 nodes / 186 edges (97
  compound, 41 affix-base, 18 suffix-base, 7 prefix-base, 5 blend,
  1 surface analysis, 9 derived, 8 borrowed) to **8 nodes / 10 edges
  (6 derived, 4 borrowed)**. Upward unchanged (22 edges incl.
  inherited/root/affix/form_of); CLI `ancestry water --lang en`
  renders the full chain incl. *wédōr.
- **Tests**: suite **225, 0 failures** (was 220; +5:
  DownwardAllowlistTests x4 — allowed rels followed down, excluded
  rels kept up, exclude_rels on top of allowlist, bidirectional
  down-filtered/up-kept; DownwardAllowlistWebappTests x1 — compound
  visible above the root only in the webapp graph).
  IntegerIdSchemaTests' compound-edge BFS expectations updated to the
  allowlist semantics (motherfucker no longer reached downward).

## Current state (2026-12-30 evening, MERGE: form_of line + secondary-affix suppression line integrated)
- **Merge in progress → completed this session** (user decision: "merge
  now, then conclude"): local main (7 form_of commits 0024eac..ff47ba0)
  merged with origin/main (6 commits 33a7ecd..09b3fdc, cloud session's
  secondary-affix suppression made UNCONDITIONAL + conclusion commits).
  Merge-base a7438e0. The "Downward etymology edges" session (same
  checkout) confirmed zero uncommitted edits and made no git ops during
  the merge; its downward rel-allowlist spec (locked with user) is
  implemented in ITS session after this one concludes — its allowlist
  subsumes the form_of always-skip.
- **Conflict resolution**: form_of extraction moved into
  `_extract_entry_impl` with sentinel tags `(-1, False)` (no template,
  never affix-family → suppression never skips form_of edges);
  pass-2 guard keeps `not etymology_templates and not has_form_of(obj)`
  alongside remote's `extract_entry_tagged` + primary_affix_tpl
  suppression; both test classes kept. Remote's cloud-written
  SecondaryAffixSuppressionTests had a latent Windows bug (open SQLite
  conn + TemporaryDirectory cleanup → WinError 32; Linux never hits
  it): fixed helper-only (`_build` returns db path, `_parent_rels`
  opens/closes per call), no test-body edits.
- **Suite on merged code: 220 tests, 0 failures** (212 + 8 remote).
- **Full DB rebuild on merged code ran** (build-time extraction changed
  on both lines) + lite auto-sync; artifacts regenerated fresh.
  Post-rebuild verification + suite re-run before the merge commit.

## Current state (2026-12-30 evening, form_of upward-only + sync robust to new triggers)
- **form_of upward-only shipped** (commit c329068): bfs_descendants
  always skips rel 'form_of'; bfs_ancestry keeps it. +6 tests
  (FormOfDirectionTests, FormOfWebappDirectionTests). Query-time only.
- **Sync robust to new triggers** (commit e7d60c7): unknown-lang
  triggers are warned+skipped in compute_closure/write_examples;
  LiteSyncTests iterate resolvable triggers only. +1 test
  (UnknownLangTriggerTests). Suite: **212 tests, 0 failures** (the 3
  LiteSyncTests errors caused by the auto-appended ('vind','nn')
  trigger are fixed; proven pre-existing via A/B against HEAD).
- **('vind','nn') committed** in make_lite.py TRIGGERS (user's 15:52
  webapp query; kept so added triggers don't break tests). Lite sync
  re-run against the existing full DB to pull vind/nn + closure into
  data.lite.jsonl and generate vind_nn.md (see artifacts commit).

## Current state (2026-12-30 afternoon, form_of edges captured + full rebuild done)
- **form_of capture shipped** (commit 0024eac): all sense-level + word-level
  form_of linkage now builds edges with rel `form_of`; query-time exclusion
  via existing `exclude_rels` (CLI `--exclude-rels`, webapp `?exclude=`).
  +12 tests (FormOfEdgeTests, FormOfBuildTests). Suite: **205 tests, 0
  failures**, re-run OK post-build.
- **Full DB rebuilt** (`python build_db.py`, 498.6s: pass 2 353.6s — form_of
  processing roughly doubled pass 2 vs the 178s baseline): 5,162 langs /
  11,071,367 entries / **9,175,921 edges** (was 3,509,333; +5.67M mostly
  form_of). Pass 2: 10,461,979 refs resolved, 1,181,298 dangling skipped,
  1,870,923 disambiguated.
- **Lite sync auto-ran**: data.lite.jsonl 829 lines (was 761; +54 entry
  keys, 0 removed — form_of pulls inflection lemmas + their ancestries into
  trigger closures, e.g. people→person, maior→magnus, batizô→*wela),
  588 closure nodes, 96 examples; 17 example .md files changed.
- **Verified end-to-end**: full-DB + lite-DB both contain
  `wédōr --form_of--> wódr̥` (gloss "collective of *wódr̥ or *wédr̥");
  CLI `ancestry water --lang en` renders `*wédōr -->|form_of| *wódr̥`;
  `--exclude-rels form_of` removes it (0 matches). Transitive reduction now
  prunes the direct `*watōr -->|inherited| *wódr̥` edge (reachable via
  watōr→wédōr→wódr̥) — graph routes through wédōr, which is the desired
  picture; use `--no-reduce` to see raw edges. wédōr→wédr̥ is dangling
  (wédr̥ has no own entry) and was skipped at build.

## Current state (2026-12-30 midday, test rewrite + full rebuild done)
- **Test rewrite done** (commit 81d90e1, via sub-session): all 38 broken
  old-schema tests rewritten to the integer source_id schema or deleted if
  obsolete (GlossOverrideTests; 5 query-time disambiguate_parent tests —
  covered by BuildTimeDisambiguationTests). Suite: **193 tests, 0
  failures** (baseline was 203 tests / 38 failing). Only test_etylearn.py
  touched; make_lite.py byte-identical after suite (pollution guards hold).
- **Full DB rebuilt from data.pruned.jsonl** (`python build_db.py`, 309s
  total: pass 1 131s, pass 2 178s): 5,162 langs / 11,071,367 entries /
  3,509,333 edges / 10,561,260 entries with gloss. Pass 2 resolved
  4,795,337 edges, skipped **1,096,598 dangling refs** at build
  (~18.6% of all parent refs; lite dump was ~14.5%, old query-time drop
  on full dump was ~26.5%) and disambiguated 1,273,633 multi-match refs
  at build.
- **Lite sync auto-ran** after the build: `data.lite.jsonl` 761 lines,
  544 closure nodes, **96 examples** (95 triggers + webapp-queried
  modren/enm) — all verified to contain edges. `etym.lite.db` regenerated.
- **Verified end-to-end on the fresh DB**: CLI `ancestry Zeit --lang de`
  → 14 nodes / 13 edges (Zeit noun + surname are now separate source_ids
  177407/177408, both → gmh:zit → goh:zit → *tīdi → *tīdiz → *déh₂itis →
  ... → *deh₂-); the old root-gloss conflation bug is structurally gone.
  Suite re-run post-build: 193 OK.
- **Branch cleanup** (user decision this session): `vibe/5field-node-identity`
  (the superseded old-schema line) deleted local + remote. All other
  remote branches were already fully merged into main; the 3 remaining
  merged remote branches (add-entry-gloss-8600bf, integer-ids-707d55,
  list-all-entries-for-reconstruction) were pruned on conclude — origin
  now carries only `main`. All session commits pushed on conclude.

## Active concerns / open items
- **Secondary-affix suppression ADOPTED as unconditional build behavior
  (2026-12-30, cloud, pushed to main)**: every build now skips an entry's
  later affix-family templates (af/suffix/prefix/confix incl. ety `:af`)
  once its first affix-family template stored an edge; same-template
  multi-edges all kept, dangling first template does not trigger,
  non-affix templates untouched (es:ir keeps 3 origins). The
  `--drop-secondary-affix` flag was removed everywhere. The full local
  rebuild completed 2027-01-01; current lite artifacts are described in
  the top session note.
- **Dangling parent refs** (TODO #2, parked): measured 2026-12-30 on the
  integer-ids build — 1,096,598 refs (~18.6% of all parent refs) skipped
  at build time (was ~26.5% silently dropped at query time on the old
  schema).
- **bfs_ancestry/bfs_descendants don't validate edge endpoints** (noted
  2026-12-30 during the test rewrite): a hand-built DB with dangling
  edges yields nonexistent source_ids in results. Unreachable via the
  two-pass build (dangling refs skipped); only affects synthetic DBs.
- **Trimmed-dump variant undecided**: options A (~3 GB) / B (~1.3 GB) /
  A+glosses / B+glosses. Content examples in `logs/field_examples.md`.
- **Known extraction gaps** (user said "rest ignore"):
  (a) 7 templates use `-` as parent word placeholder;
  (b) ANNOT_RE `<[^>]*>` not recursive — nested <> leave orphaned `>`;
  (c) full-dump prevalence of empty-arg3 pattern unknown.
- **Malformed parent_lang codes** from template parsing artifacts
  (e.g. `ar, +suf`); some lang codes (la-lat, grc-koi...) have zero entries.

## Conventions & rules (from AGENTS.md)
- **Never back up** `input/etym.db` or `input/data.jsonl` — regenerate instead.
- **Cloud sessions**: no `input/data.jsonl`; use `data.lite.jsonl` (793 lines).
  Full-dump work needs a local session. Test blindly if needed; evening local
  session verifies.
- **All scripts log** to `logs/etylearn.log` via `logsetup.py`.
- **Commit but don't push** mid-session; push on conclude.
- **Encoding**: local sessions run Windows with rich characters — be mindful.
- **Large data**: never load full dump into context; write extraction scripts.
- **Coordinate** with other sessions via `.vibe/README.md` before heavy
  dump scans or DB rebuilds (check for running builds first).

## Session conclusion (2026-12-30, pushed to origin/main)

This session (local) delivered, all pushed together with the parallel
sessions' commits:
- 60 most-used content-word triggers added (95 total) + full
  regeneration from data.pruned.jsonl (6376ccb, fb6933d).
- gmh keep-umlaut fallback (KEEP_MARK_CODEPOINTS) fixing de:Zeit's
  missing ancestors (ff0477b) — user spec "strip anything except
  umlauts, exact match first".
- Extendable per-lang LETTER_SUBSTITUTIONS query tier fixing de:groß
  (e6c455e) — U+0225 ȥ has no Unicode decomposition, verified.
- 163 tests pass on the combined tree (incl. the parallel session's
  root-gloss fix b3e3456); Zeit 13 nodes / groß 5 nodes re-verified
  after their fix.

**Correction recorded:** my hypothesis that Zeit's wrong root gloss came
from entries.gloss storage was WRONG (each dump line's gloss is
correct). Root cause was fetch_glosses' LIMIT 1 picking an arbitrary row
for nodes sharing (lang, word, etym_id) — fixed in b3e3456 by the
"Zeit/de graph entry conflation" session via gloss_overrides (webapp
passes the selected row's gloss for the root). Lesson: verify
hypotheses against the code path, not only the data. CLI root gloss
remains arbitrary by design (no source-row selection there).

Parallel sessions this evening: "Webapp system dark mode" (040e399,
concluded) and "Zeit/de graph entry conflation" (b3e3456 + breadcrumbs,
concluded, did the origin/main push). Coordination via send_to_session
worked; explicit-path commits avoided mixing work.

Uncommitted at conclusion: an AGENTS.md working-tree edit (commit
trailer convention "Generated by [sessionName] ...") — not made by this
session, left untouched for the user.

## Current state (2026-12-29 late evening, gmh/goh lookup fallbacks done)
- 156 tests passing (was 143; +13 new across the gmh keep-umlaut and
  letter-substitution work: normalize/variants units, extendability mock
  test, GmhKeepUmlautFallbackTests + LetterSubstitutionFallbackTests
  end-to-end incl. exact-first and no-leak-to-other-langs cases).
- **gmh fix (user-reported: Zeit missing ancestors).** Edge de:Zeit ->
  gmh:zīt (macron) vs entry gmh:zit; added KEEP_MARK_CODEPOINTS
  {'gmh': {U+0308 umlaut}} — drop all Mn marks except umlaut, exact
  first. Measured: 0 conflate pairs, 0 ambiguous, +176 dangling refs.
  Zeit now 13 nodes / 12 edges (-> gmh:zit -> goh:zit -> *tīdi ->
  *tīdiz -> *déh₂itis -> ... -> *deh₂-).
- **Letter-substitution tier (user spec: extendable mapping).**
  LETTER_SUBSTITUTIONS per-lang dict {'gmh','goh': ȥ→z, Ȥ→Z}, applied as
  the LAST query_word_variants tier composed on top of every earlier
  tier (grōȥ -> groȥ -> groz). U+0225 has NO Unicode decomposition
  (empty field, NFD/NFKD unchanged — verified). Measured: gmh 0
  conflates / 0 ambiguous / 218 refs fixed; goh 0 / 0 / 544. groß now
  5 nodes / 4 edges (-> gmh:groz + goh:groz -> *grautaz -> *gʰer-);
  Wasser_de also improved. All 95 examples now have edges.
- Full DB (from 21:46 build): 5,162 langs / 11,071,367 entries /
  4,445,616 edges; entries.gloss populated (10,561,260). Query-time
  lookup changes never require a full rebuild.
- Triggers: 95 (35 original + 60 most-used content words EN/DE/RO/IS/FR/ES).
- Lite: 774 lines, 576 closure nodes, 25 langs (after the letter-sub
  re-sync; was 768/571 after the gmh re-sync, 758/561 before).
- Concurrent sessions this evening: "Webapp system dark mode" (committed
  040e399, idle) and "Zeit/de graph entry conflation" (working, spawned
  ~22:24 local — investigating the Zeit root node showing gloss
  'a surname' under etym_id 'time'; likely entries.gloss per-source-line
  behavior, unrelated to the query-time lookup tiers). Coordinated via
  send_to_session; committed explicit paths only.
- **entries.gloss column** (merged): extract_full_gloss() concatenates
  senses[].glosses[] — single gloss as-is, multiple numbered "1. ...; 2. ...".
- **Gloss in Mermaid labels** (merged): format_gloss_for_label() truncates
  to 50 chars at word boundary + ellipsis, word-wraps at 25 chars/line with
  <br/>. emit_mermaid() takes optional conn param; fetch_glosses() batches
  lookups. All call sites pass conn.
- **Query-time disambiguation** (merged): disambiguate_parent() picks one
  candidate when a parent reference matches multiple entries (empty parent_id).
  Strategy: etym_id match → gloss similarity (Jaccard + stemming + stopwords,
  child+edge gloss vs candidate) → POS match → prefer noun → first by etym_id.
  get_parents() returns 5-tuple (includes edge gloss). On lite data: 13
  ambiguous cases, 8 resolved by similarity, 5 by fallback. Brother: 3→1 edges.
- **No stale-DB fallbacks**: defensive code for old DBs without gloss column
  was removed per user request — DBs will be rebuilt.
- **Root gloss override for shared-node entries** (2026-12-29, commit b3e3456,
  user-reported Zeit/de bug): when several entries rows share a node's
  (lang, word, etym_id) — de:Zeit noun vs surname, both etym_id 'time' —
  fetch_glosses' plain LIMIT 1 picked an arbitrary row (surname won: pos
  'name' < 'noun' in PK order), so both disambiguation choices showed the
  surname's gloss. Fix: fetch_glosses/emit_mermaid take optional
  gloss_overrides {node: gloss}; webapp ancestry_data passes the selected
  row's gloss for the root node (order[0], the single source-filtered root);
  empty override suppresses the gloss. Graph STRUCTURE stays identical for
  Zeit by design (both dump lines declare the same etymon template) — only
  the gloss distinguishes the choice. Non-root shared nodes still get an
  arbitrary gloss (conflation-redesign territory, see
  etymology-entry-conflation.md). 163 tests (+7: GlossOverrideTests,
  WebAppRootGlossTests with a synthetic Zeit dump).
- **Session concluded 2026-12-29 evening**: pushed origin/main — this
  session's root-gloss fix (b3e3456) + breadcrumbs, together with the
  previously unpushed parallel-session commits (ff0477b, e6c455e
  multilingual-roots query tiers; 040e399 dark mode; 6376ccb, fb6933d
  triggers). Multilingual-roots session notified via queued messages.

## Rules / reminders / lessons learned

- **Verify bug reports against the DB first** (one SQL query: edges out of
  the child + entries rows for the parent lang). gmh/Zeit: edge
  de:Zeit -> gmh:zīt (macron) vs entry gmh:zit confirmed before any code
  change.
- **Diacritic fixes are query-time only** (normalize_query_word /
  query_word_variants; exact match always tried first). Never rebuild the
  full DB for them — re-run `python make_lite.py` (~36s, regenerates lite
  dump/DB/examples with main/lite verification) + the test suite.
- **Measure conflation before widening any strip/keep list**
  (scratchpad/scan_diacritic_risk.py, scratchpad/gmh_strip_analysis.py):
  count entry pairs sharing a stripped form + dangling refs that would
  resolve ambiguously. Prefer the narrowest mechanism that fixes the case:
  STRIP_MARK_CODEPOINTS (strip only listed marks) >
  KEEP_MARK_CODEPOINTS (drop all but listed marks) >
  STRIP_DIACRITICS_LANGS (strip everything). gmh lesson 2026-12-29: full
  strip conflated 88 umlaut entry pairs (ruche/rüche ...) and left 2 refs
  ambiguous across lexemes (rūchen 'smoke' vs rüchen 'smell'); the
  keep-umlaut mechanism fixed Zeit + 176 refs with 0 conflates / 0
  ambiguous. User spec wording that worked: "strip anything except
  umlauts, but then check exact match with entry".
- **Umlaut (U+0308) is contrastive in gmh/de** — never strip it there.
- **Letter variants are NOT diacritics**: U+0225 ȥ has NO Unicode
  decomposition (empty decomposition field; NFD and NFKD both unchanged;
  normalization stability policy freezes this permanently). Implemented
  as the extendable per-lang LETTER_SUBSTITUTIONS dict — last
  query_word_variants tier, composed on top of every earlier variant
  (mark-normalized forms included, so grōȥ -> groȥ -> groz). gmh/goh
  ȥ→z/Ȥ→Z measured 0 conflate pairs / 0 ambiguous refs (+218/+544
  dangling refs fixed). To extend: add a lang key with {src: dst} string
  pairs; ALWAYS measure conflation/ambiguity on the full DB first
  (pattern in scratchpad/gmh_strip_analysis.py).
- **Check list_sessions before committing in a shared checkout**; commit
  explicit paths only, never `git add -A` (concurrent "Webapp system dark
  mode" session had uncommitted webapp.py work during the gmh fix; sent it
  a coordination note via send_to_session).
- **Windows console is cp1252**: rich characters (ī, ȥ, Greek, Arabic)
  crash print() with UnicodeEncodeError — run with PYTHONIOENCODING=utf-8
  or reconfigure streams (build_db.py/make_lite.py already do).
- **Preflight trigger lists** with scratchpad/preflight_triggers.py
  (gloss-free queries, works on pre-gloss DBs) before any full rebuild.

## History
See git log for details. This file is periodically compressed to current
status only — old session notes are deleted, not archived.
