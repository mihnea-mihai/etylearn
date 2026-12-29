# etylearn — project breadcrumbs (agent-only notes)

## Session note (2026-12-29): step scripts + shared logging
- `logsetup.py` now holds `LOG_PATH`/`setup_logging()`; `etylearn.py` re-exports
  both, so old `etylearn.setup_logging()` callers keep working. `make_pruned.py`
  no longer imports etylearn at all (fully standalone). Two one-off helpers in
  `logs/` (mother_loss_detail.py, report_ety_suppression.py) keep their own
  local setup_logging copies — deliberately left alone.
- Step entry points, all in root: `unzip_dump.py` (.gz -> data.jsonl),
  `make_pruned.py` (prune), `build_db.py` (thin wrapper over etylearn.cmd_build;
  `etylearn.py build` still works), `make_lite.py` (lite).
- `architecture.md` (root, moved from input/pipeline.md) = clickable Mermaid
  diagram of the whole pipeline: TD flow, cylinder DB shapes, fa icons, bare
  file-name labels, dashed = gitignored, webapp.py <-> etym.db, make_lite.py
  -> examples/ folder. Follow-up redesign committed locally, NOT yet pushed.
- Verified in cloud session: 106 tests OK, smoke runs of all four step scripts
  (lite data only). Full-dump builds still need a local session.

## Goal
Derive etymological relationships + full word ancestry from the Wiktionary dump
(`input/data.jsonl`, kaikki.org JSONL format, ~26.6 GB) and render ancestry as
Mermaid text.

## Deliverable
`etylearn.py` (project root). Subcommands:
- `python etylearn.py build [--dump input/data.jsonl] [--db input/etym.db] [--limit N]`
  Streams the dump once into SQLite: tables `langs(code,name)`,
  `entries(lang,word,pos)`, `edges(child_lang,child_word,parent_lang,parent_word,rel,gloss)`.
  Full build ~5–15 min (17k lines/s measured). Logs to `logs/etylearn.log`.
- `python etylearn.py ancestry WORD --lang LANG [--depth 40] [--max-nodes 400]
  [--no-reduce] [--out file.mmd]`
  BFS up parent edges → transitive reduction (prunes short-circuit edges) →
  Mermaid `flowchart BT`. Reconstructed terms (lang code ends `-pro`) shown
  with `*` prefix and dashed borders.
- `python etylearn.py info WORD --lang LANG` — POS list, direct parents, children.

## Key data findings (kaikki dump)
- One line per (word, lang, pos) entry. Etymology info in `etymology_templates`
  (list of {name, args, expansion}), plus `etymology_text`, `etymology_links`.
- Relation templates come in 3 arg shapes (mapped in etylearn.py):
  - A-single: `{1: child_lang, 2: parent_lang, 3: parent_word}` — inh, der, bor,
    lbor, slbor, ubor, uder, cal, pcal, ...
  - A-multi: same but words in args 3..n — `root`.
  - B: `{1: component_lang, 2..n: component words}` — af, surf, com, compound,
    blend, clipping. Component lang can differ from entry lang (e.g. `com`).
- Chains are written "star-style": every template in a chain repeats the ENTRY
  lang as arg 1 (measured: 17206 star vs 91 proper-chain in a 200MB sample).
  => direct star edges are stored; the true chain is reconstructed at query time
  by recursing through parent entries' own templates + transitive reduction.
- Cognate templates (`cog`, `ncog`, `noncog`, `doublet`, `dbt`) are NOT ancestry —
  excluded.
- Reconstruction entries (e.g. Proto-Germanic) exist as lines; their `word` field
  has NO leading `*`, but templates reference `*word`. Node words are normalized
  (one leading `*` stripped); display re-adds `*` for `-pro` lang codes.
- Template words may carry `<t:...>` / `<id:...>` annotations — stripped.
- The `ety`/`etymon` "etymology tree" templates embed a JSON tree in their
  `expansion`, but it is frequently malformed (unparseable outer object) or
  truncated (head missing) — measured ~40% failure on a 200MB sample, and even
  "dictionary" had no cleanly parseable root node. DECISION: tree JSON parsing
  was dropped; template edges + query-time recursion is the robust path.
- Throughput: ~100 MB/s reading + json.loads (stdlib). No orjson needed.

## State (final)
- Full build DONE: `input/etym.db` — 11,121,531 lines scanned in 753s,
  5,162 langs, 10,798,036 entries, 2,537,046 unique edges. Exit 0.
- Verified on full DB: free, dictionary, cat, January, mother, window (en),
  Wasser (de). Chains reconstruct correctly; reduction prunes short-circuits
  (e.g. free: 22 raw edges -> 15 kept; cat: 13 -> 8).
- (2026-12-28 later) `output_*.mmd` samples REMOVED at user request; replaced
  by `examples/` (see "ety/etymon extraction + examples" section at the end).
- No node/npm on this machine → Mermaid validated structurally, not rendered.
- Probe scripts (logs/probe*.py) were one-off scratch; deleted after use.

## Usage examples
```
python etylearn.py ancestry mother --lang en --out mother.mmd
python etylearn.py ancestry window --lang en --exclude-rels "affix,surface analysis,compound,blend,clipping"
python etylearn.py ancestry Wasser --lang de        # lang name or code
python etylearn.py info cat --lang en
python check_mmd.py examples/*.md                    # structural validation
```

## Web app (added later)
- `webapp.py` (project root): barebones stdlib-only server (`http.server`
  ThreadingHTTPServer, no Flask/deps). Imports etylearn.py as a module and
  reuses open_db/resolve_lang/bfs_ancestry/transitive_reduction/emit_mermaid
  against input/etym.db (absolute path from script dir; chdir to script dir so
  logs land in logs/etylearn.log per convention).
- `GET /` serves one embedded HTML page: word + lang inputs, button, fetches
  `GET /api/ancestry?word=..&lang=..` (JSON {mmd, warning} or {error} with
  HTTP 400), renders via mermaid@11 UMD from jsdelivr CDN (browser needs
  internet). Also shows raw Mermaid source in a collapsible <details>.
- Run: `python webapp.py [--port 8000]` → http://127.0.0.1:8000/
- Verified 2026-12-28: mother/en (46 nodes, passes check_mmd.py), Wasser via
  lang name "German", unknown word/lang → 400 with clear message, no-edge word
  → 200 + warning field. Test server stopped after verification.
- Fixed during writing: typo etimearn→etylearn caught on re-read.

## Known limitations / future work
- Same-lang affix/compound edges included (shape B); chain attachment inside an
  entry is star-style, so without reduction a word shows direct edges to all
  mentioned ancestors (default reduction on; `--no-reduce` to see raw).
- `--exclude-rels` filters noisy relation types (affix/compound/clipping...
  pull in huge suffix ancestries, e.g. unfiltered "window" = 65 nodes).
- Transitive reduction can over-prune when two genuinely different etymology
  paths connect the same nodes (rare; doublets). Cycle edges are kept.
- ~4.3k edges have comma-packed args ("wynd,wind", glosses with commas) — kept
  as single leaf nodes; naive splitting creates garbage, needs smarter parsing.
- Word-level graph merges all POS/etymology sections (e.g. slang "mother" →
  clipping of "motherfucker" creates a real cycle with motherfucker→mother).
- Possible v2: parse `etymology_links` as fallback for prose-only etymologies;
  POS-specific ancestry; smarter multi-form arg splitting.

## Lite dump for committed/cloud testing (added 2026-12-28)
- `make_lite.py` (project root): builds `input/data.lite.jsonl`, a committable
  subset of the dump. TRIGGERS list at top of file = (word, lang) pairs, now 4: mother/father/
brother/sister (all 'en'); add pairs there to widen coverage.
- How it works: per trigger, compute its valid-entry ascendant closure from
  input/etym.db (same BFS as ancestry; depth 100 / max-nodes 100000), then
  stream input/data.jsonl once and keep lines whose (lang_code, normalized
  word) is in the closure, stripped to KEEP_FIELDS = word, lang, lang_code,
  pos, etymology_templates (exactly what `etylearn.py build` consumes).
- Scan speed ~133s for 11.1M lines (~83k lines/s) thanks to a boolean
  lang_code regex prefilter. WARNING: never extract fields with str.find -
  nested objects (translations, derived, ...) carry their own
  lang_code/word keys; the prefilter is boolean-only for that reason
  (false positives OK, false negatives impossible: lang codes are ASCII and
  always present top-level).
- Self-check: every closure node (all valid entries by construction) must be
  found during the scan, else exit 1 (catches db/dump skew + dropped lines).
- Historical result before valid-entry filtering (superseded): mother/en had
  closure 46 nodes / 8 langs (en, ang, enm, gem-pro, gmq-pro, gmw-pro, ine-pro,
  non); 33 nodes with dump lines, 13 leaf refs. 63 lines kept -> 66.1 KB.
- Historical verification before valid-entry filtering:
  `build --dump input/data.lite.jsonl --db input/etym.lite.db` ->
  8 langs / 35 entries / 67 edges (= closure raw edge
  count); `ancestry mother --lang en` and `ancestry moder --lang enm` outputs
  BYTE-IDENTICAL between full db and lite db; check_mmd.py OK; webapp.py API
  tested against the lite db (200 + correct mmd for mother/moder, 400 for
  unknown word).
- Cloud usage after clone: `python etylearn.py build --dump
  input/data.lite.jsonl` (default --db input/etym.db) then webapp.py and
  ancestry/info work unchanged - but only for words inside the trigger
  closures. Locally, input/etym.lite.db also exists (gitignored).
- .gitignore restructured to `input/*` + `!input/.gitkeep` +
  `!input/data.lite.jsonl` (the old `input/` dir exclusion made negations
  unreliable); data.jsonl / etym.db / etym.lite.db stay ignored.
- To widen coverage: add TRIGGERS pairs, re-run make_lite.py (~2-3 min),
  re-verify with the full-vs-lite ancestry diff.
- Encoding (per AGENTS.md note): make_lite.py reconfigures stdout/stderr to
  UTF-8 itself; lite dump written as UTF-8 with ensure_ascii=False.

## Valid-entry graph invariant (added 2026-12-28)
- `bfs_ancestry` resolves the root and every template parent against the
  `entries` table before adding it. Unresolved template references and their
  edges are omitted; template-only leaf refs are never rendered.
- Graph labels use the exact canonical `entries.word` value. Resolution tries
  the exact spelling first, then the language-specific normalized fallback.
- An invalid root returns no BFS nodes; the CLI exits with a not-found error
  and the web app returns its existing not-found response.
- `make_lite.py` closures contain valid canonical entries only. Leaf-ref
  accounting was removed. (2026-12-28 later: `output_mother.mmd` deleted with
  the other `output_*.mmd`; examples now live in `examples/`.)

## Diacritic-insensitive lookups (added 2026-12-28)
- `STRIP_DIACRITICS_LANGS` currently contains only `ang` (Old English).
  Exact entries matches take precedence; Unicode combining marks are stripped
  only as a fallback. Thus template `ang/mōdor` can resolve to real entry
  `ang/modor`, whose canonical label is `modor`. Other languages are unchanged.
- Cloud verification: `python -m unittest -v test_etylearn.py` passes (7 tests),
  covering valid-only nodes/edges, canonical labels, invalid roots, exact-match
  precedence, diacritic fallback, and lite-closure coverage.
- The filtered lite-backed mother graph has 8 valid nodes / 7 reduced edges;
  an explicit DB check found zero invalid nodes and `check_mmd.py` passes.
  The unfiltered graph likewise has 33 valid nodes / 51 raw edges and zero
  invalid nodes. Web valid/invalid-root smoke checks pass.
- A temporary `make_lite.py` regeneration from the current lite DB kept all 33
  valid closure nodes; its rebuilt DB produced a byte-identical filtered mother
  graph. The current lite dump has no `ang/modor`, so that node is correctly
  omitted. Full dump/db are unavailable in the cloud session; the full mother
  retest remains blocked.
- Local follow-up DONE 2026-12-28 (this session): full DB rebuilt with ety/
  etymon extraction, lite dump + lite DB regenerated, full-vs-lite ancestry
  byte-identical for all 4 triggers, examples/ written. See final section.

## HARD RULE — never back up big input files (user, 2026-12-28)

- NEVER copy/backup `input/etym.db` (main DB) or `input/data.jsonl` — too
  large; user explicitly forbade it: "you cannot make a backup of the main
  DB... ensure to never again try to backup the main db". Any copy/backup of
  large input files requires an explicit user request. If a build goes wrong,
  regenerate from the dump instead of restoring a copy.

## ety/etymon extraction (shape C) + examples/ + 4-trigger lite (2026-12-28, local)

- User request: add father/brother/sister to lite examples, regenerate lite
  db/dump; meanwhile remove output_*.mmd and keep only lite-db examples in a
  separate examples/ folder, generated by make_lite.py.
- Probe (logs/probe_etymon.py, since deleted): 1,867,529 ety/etymon templates
  in the dump (ety 1,752,987 / etymon 114,542; no etyl). Arg shape:
  {1: entry lang, 2: ':rel' colon-prefixed (may carry <..> annotations),
  3: 'lang:word' (~572k) or bare word = same lang as entry (~867k) or missing}.
  Top rels: af ~845k, bor ~261k, inh ~179k, lbor ~57k, der ~36k, None ~423k
  (nl/id-only templates).
- Implementation (etylearn.py): ETY_TEMPLATES={'ety','etymon'} + ETY_REL_MAP
  (inh->inherited, bor/ubor->borrowed, lbor->learned borrowing, slbor,
  der/uder/from/denominal/deverbal/univ->derived, cal/calque/pcal, root,
  af/afeq/aff->affix, surf, com/compound, blend, clipping/clip,
  bf->back-formation). extract_edges parses ONLY the first tree link
  (args 2+3); bare-word refs get the entry lang. Skipped: unknown rel tokens,
  bare-arg2 {{etymon|lang|word}}, nl/id-only templates. Args 4+ (deeper tree
  groups) NOT parsed — redundant with parent entries' own lines, which
  query-time recursion already follows (star-style architecture).
- Full DB rebuilt (NO backup, per user rule): 11,121,531 lines in 936.7s,
  5,162 langs, 10,798,036 entries, 3,093,483 edges (was 2,537,046; +556k).
- Graphs now (all pass check_mmd.py): mother 39n/42e, father 7n/6e
  (father->fader->fæder->*fader->*fadēr->*ph₂tḗr->*peh₂-), brother 10n/9e,
  sister 10n/9e (sister->suster->sweostor->...->*swésōr->*swé/*h₁ésh₂r̥/*-sōr;
  enm/sistren dead-end leaf kept — Wiktionary inconsistency vs suster).
- make_lite.py: TRIGGERS = 4 pairs above. New write_examples() writes one
  .mmd per trigger to --examples-dir (default examples/) from the source DB
  with ancestry defaults (depth 40, max-nodes 400, reduction on); stale .mmd
  files in that folder are removed; skipped on --limit runs / failed coverage.
  Filenames: <sanitized word>_<lang code>.mmd.
- Lite regen: closure 66 valid nodes / 8 langs (ang,en,enm,gem-pro,gmq-pro,
  gmw-pro,ine-pro,non); scan 11,121,531 lines in 123.4s, kept 108 lines ->
  input/data.lite.jsonl (159.9 KB); coverage OK (all 66 found). Lite DB:
  8 langs / 77 entries / 136 edges.
- VERIFIED: full-vs-lite ancestry BYTE-IDENTICAL for all 4 triggers;
  examples/*.mmd == full-db outputs; check_mmd OK on all 4 examples;
  21 unit tests pass (7 cloud + 12 ety-extraction + 2 write_examples).
- output_*.mmd (7 files) deleted at user request; examples/ is now the only
  sample-output folder. webapp.py not re-smoke-tested this session (query
  code paths unchanged; CLI verified against both DBs).
- AGENTS.md has a user-added "# Large data: Never take a backup of the db
  before regenerating." section (user's own edit, uncommitted at the time).

## Etymology ID disambiguation (2026-12-28, cloud)

- `entries` now stores `etym_id`; `edges` stores `child_id` and `parent_id`.
  BFS nodes are `(lang, word, etym_id)` rather than word-level pairs. Explicit
  parent IDs resolve only that etymology section; references without an ID keep
  the previous word-level fallback. Ambiguous edges in entries declaring
  multiple IDs are preserved on a blank-ID node instead of being dropped or
  attached to an arbitrary section.
- In `ety`/`etymon`, `args.id` identifies the CURRENT entry. Parent IDs come
  from inline `<id:...>` annotations or, for other template shapes, their
  `id`/`idN` parameters. For shape B components, `id1` belongs to arg 2,
  `id2` to arg 3, etc.; thus modren's `af` `id2="noun plural"` identifies its
  `-en` component. Shape A-single uses `id` for its parent.
- Verified on the committed lite data: modren reaches only enm `-en` ID
  `noun plural`, then ang `-an` ID `n-stem`; it no longer reaches the other
  -en etymologies. Its reduced graph has 10 nodes / 9 edges and passes
  check_mmd.py.
- Regenerated lite dump from the available lite data: 51 closure nodes / 6
  langs, 78 lines (was 108). All 78 retained lines are unchanged; the 30
  removed lines were unreachable over-linked sections. Source and regenerated
  DB ancestry is byte-identical for mother/father/brother/sister and modren;
  examples were regenerated. 25 unit tests, check_mmd.py, CLI info, and webapp
  query smoke tests pass.
- FULL-DUMP VERIFICATION DONE 2026-12-28 (local session): full DB rebuilt with
  the new schema (NO backup): 11,121,531 lines in 844.0s, 5,162 langs,
  10,805,972 entries (was 10,798,036; entries now keyed by etym_id too),
  3,104,221 edges (was 3,093,483). Local lite DB also rebuilt from the
  committed 78-line lite dump (6 langs / 71 entries / 119 edges).
- Root cause of "web app asks for etym_id" bug report: the local full DB
  predated the schema merge, so every query failed with
  "no such column: etym_id" (surfaced in the web UI as internal error).
  webapp.py needed NO code changes - all its etylearn.py calls are
  signature-compatible with the ID-aware model (2-tuple root resolves all
  etym_id variants, same as CLI cmd_ancestry).
- Verified on the rebuilt full DB: webapp ancestry_mmd OK for
  mother/father/brother/sister (en), modren (enm), Wasser (de); unknown word
  -> clean ValueError. End-to-end HTTP test (ThreadingHTTPServer on :8123):
  GET / 200, /api/ancestry?word=mother&lang=en 200 (48-line mmd), unknown
  word 400 with clear message. CLI ancestry OK; mother/en now renders two
  separate etymology sections (id: (none) vs id: female parent).
- Full-vs-lite ancestry BYTE-IDENTICAL for mother/father/brother/sister
  (en) and modren (enm); examples/*.mmd all match full-DB outputs and pass
  check_mmd.py. 25 unit tests pass. No lite/examples regeneration needed -
  the cloud-regenerated lite dump is consistent with the full DB.

## Markdown examples for GitHub (2026-12-28, local)

- User parked the GitHub Pages/Pyodide discussion. For phone testing,
  `make_lite.py` now writes `examples/<word>_<lang>.md` instead of raw `.mmd`:
  a title, lite-example summary, node/edge counts, query settings, and one
  fenced `mermaid` block that GitHub can render directly.
- `write_examples` removes stale `.md` and all legacy `.mmd` files in the
  dedicated examples directory. `check_mmd.py` now accepts both raw `.mmd`
  files and `.md` files containing exactly one Mermaid fence.
- Regenerated all 4 examples from `input/etym.lite.db`; every embedded Mermaid
  block is byte-identical to the prior `.mmd`, which the other local session
  had verified against the full DB. `python check_mmd.py examples/*.md` passes
  and all 25 unit tests pass. Python webapp unchanged; no Pages/workflow or
  deployment files added. The preceding full-DB verification notes were
  preserved from the other session's uncommitted work.
- Cloud regeneration needs no main DB: build a DB from tracked
  `input/data.lite.jsonl` with `etylearn.cmd_build`, then call
  `make_lite.write_examples(conn, make_lite.TRIGGERS, 'examples', log)`.
  Verified in a temp directory: this reproduced all 4 Markdown files
  identically (after line-ending normalization), and raw `.mmd` checking still
  passes too.

## Affix template fixes (2026-12-28, local session)

- Added `suffix`, `suf`, `prefix`, `pref`, `confix` to SHAPE_B (rel='affix').
  These were completely ignored before; in a 500K-line sample they account for
  ~11.5K templates (suffix 6698, suf 2054, prefix 1577, confix 1213).
- ETY templates (ety/etymon) now extract ALL consecutive non-colon args from
  args 3+ as components, stopping at the next ':rel' marker (deeper tree group).
  Previously only args 3 was extracted, dropping second components of :af/:com.
  The ETY branch now appends edges directly and `continue`s (each component can
  have its own lang via `lang:word` prefix).
- Result: *ph₂tḗr (father) now points to both *peh₂- and *-tḗr (was: only peh₂-).
  Lite DB edges went 119 -> 126. All 36 unit tests pass.
- KNOWN LIMITATION (user accepted "ship as-is"): *méh₂tēr (mother) still only
  points to *-tḗr, not *meh₂-. Its `af` template genuinely lists only the suffix;
  the root *meh₂- appears only as a plain wikilink in etymology_links
  (["*meh₂-", "Reconstruction:Proto-Indo-European/meh₂-"]), not in any template.
  `m`/`m+` templates ARE in the dump (3690 in 500K lines) but are general
  mention templates (cf./see-also), not etymology relations — meh₂tēr has none
  pointing to meh₂-. Parsing etymology_links was rejected due to false-positive
  risk (e.g. *ph₂tḗr linked as "compare" reference).
- FULL DB REBUILT with affix fixes: 11,121,531 lines in 940.5s, 5,162 langs,
  10,805,972 entries (unchanged), 4,141,565 edges (was 3,104,221; +1,037,344,
  +33% from suffix/suf/prefix/confix + multi-component ETY extraction).
  Verified: father/en = 8 nodes 7 edges (ph₂tḗr → peh₂- AND -tḗr, both present);
  mother/en = 23 nodes 25 edges (new: múHtrom → -trom → -tḗr chain from suffix
  template parsing; meh₂tēr still only → -tḗr per accepted limitation).
  check_mmd.py OK on both; 36 unit tests pass.

## List entries for a reconstruction page (2026-12-28, this session)

- New script `list_reconstruction_entries.py` (repo root): streams the full dump
  with a byte prefilter on `"word": "<word>"`, keeps lines matching
  lang_code+word, writes raw lines + a summary, logs to `logs/etylearn.log`.
  Usage: `python list_reconstruction_entries.py --dump D:/etylearn/input/data.jsonl
  --lang ine-pro --word=-éh₂` — NOTE: pass the word as `--word=-éh₂` or rely on
  the defaults; a quoted separate arg starting with `-` breaks argparse when the
  command is launched through the process shell.
- Reconstruction:Proto-Indo-European/-éh₂ has exactly 3 dump entries (verified by
  full scan of D:/etylearn/input/data.jsonl, 11,121,531 lines; all share
  original_title "Reconstruction:Proto-Indo-European/-éh₂", pos=suffix,
  etymology_text "From *-h₂"):
  1. head `*-éh₂ n` — "Creates collective nouns and mass nouns..." (DB etym_id
     `collective nouns`); has a `derived` list (7 items incl. Proto-Anatolian
     -aššaš, Proto-Italic *-āsios, Proto-Slavic -ьja).
  2. head `*(o)-éh₂ f` — "Creates action nouns and abstract nouns", o-grade
     (etym_id `o-grade`); `descendants`: gem-pro *-ō, grk-pro *-ā́ → grc -ᾱ́/-ή,
     iir-pro *-áH; `related` (8) incl. (ó)-os, -iyā, Skt -यā, Lat -ia.
  3. head `*(∅)-éh₂ f` — zero-grade (etym_id `zero-grade`), same gloss as 2,
     no derived/descendants lists; inflects via ine-decl-noun-mf.
  kaikki duplicates the page's full ety/etymon template pool (ids: collective
  nouns / o-grade / zero-grade) into each of the 3 section entries.
  Outputs kept: `logs/eh2_page_entries.jsonl` (raw lines), `logs/eh2_page_entries.txt`.
- Direct children of node (ine-pro, -éh₂) in etym.db: 32 distinct (lang,word)
  (grc -η/-α/-ια/κεφαλή, la -am/forda, fr/fro -e, it/ca -a, gem-pro -ō/-ǭ/sagō,
  sa -आ/-या, hi -आ, ro -ă, kw -edh, sq dritë/shtrungë, cel-pro -yā, grk-pro -ā́,
  iir-pro mazdʰáH, + 9 ine-pro internal: bʰréh₂tēr, bʰoréh₂, bʰoydʰéh₂, bʰugéh₂,
  mneh₂-, sokʷh₂ṓy, -eh₂tos, -eh₂yéti, -néh₂). Full transitive closure = 106,884
  nodes but NOISY (generic suffix hubs, e.g. en -ed has 1310 children; traversal
  ignores etym_id so homographs merge; e.g. ja フェニキア → grc Φοινίκη →affix
  grc -η → ine-pro -éh₂) — not a meaningful descendants list.
- KNOWN GAP (observed, NOT fixed): ETY templates whose arg 2 is a component
  rather than a ':rel' marker are skipped entirely by `extract_entry` (rel_arg
  must start with ':'); all 3 -éh₂ entries have ety args 2='*-h₂<id:collective
  nouns>' → no edge -éh₂ → -h₂ in the DB although every entry says "From *-h₂".

## Conflation feasibility + full DB rebuild (2026-12-28, this session, cont.)

- Full DB REGENERATED with current code (source_id schema) at
  D:/etylearn/input/etym.db: 11,121,531 lines in 1003.6s → 5,162 langs,
  11,071,756 entries rows, 4,430,112 edges (old DB had 4,141,565; the new PK
  keeps per-line edges separate via child_source). Run from cwd D:/etylearn so
  DB + log land in the main checkout — LOG_PATH/DEFAULT_* are RELATIVE paths,
  so cwd decides where logs and DB go (this caused a "VS Code log not
  updating" confusion: two etylearn.log files exist, one per checkout).
- The etym.db-journal file flickering during build = SQLite rollback journal,
  one create/delete per batch commit (BATCH=20000 → ~every 1-2s). Normal.
- TODO.md created. Item 1: ety/etymon arg-2-component gap, measured by
  full-dump scan (scan_ety_arg2.py → logs/ety_arg2_scan.txt): 8,314 templates /
  5,447 lines / 4,656 words affected; -éh₂ is the top word (10 templates);
  top langs la/pl/en/pt/grc. The 423K arg2-MISSING ety templates were sampled
  and are header-only section markers (no args 3+) → correctly skipped.
  Item 2 (parked): 26.5% of sampled edges have dangling parent refs and are
  silently dropped at query time.
- Conflation feasibility investigated → etymology-entry-conflation.md;
  scripts measure_conflation.py / count_edgeless_groups.py / variant_nodes.py,
  raw numbers in logs/conflation_stats.txt. sigA = frozenset of
  (parent_lang,parent_word,rel) per dump line. Key numbers: 579,144 multi-line
  (lang,word) groups; literal rule collapses 491,226 to one node, but 379,442
  (77.2%) are ALL-EDGELESS (empty-sig artifact; 225,476 of them span >1 pos) —
  genuine identical-non-empty-sig groups = 111,784. Recommended rule (edgeless
  lines stay separate): 10,933,541 nodes = −1.2% vs webapp rows but +5.2% vs
  today's (lang,word,etym_id) query nodes, because today's nodes UNION edges
  across lines sharing an etym_id (correctness-vs-compactness trade-off).
  parent_id in the sig changes only 1,243 groups; 147,584 non-empty sigs are
  shared across different words → conflation must be scoped per (lang,word).
  Sampled edges: 63.7% resolve to a unique parent sig, 9.8% fan out, 26.5%
  dangling. -éh₂: 3 lines (source_ids 8219363–8219365) → 9 rows, currently 0
  edges; simulated arg-2 fix gives all 3 the identical sig
  {(ine-pro,-h₂,rel)} → single node once TODO #1 lands.
- Perf note: run heavy dump scans SOLO — scan_ety_arg2.py took ~15 min instead
  of ~3 when run concurrently with measure_conflation.py (both reading D:).

## One main etymology ID per dump line (2026-12-28, this session, cont.)

- Rule (confirmed with user via 2 question rounds): main ID = id of the FIRST
  ety/etymon template with a non-empty 'id' arg ('' if none); ONE entries row
  per dump line (entry_storage_ids always returns a single id); ALL of a
  line's edges get child_id = main ID. Implemented in etylearn.py:
  main_entry_id() (new), extract_entry(), entry_storage_ids(); the old
  extract_entry_ids() was removed (superseded). Conflation stays PARKED.
- Evidence (full-dump scans, scripts + outputs committed): only 230 of 11.1M
  lines have >1 distinct ety/etymon template id (logs/multi_id_lines.txt;
  133 of them ine-pro). On all 222 lines with a x2-duplicated template,
  "first id-bearing template" == "first x2-dup template" (0 disagreements) —
  the user's own-section rule and the first-template rule coincide; the 8
  no-dup lines (en/SIM, ine-pro pel-/ḱer-/sep-/yeh₁-, la/-ios, la/mariscus,
  bnt-pro kʊ̀-) fall back to the first section's id. 63 lines have >1 dup id;
  first-in-order tiebreak agrees with first-template everywhere.
  logs/base_template_scan.txt has the broader counts (935,014 lines with
  ety/etymon templates; 46,207 with a x2-dup but single id).
- Effect: -éh₂ 9 candidate rows -> 3 (collective nouns / o-grade / zero-grade,
  one per dump line, distinct webapp labels); wer-/men-/h₃ed-/h₂ep- similarly.
  Single-ID and no-ID lines unchanged. Verified: 52 unit tests pass; lite DB
  84 -> 78 rows (= one per line); old vs new code produce byte-identical
  examples/ output (the committed examples/ drift vs current code is
  PRE-EXISTING from c1a52c9 affix fixes — father example 7 nodes committed vs
  8 now; regen left to user/evening session, not done unasked).
- Parent <id:...> annotations reference section IDs; each section line's main
  ID is its own section ID, so strict parent matching (user's choice, no
  lenient fallback) keeps working. Dangling parents (~26.5% of edges) remain
  TODO #2.
- Full DB rebuilt with the new code from the worktree cwd with explicit D:
  paths (DB lands in the main checkout; build log goes to the WORKTREE
  logs/etylearn.log because LOG_PATH is relative).

## Bare arg-2 ety/etymon components / -éh₂ → -h₂ (2026-12-28, this session)

- User asked to implement TODO #1. Wiktionary's no-derivation-keyword convention
  resolves the relation question: a bare etymon defaults to DERIVED, for both
  ety and etymon. Explicit :rel parsing is unchanged.
- `scan_arg2_candidates.py` + `logs/arg2_candidates.txt` (committed in 58efd81)
  classified 8,317 bare arg-2 candidates: 5,767 clean simple/multi-component
  forms, 2,525 nested/list artifact forms, 25 empty-after-cleaning. The parser
  accepts clean components from arg 2 onward and stops at the next colon marker;
  bracket artifacts are skipped rather than becoming bogus nodes. Arg2-missing
  header markers remain skipped.
- Implementation: `ETY_DEFAULT_REL`, `ETY_COMPONENT_ARTIFACT_RE`, and the
  `bare_component` / `component_start` branch in `extract_entry()`. Tests cover
  the exact -éh₂ annotations and IDs, December/decem, multi-component network,
  colon-group stopping, malformed nested trees, and missing arg 2.
- Verified before the full build: 57/57 unit tests pass; all 3 saved -éh₂ lines
  produce the same set signature `(ine-pro, -h₂, collective nouns, derived)`;
  a temporary lite build differs from the old lite DB by exactly +3 edges and
  0 removed edges (one per -éh₂ source line).
- FULL DB REBUILT (no backup): 11,121,531 lines in 1437.9s → 5,162 langs,
  11,071,367 entries (unchanged), 4,433,594 edges (was 4,430,083; +3,511).
  Exactly 3 rows now exist for child -éh₂: source_ids 8219363/8219364/8219365,
  child IDs collective nouns/o-grade/zero-grade, all → ine-pro/-h₂ with
  parent_id collective nouns and rel derived. Each BFS and webapp ancestry
  resolves to 2 nodes / 1 edge; webapp candidate labels show the parent instead
  of “no parsed etymology edges”; CLI info shows the same direct parent.
- Read-only sister/en regression after the build: 10 nodes / 9 reduced edges,
  including gmw-pro/swester and gem-pro/swestēr; check_mmd.py OK. Coordination
  messages sent to the sister-graph and template-impact sessions; no further
  rebuild started.
- Local gitignored `input/etym.lite.db` was refreshed after verification:
  78 entries / 173 edges, including the 3 new -éh₂ edges. Tracked lite input
  and examples remain untouched.
- INTERMEDIATE STATE, SUPERSEDED LATER IN THIS SESSION: tracked lite/examples
  had not yet been regenerated; full vs lite was mother 23/25 vs 22/23 and
  brother 14/15 vs 13/12, while father/sister matched. The user then requested
  automatic synchronization; see the final lite-sync section below.

## Affix base edge roles (2026-12-28, cloud)

- Generic `af`/`aff`/`afeq` now distinguish `affix` from `affix-base` using
  inline/`typeN` role overrides and hyphenation. If a multi-component template
  has no apparent base, the first valid component is the fallback base; a
  single affix remains `affix`. Components with no affix role are all bases.
- `suffix`/`suf`, `prefix`/`pref`, and `confix` now emit their own relation and
  `*-base` labels using documented argument positions. ETY relation tokens for
  these templates use the same role logic.
- Regenerated all four examples from a temporary DB built from the lite dump.
  Node/edge counts match the HEAD parser; father/brother additions in the diff
  were already produced by HEAD but missing from the stale checked-in examples.
- Verification: 54 unit tests, `check_mmd.py examples/*.md`, `py_compile`, and
  `git diff --check` pass. Full `data.jsonl`/DB is unavailable in this cloud
  session; a local session should rebuild the full DB and verify full-data output.

## Automatic lite sync + final integrated rebuild (2026-12-28, this session)

- User requested that lite DB/examples always follow main-DB regeneration, then
  commit/push this branch and attempt a GitHub PR merge into origin/main. Local
  D:/etylearn main and other sessions' uncommitted files are explicitly out of
  scope. Origin/main was merged at 1762630 (merge commit c698ed5); the ETY
  conflict resolution preserves both bare-arg2 extraction and affix/base roles,
  with component positions relative to component_start.
- `etylearn.should_sync_lite()` opts in full data.jsonl builds by default;
  data.lite.jsonl, etym.lite.db, limited runs, and sync_lite=False opt out.
  CLI: `--no-sync-lite`. Output paths are cwd-relative; run from project root.
- `make_lite.sync_lite()` builds candidates in a temporary directory, checks
  dump coverage, non-truncated full-depth main/lite raw ancestry graphs, and
  byte-identical rendered examples before publishing. It builds the candidate
  lite DB with sync_lite=False to prevent recursion. `python make_lite.py` now
  performs the whole sync itself; --limit is a non-publishing dry-run.
- Verification before the real rebuild: 66/66 tests (4 new LiteSyncTests), an
  actual CLI build in a temporary project root, independent graph/example
  comparisons, py_compile, check_mmd, and git diff --check all pass.
- FINAL FULL BUILD with sync enabled (commit 019c709): 11,121,531 lines in
  907.5s -> main DB 5,162 langs / 11,071,367 entries / 4,479,678 edges.
  Automatic sync scanned the dump in ~83s: 53 closure nodes, 80 lite-dump lines,
  lite DB 6 langs / 80 entries / 177 edges. Examples: mother 23n/25e, father
  8n/7e, brother 14n/15e, sister 10n/9e.
- Independent post-build verification: raw full-depth graphs are exactly equal
  between main and lite for all 4 triggers; every published Markdown fence
  contains the main DB's exact Mermaid graph; all 66 tests and check_mmd pass.
  The 3 -éh₂ → -h₂ derived edges still resolve 2n/1e per section, and sister
  retains both gmw-pro/swester and gem-pro/swestēr. No .lite-sync temp dirs remain.
- Origin/main advanced during the work to 42c566c (adds the rebuild sentinel +
  sister breadcrumbs) and is integrated before PR. The outer sentinel remains
  present throughout _build_database + lite sync and is removed in finally;
  a dedicated integration test proves this. Combined suite: 75/75 tests pass.
  Sentinel/webapp changes do not alter extraction, so the verified DB content
  remains valid and no second full rebuild is needed. Other sessions are
  analyzing mother/template suppression read-only; do not rebuild for this task.

## Sister graph "missing proto nodes" report (2026-12-28 ~17:36, local session)
- User report: sister/en graph missing Proto-West Germanic *swester + Proto-Germanic *swestēr.
- ROOT CAUSE (not a parser bug): the other session ("PIE -éh₂ entries", worktree
  list-all-entries-for-reconstruction, commit 58efd81 bare arg-2 ety/etymon parsing)
  started a FULL rebuild of the MAIN db at 17:34:55 (`process.start`, worktree code,
  absolute -db D:/etylearn/input/etym.db; cmd_build DELETES the db first, ~1000s).
  The user's webapp query `GET /api/ancestry?word=sister&lang=en` at 17:36:46
  (see logs/etylearn.log) hit the half-built db (~2M/11.1M lines) -> tiny partial
  graph (log: "6 edges in, 1 pruned, 5 kept"). My own 17:41 CLI query hit the same
  partial db (gem-pro/swestēr already scanned, gmw-pro/swester not yet) — any
  "missing entry" observations before build completion are artifacts.
- Pre-rebuild db (finished 16:20:50, 4,430,112 edges) was verified byte-identical
  to lite for sister in earlier sessions; examples/sister_en.md shows the full
  chain sweostor -> *swester -> *swestēr -> *swésōr. Expect the same after rebuild.
- This session: sent coordination note (queued) to the other session; started
  read-only watcher logs/watch_sister.py (background process) that waits for
  no-build-process + meta.lines=11121531, then verifies entries/edges + full
  ancestry mmd for sister with main-checkout code. Delete watcher after use.
- LESSON: never query webapp/CLI against input/etym.db while a build is running;
  builds delete+recreate the db. Check `powershell Get-CimInstance Win32_Process`
  for `etylearn.py build` first, and meta table (written only at build end).

## Rebuild-in-progress warning (2026-12-28, local session)
- User request: make the webapp warn when a DB rebuild is in progress (the
  sister-graph confusion came from querying a half-built db).
- etylearn.py: cmd_build is now a wrapper that creates a sentinel file
  `<db>.building` (content: `YYYY-MM-DD HH:MM:SS pid=N`) BEFORE touching the
  db, runs the old body as `_build_database(args)`, and removes the sentinel
  in a `finally` (also on failure). Helpers: rebuild_sentinel_path,
  mark_rebuild_started, mark_rebuild_finished (idempotent remove).
- webapp.py: rebuild_status() reads the sentinel for the current module-level
  DB_PATH (call-time read, so tests can monkeypatch DB_PATH). New endpoint
  GET /api/status -> {'rebuilding': None | {'since': ...}}. All /api/ancestry
  responses (success, candidates, 400, 500) now also carry 'rebuilding'.
  Page: yellow #rebuild banner div under the h1; JS polls /api/status on load
  + every 5s and updates immediately from ancestry responses.
- Tests: +8 (62 total, all pass): RebuildSentinelTests (helpers roundtrip,
  sentinel present during build via mocked _build_database, removed on
  failure, real lite build leaves none) + WebAppRebuildWarningTests (status
  helper, page banner, live HTTP thread checking /api/status and ancestry
  flag across sentinel create/remove).
- E2E verified with a TEMP db (logs/e2e_rebuild_warning.py, deleted after):
  real `etylearn.py build` on the lite dump showed the sentinel mid-build and
  none after; HTTP server showed rebuilding null -> {since} -> null.
- NOTE: the full rebuild running since 17:34:55 (other session, worktree
  code) predates this change, so it creates NO sentinel; the user's running
  webapp (PID 22800, started 15:27) also predates it and must be restarted to
  pick up the warning. logs/watch_sister.py (this session's background
  watcher) still verifies the sister graph when that build finishes; delete
  it afterwards.
- Editing caveat learned: read_file/edit tools fail on etylearn.py/webapp.py
  in this environment ("File not found"); edits were done via python inline
  scripts (universal-newline read, write with newline='\r\n'). Also heredoc
  transport collapses double backslashes - avoid backslash escapes in
  generated code (use print() instead of f.write(... + '\n')).

## Outcome (2026-12-28 17:59): sister graph verified complete post-rebuild
- Other session's full rebuild finished 17:58:52 (11,121,531 lines). Watcher
  (logs/watch_sister.py, deleted after) confirmed on the finished DB:
  gmw-pro/swester + gem-pro/swestēr entries present; sister/en = 10 nodes /
  9 reduced edges with the full chain sister -> suster -> sweostor ->
  *swester (gmw-pro) -> *swestēr (gem-pro) -> *swésōr (ine-pro); all 5
  watcher checks PASS, exit 0. Other session independently verified the same
  + check_mmd.py passes + its three new -éh₂ -> -h₂ edges resolve.
- Confirms the user's missing-node report was purely the half-built-DB
  artifact; no parser bug, no further rebuild needed. Running webapp (old
  code) reads the db per request, so a browser refresh already shows the full
  graph; restarting the webapp process additionally enables the new
  rebuild-warning banner (commit 534a492, unpushed).

## Ety/etymon suppression impact report (2026-12-28 evening, main-checkout session)
- User question: what would we lose if we ignored ALL other templates whenever
  ety/etymon is present in a line's etymology_templates list? Answer: a lot.
- Tooling (all in logs/, read-only vs input/): report_ety_suppression.py
  (single-pass group-buffered scanner, both parsers main 534a492 + worktree
  58efd81, presence-based + yield-based rule variants, loose/strict edge keys),
  crosscheck_ety.py (vs built DB: worktree 150/150 exact, main 146/150 with
  only known affix vs affix-base rel-label diffs), reach_check_ety.py
  (BFS reachability spot-check on the 150 examples), lite_rule_demo.py
  (temp-DB rule vs no-rule ancestry diff on trigger words).
- Full-dump results (logs/ety_suppression_results.json, scan 364s, 0 errors):
  935,014 lines with ety; 217,220 lines with BOTH ety and other relation
  templates (2.0% of lines, 23% of ety lines); 95,272 words lose >=1 parent;
  107,476 distinct child->parent links vanish (2.6% of 4,074,755 word-level
  DB edges; worktree parser agrees: 107,057). Strict (with rel): 197,149 main
  / 152,828 worktree. Yield-based variant barely helps (-3.8%).
- Losses concentrate in de (64.5K) + it (49.8K) = 58%, and in
  suffix/prefix/compound/surf templates (loss rate ~2/line vs inh 0.33,
  af 0.08). Reachability spot-check: >=58% of sampled lost parents become
  unreachable (lower bound; approx overestimates survival). Lite demo:
  mother/en 22->17 nodes, sister/en 10->6, modren/enm 10->8 under the rule.
- 2.3% of line-level losses carry a different child etym_id than the ety
  edges (suppression bleeds across etymology sections). Reverse direction:
  ety mentions 65,773 parents plain templates don't - partial overlap both ways.
- Report: logs/ety_suppression_report.md. Conclusion: edge-level dedup
  (same parent AND rel) loses zero parent links; line-level suppression does not.
- Coordination: PIE session (worktree) finished the full rebuild 17:58:52
  (4,433,594 edges) and planned lite-sync branch push/PR; told them our
  read-only report was done, no DB writes made by this session.

## Dump trim analysis (2026-12-28 ~19:06, main checkout, read-only)
- Goal: shrink input/data.jsonl (26.6 GB) + speed rebuilds by dropping unused fields.
- Build reads ONLY word, lang, lang_code, pos, etymology_templates (name+args; edge gloss from args t/t1). Verified in etylearn.py build loop + extract_entry; make_lite.py KEEP_FIELDS matches exactly.
- Samplers (read-only; ran while worktree rebuild PID 18896 was in progress, added CPU/IO contention - build pace dipped 14.5K->13.1K lines/s): logs/trim_sample.py (16x20MB windows = 335MB), logs/trim_sample2.py (8x12MB = 100MB). Results: logs/trim_sample_results.json, logs/trim_sample2_results.json.
- Field byte shares: forms 41.3%, senses 18.8%, etymology_templates 7.9%, head_templates 4.3%, categories 3.4%, sounds 3.1%, translations 2.8% (only 1.9% of lines but avg 3.7KB), etymology_links 1.6%, etymology_text 1.3%. Kept-5-fields ~11% of bytes.
- Template internals: expansion = 74% of etymology_templates bytes and is NEVER read by etylearn.py/webapp.py/make_lite.py; name+args = 22%. Unknown-name templates (cog, affix, glossary, yesno, doublet, etymid...) = 22% of name+args bytes, produce no edges today - do NOT drop them (would freeze out future parser support).
- Estimates: trimmed FULL dump (all 11.1M lines kept, 5 fields, templates whole) ~2.9-3.2 GB (-88%); also stripping template expansion ~1.3-1.5 GB (-95%). DB output identical (code-verified; lite-dump crosschecks previously showed edge equality).
- Build speed: json.loads 19.3us -> 3.5us per line (5.5x, measured under contention) but parse is only ~25-30% of per-line build time (rest: extract_entry on 29% of lines, sqlite inserts, loop overhead; BATCH=20000, commit per flush, no PRAGMAs) => model predicts only ~1.2-1.3x overall (15 min -> ~11-13 min) plus I/O savings. Bigger build-side levers: sqlite pragmas (synchronous=OFF, journal_mode), larger BATCH/single transaction, extract_entry optimization.
- 70.8% of lines have NO etymology_templates (31.6% of bytes); field-trim shrinks them to 6% of raw size. Dropping those lines entirely would save only ~0.5 GB more but changes entries/POS semantics - not recommended without care.
- Coordination: ety/etymon session's watcher (PID 14948, logs/watch_rebuild_mother.py) fires when the worktree rebuild (PID 18896, parser 019c709, started 18:55) finishes - avoid heavy dump I/O until then. Awaiting user choice: implement trimmer (Option A ~3GB keeps templates whole vs Option B ~1.4GB also strips expansion), run after rebuild finishes.

## Dump trim + build-speed analysis round 2 (2026-12-28 19:23, main checkout)
- User bar: only strip fields 100% sure never used; wants per-field content examples, senses glosses-vs-examples pricing, batch-size/RAM/SQLite analysis with % of total build time.
- logs/trim_sample3.py (12x16MB=201MB sample): senses = 19.5% of dump but glosses only 2.11%, examples 2.26% (text 0.81%); sense-level categories = 44% of senses bytes, links 13%. forms internals: tags 55%, form 22%, source 15%. sounds: tags 26%, ipa 19%, mp3/ogg URLs ~34%. translations: sense 45%, word 18%. head_templates: args 47%, expansion 42%. Content examples for all big fields in logs/field_examples.md (forms=inflections incl. plurals/conjugations/comparatives; senses=glosses+quotation examples; categories=topical + etymology-related category strings; sounds=IPA+audio URLs; translations=per-sense tables; etymology_links=[word, wiktionary-link] pairs; etymology_text=rendered "Etymology tree" prose; head_templates=headword-line rendering). All verified 100% unused via grep across etylearn.py/webapp.py/make_lite.py.
- Variant pricing (GB, full 26.6GB dump): A(5 build fields)=3.03, B(A minus template expansion)=1.31, A+glosses-only senses=3.59, B+glosses=1.87, A+senses-minus-examples=7.63 (sense categories/links remain - not worth), A+full senses=8.23.
- logs/batch_bench.py: 294K real lines via real parser, exact build write path replayed into temp DBs, 11 variants, ALL row counts identical. Write-phase relative gains: b100k -41%, b500k -50%, single_tx -53%, sync_off -41%, jmem+sync_off -46%, cache200m -29%, idx_after ~0%, combo(journal MEMORY+sync OFF+cache 200MB+batch 100K) -65%. Batch RAM measured: 20K~20MB, 100K~59MB, 500K~170MB in flight. Machine: 27.8GB RAM total / 17.8GB free; D: = 476GB SK Hynix NVMe, 14.4GB free.
- SCALE CAVEAT: sample DB tiny; modeled baseline 401s vs real 908s. Real build pace curve (main log, 16:20 build, 998.6s): 500K-line intervals grow from 21-36s early to 55-69s late while parse/line is constant => write path ~60-65% of total build time (grows ~26->88 us/line as DB grows), parse ~20-25%, read+extract ~10-15%. SQLite tuning attacks the dominant share; dump trimming only speeds parse (max ~18% of total).
- logs/full_bench.py: full-scale streaming bench (real parser, component timers, 500K milestones), variants b100k/b500k/combo/combo_single, launched 19:23:25 as background process process-5e6154a846d0-bc7ecaead174b86884d7f820 (python PID 7432), ~40-50 min. Temp DBs in logs/bench_tmp (deleted per variant), results incremental in logs/full_bench_results.json. input/etym.db NOT touched. Queued heads-up to ety/etymon session (8dbe0cb1) to avoid concurrent full-dump scans.
- Session churn noted: PIE session (2a3e64c6) archived between 19:15-19:23, its worktree etylearn-aaec89500f92 cleaned (log gone); new worktree etyxplore-f3df5716ffec exists with no session in list owning it.

## Full-scale bench round 1 done (2026-12-28 20:01, main checkout)
- logs/full_bench.py ran 4 variants over the full dump (11,121,531 lines each, ALL row-identical: 11,071,756 entries / 4,476,196 edges - note: main-checkout parser, worktree parser 019c709 that built current etym.db gives ~4.43M edges, ~1% fewer; timing impact negligible). Results: logs/full_bench_results.json.
- CLEAN runs (no concurrent processes): b100k 619.0s total (write 364.6s = 59%, parse 169.0s, extract 34.1s, read 2.7s, 111 flushes), b500k 459.9s (write 222.2s, 23 flushes). vs real build 907.5s (batch 20K defaults, mild contention, worktree parser): b100k -31.8%, b500k -49.3% of total build time.
- CONTAMINATED runs: combo 549.2s (write 87.4s) and combo_single 498.3s (write 70.0s) overlapped the ety/etymon session's watcher PID 18508 (logs/watch_bench_then_yield.py, started 19:45:56). Their write phase (timed inside flush) is still valid: pragmas cut write 76-81% vs b100k. But totals carry untimed overhead (~200s vs ~30-49s for clean runs) - suspected dump-read slowdown as DB grows + watcher contention. Round 2 will re-run cleanly.
- Pace curves (interval s per 500K lines): ALL variants degrade late as DB grows (b100k up to 50s, combo up to 45s, b500k least, max 29s). b500k degrades least => fewest/largest commits best at scale.
- Disk: logs/bench_tmp verified EMPTY (0 bytes) after round 1; D: 14.41GB free; peak usage <1GB (one ~534MB temp DB at a time, deleted per variant). User warned about disk space - keep peak low, confirm before any multi-GB artifact (trimmed dump ~3GB not created).
- Coordination: sent start_turn message to ety/etymon session (8dbe0cb1): round 2 (combo500k, combo500k_single, clean combo re-run; ~25 min) gated on their scan PID 14848 (report_ety_suppression.py, started 19:59:23, ~6 min) exiting; asked them to hold further full-dump scans until round 2 done. Their scan is read-only, output logs/ety_suppression_results_yield.json.
- Round 2 launcher: logs/run_round2.sh (waits for PID 14848 exit, max 20 min, then runs full_bench.py --variants combo500k,combo500k_single,combo). full_bench.py VARIANTS extended with combo500k/combo500k_single.

## Coordination update (2026-12-28 20:04)
- Ety/etymon session gave green light for round 2; their scan PID 14848 ETA ~20:05, watcher PID 18508 exits with it, they hold all further full-dump scans until my round-2-done message. Nothing else queued on their side.
- Timestamp correction (queued back to them): my bench exited 19:58:54, their scan started 19:59:23 (29s later) - scan never overlapped bench; only the polling watcher (18508, from 19:45:56) was concurrent during combo/combo_single, likely cause of inflated parse/overhead if it polls aggressively.
- They flagged row counts: current input/etym.db = 11,071,367 entries / 4,479,678 edges (worktree @019c709) vs my bench 11,071,756 / 4,476,196 (main parser) - parser rev difference, already caveated.
- Round-2 wrapper process-5e6154a846d0-e5b7dab09d0938e24d5f00fc (bash logs/run_round2.sh) armed at ~20:02, waiting on PID 14848 exit (max 20 min), then runs full_bench.py --variants combo500k,combo500k_single,combo (~25 min). Will report final table + message other session when done.

## Round 2 in progress + new session (2026-12-28 20:22)
- NEW session bf1bf0f0 "Multilingual examples regeneration" (main checkout): user asked it to add 31 EN/DE/RO triggers to make_lite.py (committed 3c233bd) + regenerate lite dump/db/examples. It needs one ~2-3 min full-dump scan (make_lite run writes input/data.lite.jsonl + examples/) and is HOLDING it until my round 2 done; asked for a 'go' message. Told it: hold, round 2 ETA ~20:33, will message 'go'.
- Round 2 (PID 14384, started 20:12:55 after ety/etymon scan PID 14848 exited ~20:12): combo500k DONE clean 20:18:05 = 309.0s (35,992 lines/s, write 70.1s, parse 176.2s, extract 35.2s, counts 11,071,756/4,476,196 identical) => -66% vs real 907.5s build, -33% vs clean b500k (459.9s). combo500k_single running (~39-40K lines/s, done ~20:23), then clean combo re-run ~10 min.
- Webapp restarted at 20:14:45 (old PID 22800 gone, new PID 16884 webapp.py) - by user or the new session; it is up. Old webapp log shows ancestry_mmd tracebacks (line 119) - from earlier DB-rebuild window probably.
- Disk: logs/bench_tmp/full_combo500k_single.db ~537MB at 20:21 (within <1GB peak pattern, auto-deleted per variant). D: was 14.41GB free at 20:01.
- Ety/etymon session (8dbe0cb1) committed 7ed381c (yield-based suppression variant results) on main between my commits - no conflicts.

## Round 2 done - final bench table (2026-12-28 20:31, main checkout)
- All 6 variants row-identical (11,071,756 entries / 4,476,196 edges, main-checkout parser). logs/full_bench_results.json committed.
- FINAL clean totals vs real build 907.5s (batch 20K defaults): b100k 619.0s (-31.8%), b500k 459.9s (-49.3%), combo (100K+pragmas, clean re-run) 488.6s (-46.1%; round-1 549.2s was watcher-contaminated), combo500k (500K+pragmas) 309.0s (-66.0%) = WINNER, combo500k_single 313.9s (-65.4%, single tx adds nothing), combo_single 498.3s (round-1, contaminated, not re-run).
- Write phase: b100k 364.6s (59% of its total) -> b500k 222.2s -> combo 82.9s -> combo500k 70.1s / combo500k_single 66.6s. Pragmas cut write ~81% at full scale; batch 500K cuts commits 111->23. Parse ~169-186s across runs (noise), extract ~34-39s.
- WINNER CONFIG for etylearn.py build: BATCH=500000 + PRAGMA journal_mode=MEMORY, synchronous=OFF, cache_size=-200000 (per-connection, build-time only; crash mid-build can corrupt DB but build deletes/recreates DB anyway). Rebuild 15.1 min -> ~5.2 min. NOT yet applied to etylearn.py - asked user.
- Hand-offs sent: 'go' to bf1bf0f0 (lite-regen, its ~3-min make_lite scan window clear), round-2-done to 8dbe0cb1 (ety/etymon, released its scan hold). Both delivered start_turn ~20:32.
- Disk verified after round 2: logs/bench_tmp EMPTY (0 bytes), D: 14.41GB free, only webapp PID 16884 running. Webapp restart at 20:14:45 was NOT the lite-regen session - presumably the user (banner pickup).
- Still open: trimmed-dump variant choice (A 3.03GB / A+glosses 3.59GB / B 1.31GB / B+glosses 1.87GB) - user has the field examples (logs/field_examples.md), no decision yet; nothing multi-GB created (disk concern).

## Coordination log (2026-12-28 ~20:32, main-checkout session)
- Bench session ("Database dump trimming") round 2 DONE ~20:31, exit 0; my
  full-dump scan hold RELEASED. Bench winner config: batch 500K +
  journal_mode=MEMORY + synchronous=OFF + cache_size=-200000, per-flush
  commits -> 309.0s vs 907.5s real build (-66%); write phase 364.6s -> 70.1s
  (-81%). All variants row-identical (11,071,756 entries / 4,476,196 edges,
  main-checkout parser rev). NOT applied to etylearn.py build - needs user
  say-so. Results: logs/full_bench_results.json (their commit 9aafe19).
- My suppression-report queue is EMPTY; no full-dump scans planned unless
  the user asks. Yield-variant work committed as 7ed381c.
- Lite-regen session (bf1bf0f0 "Multilingual examples regeneration", working
  in D:/etylearn) has the go for its ~3-min dump scan - stay clear of
  input/data.jsonl while it runs. It added 31 EN/DE/RO triggers to
  make_lite.py (commit 3c233bd); its scratch logs/precheck_triggers.py is
  untracked - not mine, do not commit.
- Webapp restarted 20:14 (PID 16884) - rebuild-warning banner (534a492)
  now live. PIE session archived after pushing its PR; its worktree dir
  was removed (my scanner now runs main-parser-only).

## Winner config APPLIED to etylearn.py (2026-12-28 20:35, main checkout)
- User chose "apply as build defaults". Edits in _build_database: BATCH 20000 -> 500000; after connect, PRAGMA journal_mode=MEMORY, synchronous=OFF, cache_size=-200000 (per-connection, build only) with explanatory comment incl. crash-safety tradeoff.
- Verification: A/B build on first 500 lines of data.jsonl (logs/smoke_*.db, deleted after): old code vs new code produce ROW-IDENTICAL langs(272)/entries(502)/edges(397)/meta. Full-scale bench already proved all 6 config variants row-identical (11,071,756/4,476,196).
- Unit tests (test_etylearn.py) DEFERRED: they read input/data.lite.jsonl which bf1bf0f0's make_lite.py (PID 20372) is still rewriting; that session plans check_mmd.py + unit tests after its rebuild. Re-run tests once their scan finishes.
- Note to 8dbe0cb1 (relayed in final reply): user chose defaults, wired in by this session - do not add a conflicting --fast flag.
- Expected effect: full rebuild ~15 min -> ~5 min. Trimmed-dump variant choice still open (no multi-GB artifact created).

## Multilingual lite regen: 31 new EN/DE/RO triggers (2026-12-28 ~20:40, session bf1bf0f0)
- User request: add EN water/fire/earth/air/daughter/son/sun/moon/sky; DE Mutter/Vater/Bruder/Schwester/Wasser/Feuer/Erde/Luft/Sonne/Mond/Himmel; RO mamă/tată/frate/soră/apă/foc/pământ/aer/soare/lună/cer to the lite examples; regenerate lite dump + db. TRIGGERS now 35 pairs (commit 3c233bd).
- Pre-check vs input/etym.db (read-only, logs/precheck_triggers.py, deleted): all 35 resolve; union closure 225 nodes / 17 langs (ang,de,en,enm,es,fro,gem-pro,gmh,gmw-pro,goh,grc,ine-pro,itc-pro,ja,la,non,ro).
- Coordination: held the full-dump scan until bench session 4bfbb82e sent 'go' (~20:31, round 2 done). make_lite.py then scanned 11,121,531 lines in 126.6s, kept 287 lines -> input/data.lite.jsonl (405.3 KB), coverage OK (all 225 closure nodes found); 35 examples written from the full DB. Lite DB rebuilt with main code: 17 langs / 301 entries / 597 edges.
- VERIFICATION: logs/verify_lite.py (committed, reusable: `python -X utf8 logs/verify_lite.py`) compares full-vs-lite ancestry mmd + examples fences for all TRIGGERS.
  - 27/35 byte-identical (full db == lite db == example fence). Examples match the FULL db for all 35.
  - 8/35 differ full-vs-lite under MAIN-code lite build: brother, son, sun, moon (en); Bruder, Sonne, Mond (de); frate (ro).
  - ROOT CAUSE (proven, PRE-EXISTING): input/etym.db was built 19:10 by WORKTREE parser 019c709 (branch vibe/list-all-entries-for-reconstruction = PR #6, NOT merged to main; merge-base check: 22ec421 not ancestor of HEAD). Extraction differences vs main: (1) bare arg-2 ety/etymon {{etymon|lang|word}} -> 'derived' edge (ETY_DEFAULT_REL; main skips these) — explains missing *meh₁-/*med-, *sóh₂wl̥ etc. edges; (2) main_entry_id collapses each line to ONE main etymology id (main keeps all distinct ids) — explains son/en edge attached to a different node and the _1 variant nodes (*-h₂ collective nouns, *sunnô, *-ô adverb/agent, *meh₁-/*med- measure).
  - Control experiment 1: the OLD 78-line dump (git show HEAD:input/data.lite.jsonl) rebuilt with main code ALSO mismatched the current full db (mother 23n/25e vs 22n/23e, brother 14n/15e vs 13n/12e) => skew predates this regen.
  - Control experiment 2: building the NEW lite dump with 019c709 code (git show 019c709:etylearn.py to scratch, build --no-sync-lite) reproduces the full db BYTE-IDENTICAL for all 35 triggers (queried with 019c709 code on both sides). Query code (bfs/reduction/emit) produces identical output under main vs 019c709 on the full db => committed examples are parser-rev-independent; only BUILD-time extraction differs. Scratch (logs/wt019/, old_lite.*) deleted; reproduce via git show 019c709:etylearn.py.
  - Implication: cloud sessions building from the committed lite dump with MAIN code get main-parser graphs, smaller for those 8 words than the committed examples (full-db graphs). OPEN DECISION with user: merge PR #6 parser into main (then rebuild lite db; examples unchanged) vs ship as-is + document.
- RO data reality: pământ and aer have entries but ZERO ancestry edges (prose-only etymologies, not template-parsed) -> 1-node examples; other RO graphs small (2-11 nodes).
- check_mmd.py quirks found: (1) `all(check(p) for p in argv)` short-circuits at the first PROBLEMS file (only 12/35 files checked when aer_ro.md failed); (2) orphan rule flags the single node of edgeless graphs although the code comment says "every node except root" -> aer_ro.md (and pământ_ro.md once reached) flagged, exit 1. OPEN DECISION with user: minimal fix (exempt edgeless graphs + evaluate all files) vs leave red + document.
- Unit tests re-run AFTER the lite rebuild (bench session had deferred them, see their 20:35 note): 62 tests OK (main code, post-bfdc1fa).
- mother/brother examples changed vs previously committed versions because those predated the 19:10 worktree-parser full rebuild (mother 22->23 nodes adds *trom suffix chain; brother 13->14 adds *-h₂ collective-nouns node); new versions match the current full db.

## SESSION CONCLUDED (2026-12-28 20:57)
- Unit tests: 62/62 OK with the new build defaults (run after bf1bf0f0 finished regenerating data.lite.jsonl, its commit cb55893).
- Squash review: this session's 7 commits (ab01c16, 800da03, 00cd75a, d7fb1ac, 70c710a, 9aafe19, bfdc1fa) are all additive, none reverted by a later commit; the breadcrumbs-only ones are interleaved with sister sessions' commits on shared main (7ed381c, 3c233bd, 8b77018, cb55893) -> NOT squashed (would rewrite sister sessions' history; no reverted changes to clean up).
- Push to origin BLOCKED at conclusion: origin/main had moved ahead (PR #6, the PIE worktree branch, merged on GitHub) -> merge in progress per user instruction (see next section).
- Left untouched in working tree (not mine): modified check_mmd.py + untracked logs/precheck_triggers.py (bf1bf0f0's session, currently waiting_for_user).
- Open items for future sessions: trimmed-dump variant choice (A 3.03GB / A+glosses 3.59GB / B 1.31GB / B+glosses 1.87GB; content examples in logs/field_examples.md, pricing in logs/trim_sample3_results.json); next full rebuild automatically uses the new defaults (~5 min expected vs ~15 min before).

## Final independent review + reconstruction tail fix (2026-12-28)

- Explore subagent reviewed all nine session commits and recommended KEEP for
  every one / SQUASH none: distinct investigation, parser, verification, sync,
  artifact, and origin-integration changes; no implementation was reverted.
- It found one concrete edge case in list_reconstruction_entries.py: the final
  unterminated-line path checked lang_code but not word, so a nested word
  prefilter hit could become a false entry. Fixed with shared entry_matches()
  for normal + tail paths. Two actual-CLI subprocess tests cover a no-newline
  nested-word false positive and a genuine exact match. Final suite: 77/77.

## Merge origin/main (PR #6, PIE worktree branch) into local main (2026-12-28 ~21:05, per user instruction)
- Trigger: push at conclusion rejected (non-FF); origin/main had PR #6 merged on GitHub (parser 58efd81 bare arg-2, 019c709 lite auto-sync after full builds, -eh2->-h2 fix c926479/5eed58b, lister tail fix 9680c83, conflation report + scan scripts).
- Merge result: etylearn.py / make_lite.py / test_etylearn.py AUTO-MERGED cleanly. Verified merged etylearn.py == origin/main version + ONLY my bfdc1fa pragmas block + BATCH=500000 (git diff origin/main -- etylearn.py shows just those). Merged make_lite.py == origin/main + ONLY the 31 new TRIGGERS (35 total, verified by import). Both compile (py_compile OK).
- Conflicts resolved: .vibe/BREADCRUMBS.md (union of both appended tails; fixed my inaccurate "Pushed main" line) and input/data.lite.jsonl (took --ours cb55893 35-trigger version as placeholder, then REGENERATED with merged make_lite.py - see below).
- check_mmd.py untouched by merge (remote never touched it); bf1bf0f0's uncommitted edit (root-node orphan exemption + evaluate-all fix, user-chosen) preserved in working tree; they will verify + commit it after my push.
- Heads-ups queued to bf1bf0f0 + 8dbe0cb1 before merging; both holding builds/scans.
- Post-merge: regenerated lite artifacts with merged make_lite.py (full dump scan), ran merged test suite, committed merge, pushed main. Details in next section.

## Merge completed + pushed (2026-12-28 ~21:15)
- make_lite.py regen with merged code: 112.1s full-dump scan, closure 225 nodes (matches bf1bf0f0 precheck), 287 lines kept -> input/data.lite.jsonl 405.3KB, etym.lite.db + 35 examples published (atomic temp-dir publish; input/etym.db only read via SELECTs, never written).
- Merged test suite: 77/77 OK (merged test_etylearn.py == origin/main version; local had made no test changes since merge-base 42c566c - remote added the 15 extra tests).
- Merged etylearn.py == origin/main + only bfdc1fa pragmas; merged make_lite.py == origin/main + only the 31 new TRIGGERS (35 total). Both verified via git diff origin/main.
- Merge committed and pushed to origin/main. bf1bf0f0's uncommitted check_mmd.py edit + logs/precheck_triggers.py left untouched/unstaged; they will verify check_mmd against the regenerated examples and commit it themselves.

## Merge cade5b0 pushed to origin/main (~20:35, bench session per user instruction)
- PR #6 merged into local main keeping BOTH sides: parser is now
  019c709-line (ETY_DEFAULT_REL arg-2 fix, -eh2) PLUS main's AFFIX_BASE_RELS
  affix/base roles; build pragmas applied from bfdc1fa (BATCH=500000,
  journal_mode=MEMORY, synchronous=OFF, cache_size=-200000). Lite
  regenerated with merged code: 287 lines, 35 examples, closure 225 nodes;
  merged suite 77/77 OK. Main's parser now matches the parser that built
  the current input/etym.db.
- Implication for my suppression artifacts: report_ety_suppression.py's
  "main" parser is now effectively the DB-build parser; the old
  dual-parser caveat (main 534a492-line vs worktree 019c709) is retired.
  Report numbers were computed pre-merge; loose loss agreed within 0.4%
  between the two parsers, so conclusions hold. Future scans can run
  single-parser.
- Working tree note: check_mmd.py shows as modified - NOT mine (another
  session's uncommitted work); left untouched. Not pulling/restarting
  anything while the lite-regen session works in this checkout.
- All holds released; my queue empty.

## Post-merge resolution + check_mmd fix (2026-12-28 ~21:00, session bf1bf0f0)
- Bench session 4bfbb82e merged origin/main (PR #6: parser 58efd81/019c709, -éh₂ fix, lite auto-sync) into main as cade5b0 per user instruction, keeping both sides (their parser + bfdc1fa build pragmas + our 35 TRIGGERS), regenerated lite artifacts with merged code (287 lines, 35 examples, closure 225 nodes), pushed. Merged suite 77/77 OK.
- SKEW RESOLVED: logs/verify_lite.py now reports 35/35 PASS (full db == lite db == examples fences, byte-identical) under merged code — exactly as the pre-merge control experiment predicted (019c709-parser build of the lite dump reproduced the full db 35/35). The 8 previously-skewed triggers (brother/son/sun/moon en, Bruder/Sonne/Mond de, frate ro) now match.
- check_mmd.py fixed per user choice: (1) orphan rule exempts root nodes (no incoming edges) — covers single-node graphs (ro aer/pământ, no parsed ancestry) and isolated root etymology variants (ro cer id:(none)); (2) evaluates all files instead of all() short-circuit (previously only 12/35 files were checked). Verified: 35/35 regenerated examples OK, exit 0; temp-file edge cases confirm unknown-node refs / bad headers / unrecognized lines still flagged and no short-circuit.
- HONESTY NOTE: with the root exemption the orphan check can no longer fire on any input (isolated nodes always lack incoming edges) — documented in the code comment; user informed and offered outright removal as a follow-up. Other structural checks unaffected. 77/77 unit tests OK post-merge.

## Conclusion (2026-12-28 ~21:30, session bf1bf0f0)
- User asked to conclude. Commits investigated: 3c233bd (35 TRIGGERS), cb55893 (lite dump + 35 examples + logs/verify_lite.py), 0296c58 (check_mmd root-exemption + no-short-circuit fix) - none reverts another; interleaved with other sessions' commits and 3c233bd/cb55893 already on origin/main via merge cade5b0's push, so no squash (also no longer required: AGENTS.md conclude rule simplified in 5245daa to just "push").
- Post-merge state re-verified green before push: verify_lite 35/35 byte-identical full-vs-lite, check_mmd 35/35 examples OK exit 0, 77/77 unit tests OK.
- Pushed main (fast-forward from cade5b0): 10ff6e3 (bench breadcrumbs), 0296c58 (check_mmd fix), 5245daa (AGENTS.md instruction simplification), plus this note.

## /ancestry page + entry_json (2026-12-28 ~21:41, this session)

- User request: ancestry page on its own URL, rendering the mermaid graph PLUS
  the entry's trimmed dump JSON. Data-source question asked (user chose:
  store in DB at build, not sidecar offset index / lite-dump-only). User then
  corrected "full dump line" -> trimmed JSON entry, and for the rebuild:
  "exclude expansions, keep templates and args".
- etylearn.py: KEEP_FIELDS constant (make_lite.py now does
  KEEP_FIELDS = etylearn.KEEP_FIELDS); trim_entry() = KEEP_FIELDS strip with
  template 'expansion' keys dropped; build stores one entry_json row per valid
  dump line (source_id PK) via entry_json_batch in flush(); get_entry_json()
  returns None on old-schema DBs (OperationalError caught) / unknown ids.
- webapp.py: GET / is now a plain GET form (action=/ancestry); GET /ancestry
  renders server-side HTML: graph (mermaid.js CDN; mmd embedded as a JSON JS
  literal with '</' -> '<\/'), warning, mermaid-source details, and the trimmed
  entry pretty-printed in <pre id="entry-json"> (html.escape'd). Ambiguous ->
  choice list linking to /ancestry?...&source_id=..&etym_id=.. ; errors -> 400
  page. /api/status + /api/ancestry unchanged; ancestry_mmd() now wraps the new
  ancestry_data() (extra keys: lang_name, pos, source_id, etym_id, entry).
- Tests: 88/88 (was 77; +11). entry_json content verified against an
  independent reference_trim() of the lite dump lines (duplicate keys handled
  via sets of canonical JSON); live HTTP tests of /, /ancestry success,
  choices, selected-entry, 400 cases.
- Size measured (300K-line sample at 4 dump offsets): full KEEP_FIELDS trim
  ~326 B/entry -> ~3.6 GB; expansions dropped ~148 B/entry -> ~1.6 GB.
  User chose expansions dropped (D: 97% full, ~15 GB free at the time).
- Commits: 62e6a52 (feature), 3133eed (expansion drop). NOT pushed.
  User's own AGENTS.md modification left uncommitted (not mine).
- FULL REBUILD RUNNING since 21:41:24 as background process
  process-37f65c0558c2-c29223ee66aaf83ab7ded28c (`python -X utf8 etylearn.py
  build` from D:/etylearn, includes automatic lite sync). Old etym.db deleted
  at start; expect new db ~2.5 GB (0.86 + ~1.6 entry_json). A webapp (old
  code) was polling /api/status until 21:41 - it shows the rebuild banner;
  restart it after the build to pick up the new /ancestry page.
- TODO next turn: verify build exit 0 + sentinel removed; entry_json count ==
  entries count; spot-check entry_json vs lite dump lines for shared entries
  (expansions stripped on both sides); HTTP smoke test
  /ancestry?word=mother&lang=en on the real DB; check git status for
  regenerated tracked files (input/data.lite.jsonl, examples/) and commit if
  changed; final breadcrumbs + summary to user.

## /ancestry + entry_json + example JSON: DONE (2026-12-28 ~21:55, this session)

- FULL REBUILD COMPLETED exit 0 (process-37f65c0558c2): 11,121,531 lines in
  366.0s (fast defaults), 11,071,367 entries == entry_json rows,
  4,479,678 edges, new input/etym.db = 2.5 GB (0.86 + ~1.6 entry_json,
  expansions dropped per user). Sentinel removed. D: ~13 GB free after.
- NOTE: the build's `from make_lite import sync_lite` is a DEFERRED import
  (runs after the main scan), so it picked up the write_examples JSON-section
  code edited mid-build - the sync published examples WITH JSON sections and
  its main-vs-lite byte-identity check passed with them.
- entry_json independently verified: for all 287 lite-covered entries, the
  full DB's stored trim == reference trim (KEEP_FIELDS minus template
  expansions) of the lite dump lines; 0 missing, 0 mismatched.
- write_examples (make_lite.py): new root_entry_json() (all entries rows of
  the root word, ORDER BY source_id; [] on old-schema DBs via
  OperationalError catch) + root_json_section() (one ```json fence; bare
  object for a single root entry, array for several; wording 'the N root
  entries'). Examples regenerated from the rebuilt main DB; main-vs-lite
  byte-identical (35 files); input/data.lite.jsonl regenerated
  byte-identical (untouched in git).
- Verification all green: check_mmd.py 35/35 OK; logs/verify_lite.py 35
  triggers 0 failures; 90/90 unit tests; live HTTP smoke test on the real
  DB: / form 200, /ancestry?word=modren&lang=enm 200 (graph div + entry-json
  + embedded mmd literal, no expansions), /ancestry?word=mother&lang=en
  choices page with 4 links ALL resolving 200 with per-entry entry-json
  (source_ids 17912-17915), unknown word 400, /api/ancestry unchanged.
- SMOKE-TEST GOTCHA: when following choice hrefs in a script, html.unescape
  the href and request it as-is; re-encoding the '+' in etym_id=female+parent
  causes a spurious 400 (double-encoding bug in the test, not the app).
- Commits (all on main, NOT pushed): 62e6a52 feature, 3133eed expansion drop,
  d6f5f85 breadcrumbs, 73bcb47 write_examples JSON, dccbdeb examples regen +
  wording fix + this note. User's own AGENTS.md edit still uncommitted.
- User action left: restart the running webapp (old code) to pick up the new
  /ancestry page; optionally push when concluding the session.

## SESSION CONCLUDED (2026-12-28 ~23:05)

- Squash review per AGENTS.md: 62e6a52 (entry_json WITH expansions) +
  3133eed (drop expansions after user's mid-session correction) were the
  add-then-revert pair -> squashed into ed42984 via cherry-pick -n on a
  temp branch off 71d9c9e; the rest replayed. Tree verified BYTE-IDENTICAL
  before/after (9296839eefaba5c24988e100c3b7e04ef5989f78b9caf39857818d7b849245c0,
  empty git diff). Hash mapping: 62e6a52+3133eed -> ed42984,
  d6f5f85 -> 7456785, 73bcb47 -> dcdd927, dccbdeb -> cd72b3c,
  6a3b255 -> a7cceb2, user's a34bd1c "archive" -> 8b0d9e9 (author
  Mihnea Mihai preserved, new hash only). Kept unsquashed (not revert
  patterns, per past practice): the two breadcrumbs status commits and
  the code-vs-artifacts pair (write_examples / examples regen).
- Final state pushed to origin/main (was 71d9c9e, fast-forward).
  90/90 unit tests pass on the final tree. Session archived per the
  user's updated AGENTS.md conclude rule.

## DUMP SCHEMA SESSION (2026-12-28 ~23:20, in progress)

- User asked for a JSON schema of the dump; chose FULL RAW kaikki.org dump
  (input/data.jsonl), not the trimmed KEEP_FIELDS shape.
- Deliverable: dump.schema.json (repo root, draft 2020-12). oneOf:
  wordEntry (99.55% of lines) / redirectEntry (title+redirect+pos
  "hard-redirect", 0.45%). 17 $defs. additionalProperties:false everywhere
  except template args maps (open string->string).
- Pipeline scripts (repo root): profile_dump_structure.py (full-dump
  profiler: exact top-level key stats on all 11,121,531 lines + deep
  recursive walk on every 20th line -> logs/dump_profile.json),
  summarize_dump_profile.py (-> logs/dump_profile_summary.txt),
  check_schema_coverage.py (profile vs schema key/type cross-check),
  validate_dump_schema.py (jsonschema validation, sample stride 100
  offset 7 = disjoint from profile sample, plus ALL special records),
  find_special_records.py (redirect/nopos/alt_of record shapes).
- Key empirical findings baked into the schema:
  - 2 record shapes; word/title disjoint and cover all lines.
  - pos missing on exactly 2 lines (Thesaurus: pages "nonsense"/mpt,
    "bicha"/pt) -> pos NOT in wordEntry.required.
  - descendants is a RECURSIVE tree {lang, lang_code, word?, raw_tags?,
    roman?, tags?, sense?, ruby?, descendants?} (newer than wiktextract
    README's {depth, templates, text} description).
  - 'english' and 'translation' appear as duplicate fields everywhere.
  - translations items carry BOTH code and lang_code.
  - link/ruby pairs and bold_*_offsets pairs are always exactly length 2.
  - top-level fields NOT in README: hyphenations (objects with parts),
    hyphenation (strings), redirects, anagrams, abbreviations, proverbs,
    instances, troponyms, etymology_examples, literal_meaning, source,
    info_templates, form_of, alt_of (14 lines), wikipedia (list).
  - NO top-level topics/wikidata in this dump; NO sense-level translations.
- Field descriptions sourced from wiktextract README (copy at
  logs/wiktextract_README.md, format section lines 636-810) + profile.
- Cleanup before commit: delete scan_dump_structure.py (superseded first
  draft) and logs/dump_profile.json (1.6MB, regenerable; summary kept).
  Previous sessions committed logs/ artifacts, so keeping summary +
  special_records.txt + wiktextract_README.md matches convention.
- NOTE: input/data.lite.jsonl lines will NOT validate against this schema
  (trimmed KEEP_FIELDS shape, no senses) - schema describes the RAW dump.

### Schema validation round 1 + fix (2026-12-28 ~23:30)

- Round 1 validation (160,847 records: 1% sample stride 100 offset 7 +
  ALL 50,149 special records): 483 failures (0.30%), ALL oneOf, ALL the
  same pattern: word records carrying original_title (Reconstruction:
  pages). 483 ~= expected original_title count in a 1% sample (~488 of
  48,750 total) -> single systematic gap, not random noise.
- Bounded scan (first 5M lines): original_title appears ONLY on word
  records (5,147 records, 430 keysets, all standard word fields +
  original_title), never on title records in that range.
- Fix: original_title added to wordEntry.properties (kept in
  redirectEntry too, harmless). pos already optional (Thesaurus pages).
- validate_dump_schema.py now logs ONE compact line per failure (all
  failures, not just first 25) for pattern analysis.
- Round 2 validation running; expect ~0 failures.

### Schema FINAL (2026-12-28 ~23:35)

- Round 2 validation: 160,847 records (1% independent sample + all 50,149
  special records), 0 FAILURES. Schema also passes Draft 2020-12
  meta-schema check (jsonschema check_schema). Coverage checker: every
  profiled key/type covered.
- Final shape: 17 $defs, wordEntry 41 props (incl. original_title), sense
  29 props. pos optional (2 Thesaurus lines lack it).
- Committed (not pushed, per AGENTS.md): dump.schema.json + 5 pipeline
  scripts + logs/{dump_profile_summary.txt, special_records.txt,
  wiktextract_README.md} + this breadcrumbs file. Deleted before commit:
  scan_dump_structure.py (superseded), logs/dump_profile.json (1.6MB,
  regenerable via profile_dump_structure.py), empty failures file.

### LITE schema session (2026-12-28 ~23:50, in progress)

- User moved dump.schema.json -> specs/dump.schema.json (uncommitted move)
  and requested specs/dump-lite.schema.json with reductions:
  redirectEntry excluded; original_title + 21 listed root nodes removed;
  senses[] trimmed to glosses/form_of/alt_of/compound_of/instances/senseid;
  translations[] English-only (marked in schema); then (follow-up):
  form objects -> only 'form'; linkage objects -> only 'word';
  translation objects -> only lang_code/word/sense.
- Interpretation decisions (stated to user):
  - root nodes NOT in the removal list are kept (18 remain: word, lang,
    lang_code, pos, senses, forms, translations, etymology_text,
    etymology_links, etymology_templates, etymology_number, descendants,
    coordinate_terms, instances, derived, form_of, alt_of, redirects)
  - English-only marking moved to lang_code const "en" (required) because
    lang/code leave the translation object
  - unreachable $defs auto-pruned (sound, example, hyphenation,
    attestation, attestationRef, infoTemplate, offsetPair); rubyPair
    survives via descendant.ruby, linkPair via etymology_links
- make_lite_schema.py generates the lite schema from specs/dump.schema.json
  (re-runnable); validate_lite_schema.py verifies: meta-schema, ref
  integrity, 11 unit tests, and a simulation that transforms real dump
  records to lite form and validates them (stride sample + whole-file hunt
  for English-translation records + real alt_of records).

### JSONC friendly sketches (2026-12-28 ~23:55)

- User requested .jsonc companions: specs/dump.schema.jsonc (777 lines) and
  specs/dump-lite.schema.jsonc (113 lines). Format: nodes as keys with
  empty-string placeholder values (consts shown as-is, e.g. "en"), // comment
  after each line with the node description, (required) markers, arrays show
  a single example item (object with its nodes / pair / empty string),
  recursive descendant shown as [ {} ] with a recursion note, full schema's
  redirectEntry sketched as a commented block at the bottom.
- make_jsonc.py generates both from the .schema.json files and verifies each
  by stripping comments, json.loads, and comparing the skeleton node-by-node
  against the schema (both verified OK).

### LITE schema FINAL (2026-12-28 ~23:59)

- validate_lite_schema.py: meta-schema OK, ref integrity OK, 11/11 unit
  tests, simulation over all 11,121,531 lines: 22,138 lite records
  validated, 0 failures (109 redirect records skipped); whole-file hunt
  found 3 records with 9 real English translation entries - all validate
  against lang_code const "en"; 2 real top-level alt_of records OK.
- Committed: specs/dump.schema.json (user's move), specs/dump-lite.schema.json,
  specs/dump.schema.jsonc, specs/dump-lite.schema.jsonc, make_lite_schema.py,
  validate_lite_schema.py, make_jsonc.py, breadcrumbs. Not pushed.

## SESSION CONCLUDED (2026-12-28 ~23:59)

- Squash review per AGENTS.md: 2 session commits (6645da7 full schema +
  pipeline; f18dd64 user's move to specs/ + lite schema + JSONC sketches).
  NO squash: no add-then-revert pattern. Verified specs/dump.schema.json is
  SEMANTICALLY IDENTICAL to 6645da7:dump.schema.json (user's move also
  re-serialized formatting to indent=2 expanded style; parsed objects
  compare equal) - a rename+reformat, not a revert. Two distinct user
  requests -> kept separate, per past practice.
- Pushed to origin/main (fast-forward, was ahead 2 + breadcrumbs commit).
- Session archived per conclude rule.

### make_pruned.py - JSONC-driven field pruner (2026-12-29 ~00:40)

- User request: input/data.pruned.jsonl = full data.jsonl with ONLY fields
  pruned; ALL entries kept (explicit user clarification: unlike the lite
  schema / make_lite.py, NO record filtering - redirect lines and non-en
  translations stay, just field-trimmed). Keep-set read DYNAMICALLY from
  specs/dump-lite.schema.jsonc at runtime (zero hardcoded field names) so
  future sketch edits change what is kept.
- Sketch conventions relied on (make_jsonc.py output, documented in sketch
  header): string-aware // comment stripper; open maps (template args)
  detected via the "open map" line comment -> inline { "1": "", "t": "" }
  replaced by an @@open-map@@ sentinel before json.loads (value kept
  whole); recursive nodes detected structurally as [ {} ] -> items pruned
  with the enclosing object's shape; all other objects closed (only shown
  keys kept recursively, input key order preserved, values never modified).
  Loud ValueError if an "open map" comment has no inline object (conventions
  changed). Output written via temp file + os.replace (no partial files).
- Verified on a 20k-line sample with an INDEPENDENT walker against the real
  specs/dump-lite.schema.json: 0 violations (pruned keys == orig keys n
  schema props at every node; values unchanged). Exercised: 51k open maps
  with arg keys beyond "1"/"t", 549 nested-descendant lines (depth <= 6),
  9 redirect lines ({pos,redirect,title} -> {"pos": "hard-redirect"}),
  332k non-en translations kept+trimmed. Dynamic test: sketch copy with
  the etymology_number + glosses lines deleted -> output differed by
  exactly those fields (0 unexpected diffs). --limit works.
- Throughput ~6k lines/s on large early-alphabet entries; full 11.1M-line
  run est. 30-60 min (run as background process). input/* is gitignored
  except data.lite.jsonl -> data.pruned.jsonl stays local-only unless
  .gitignore changes. Committed make_pruned.py + this note; NOT pushed.

### make_pruned.py FULL RUN done (2026-12-29 ~00:43)

- Full run (user approved): 11,121,531 lines in -> 11,121,531 out in 515 s
  (~21.6k lines/s; sample-based 30-60 min estimate was pessimistic - average
  lines are smaller than early-alphabet ones). Output input/data.pruned.jsonl
  = 8,600,031,462 bytes (8.0 GiB, ~32% of the 26.6 GB input). Zero anomalies:
  no blank/invalid/non-object lines, none pruned to {}. D: free space dropped
  27 GB -> 19 GB (97% full) - watch this.
- Post-run verification: wc -l exact match both files; stride check of every
  1000th line (11,121 lines spanning the whole file) walked against the real
  dump-lite.schema.json: 0 violations (keys == orig n schema props everywhere,
  values unchanged); exercised 46 redirect lines, 73 nested-descendant lines,
  6,157 open maps with extra arg keys, 3,424 non-en translations.
- data.pruned.jsonl is gitignored (input/* except data.lite.jsonl) - local
  artifact only. Script + breadcrumbs committed as 55064a8 + this note; not pushed.

### extract_pruned_examples.py - field-coverage examples (2026-12-29 ~01:10)

- User request: examples from input/data.pruned.jsonl covering EVERY field
  of specs/dump-lite.schema.jsonc (their examples: an entry for
  senses[].alt_of, another/same for senses[].compound_of). User picked
  deliverable: committed root files extract_pruned_examples.py +
  pruned-examples.jsonl + pruned-examples.md.
- 35 canonical leaf field paths enumerated DYNAMICALLY from the JSONC
  (same parser as make_pruned.py; recursive descendants subfields count at
  any depth + one nesting marker descendants[].descendants[]). Coverage =
  field present with non-trivial value; array-item fields count when any
  item has them.
- One scan pass over all 11,121,531 lines (167 s, ~66k lines/s): per-field
  occurrence counts + first-100 candidate lines per field, then greedy set
  cover -> 7 examples cover all 35/35 paths (exit 1 if any uncovered).
- Rarest fields (whole-dump occurrence counts in the md table): root
  alt_of[].word 14 lines (matches the schema note "14 lines in the profiled
  dump"), senses[].instances[].word 30, root instances[].word 105,
  descendants[].ruby[] 4900, senses[].compound_of[].word 33417. Example 7
  sits at dump line 11,121,206 (near EOF) - the rare fields needed the
  full-file hunt.
- Verified independently: union of the 7 written jsonl lines re-covers all
  35 paths; each example byte-matches its claimed dump line number. The md
  has an examples table, a field->example coverage table with occurrence
  counts, and per-field snippets (trimmed for display; full entries in the
  .jsonl, 202 KB / 7 lines).
- Committed script + outputs + breadcrumbs; NOT pushed.

### Schema reduction 2026-12-29 (user request) + pruned dump regenerated

- User asked to additionally remove: root forms/derived/descendants/
  etymology_links/coordinate_terms/instances, senses[].compound_of,
  senses[].instances, senses[].senseid, translations[].sense - and said
  "remove them from the schema as well".
- translations[]: user first said "supposed to only have a single entry -
  the one with lang_code = en". Measured before implementing: lang_code on
  translation items is the TARGET language; only 3 lines in all 11,121,531
  have any en item (9 items total; 157,339 lines carry translations; line 1
  'dictionary' has 552 items, none en; top targets fi/ru/de/es/fr). User
  then chose: REMOVE translations[] entirely.
- make_lite_schema.py updated (ROOT_REMOVE += forms, translations,
  etymology_links, descendants, coordinate_terms, instances, derived;
  SENSE_KEEP = glosses/form_of/alt_of; form/translation/linkPair blocks
  deleted; descriptions updated) -> regenerated specs/dump-lite.schema.json:
  11 root fields (word, lang, lang_code, pos, senses, etymology_text,
  etymology_templates, etymology_number, form_of, alt_of, redirects), 4 defs
  (wordEntry, sense, template, linkage). make_jsonc.py regenerated + verified
  both sketches node-by-node (dump-lite.schema.jsonc now 60 lines, no consts,
  no recursive markers).
- validate_lite_schema.py updated to match (keep-sets, to_lite, 13 unit
  tests, en-hunt removed, json.loads moved after the stride check). RUN
  PASSED: meta-schema OK, ref integrity OK, 13/13 unit tests, simulation
  11,121,531 lines scanned / 22,135 records validated / 109 sampled redirects
  skipped / 0 failures, 2 real alt_of records OK.
- make_pruned.py UNCHANGED (fields dynamic from the jsonc). Full re-run:
  11,121,531 -> 11,121,531 lines in 311 s (~35.8k lines/s); new
  input/data.pruned.jsonl = 4,453,032,022 bytes (4.15 GiB, was 8.6 GiB).
  Verified: whole-file grep for removed keys -> 0 REAL keys (274 regex hits
  are template ARG names like args.senseid inside open maps = false
  positives); stride walk every 1000th line raw-vs-pruned against the new
  schema: 0 violations, values unchanged, only the 11 allowed root keys.
- extract_pruned_examples.py re-run on the new file (89 s): 15 canonical
  field paths (was 35), 3 examples cover 15/15 - 月 (zh, dump line 17705),
  kuuma (sw, 186146), bó (bbj, 570372 = rare root alt_of, 14 lines in dump).
  Verified: union re-covers all 15 paths, examples byte-match dump lines.
- Notes: ~0.4% of dump lines are redirect records (title/redirect/pos); in
  the pruned file they keep only pos (user's earlier keep-all-entries rule).
  data.lite.jsonl untouched (KEEP_FIELDS-based, independent of the schema).
  D: free space recovered to 23 GB after the smaller pruned file replaced
  the old one.
- Committed; NOT pushed.

## SESSION CONCLUDED (2026-12-29 ~01:50)

- Squash review per AGENTS.md: 4 session commits (55064a8 make_pruned.py;
  ee59c2b breadcrumbs full-run; 4718e1e extract_pruned_examples.py +
  examples; 2b014a1 schema reduction + pruned dump regen). NO squash: no
  add-then-revert pattern - make_pruned.py and extract_pruned_examples.py
  were never modified after their commits; pruned-examples.* were
  REGENERATED in 2b014a1 because of a new user request (schema reduction),
  not a revert; three distinct user requests kept separate per past
  practice; breadcrumbs commits kept standalone per past pattern.
- Conclude step: committed this note, pushed main -> origin/main
  (fast-forward), archiving session per conclude rule.

## Pruned-JSON ancestry page + build-from-pruned (2026-12-29, this session)

- User request: original JSON visible on the ancestry page. After one
  question round the decisions were: show the PRUNED json (from
  input/data.pruned.jsonl), NOT the full raw line (26.6 GB would not fit
  on disk anyway: 23 GB free); pipeline flow full -> pruned (remove
  fields) -> trimmed (keep few entries); build defaults to the pruned
  dump; examples/*.md show the pruned JSON; the old KEEP_FIELDS-trimmed
  JSON store is dropped (derivable on demand via etylearn.trim_entry).
- Implementation (commit 07071e2, code checkpoint):
  - etylearn.py: DEFAULT_DUMP = input/data.pruned.jsonl; build streams
    the dump in BINARY mode recording each line's byte offset; new
    entry_source(source_id, line_no, byte_offset) table replaces
    entry_json (no JSON text stored); meta gains dump_path (abspath) +
    dump_size (staleness guard); new fetch_dump_line(conn, source_id)
    = one seek + readline (~0.1 ms measured) returning
    {line_no, text, dump} or {error}; missing dump raises SystemExit
    BEFORE the old db is removed; should_sync_lite re-gated to
    data.pruned.jsonl (full-dump builds no longer auto-sync; lite lines
    must stay pruned-shaped); trim_entry/KEEP_FIELDS kept as the
    derived trimmed view.
  - webapp.py: /ancestry shows a collapsible <details id="entry-json">
    with the pretty-printed pruned JSON (2,000,000-char display cap;
    max pruned line measured 968,908 bytes) next to the collapsible
    Mermaid source; summary names the dump file + line number; a note
    is shown when the line is unavailable (old db / dump missing /
    size changed).
  - make_lite.py: DEFAULT_DUMP = pruned; scan_dump copies closure lines
    BYTE-IDENTICALLY (binary mode; the old text-mode write plus
    core.autocrlf=true had produced a CRLF working copy); lite dump =
    few entries kept, pruned shape (this is what makes examples
    reproducible from committed artifacts in cloud); examples embed the
    root entries' pruned JSON fetched via the stored offsets (prose
    names no file/line numbers so main-vs-lite byte-equality holds);
    sync_lite repoints the lite DB meta dump_path at the PUBLISHED lite
    dump path AFTER example generation (bug found by tests: repointing
    before generation made every lite fetch fail because out_path does
    not exist until publish); sync_lite rejects data.jsonl sources.
  - .gitattributes NEW: input/data.lite.jsonl text eol=lf - this
    machine has core.autocrlf=true which would rewrite the working copy
    to CRLF on checkout and invalidate byte offsets.
- FULL REBUILD DONE (no backup, per rule): python etylearn.py build from
  D:/etylearn, exit 0, ~4.5 min total incl. lite sync. input/etym.db
  2.5 GB -> 1.07 GB. Counts IDENTICAL to pre-rebuild snapshot
  (logs/pre_pruned_rebuild/counts.txt): 5,162 langs / 11,071,367
  entries / 4,479,678 edges / 11,071,367 entry_source rows; meta
  lines=11,121,531.
- VERIFIED: (1) ancestry+info outputs for 11 words (mother/father/
  brother/sister/free/dictionary/cat/January/window en, modren enm,
  Wasser de) BYTE-IDENTICAL old-db vs new-db (logs/post_pruned_rebuild/
  vs pre_pruned_rebuild); (2) logs/verify_fetch.py: 302 sampled
  source_ids fetched via offsets vs an independent full binary scan of
  data.pruned.jsonl - 0 mismatches over all 11,121,531 lines;
  (3) 96 unit tests pass against the REGENERATED lite dump;
  (4) check_mmd.py OK on all 35 examples; all 35 mermaid blocks
  byte-identical to the previously committed examples (only JSON
  sections changed to pruned shape); (5) webapp smoke against the real
  rebuilt DB: ancestry_data mother/en 9 ms incl. BFS, fetch 0.1 ms,
  entry has pruned shape (senses/etymology_text kept), HTTP 200 with
  both collapsibles, unknown word 400; (6) lite sync published 225
  closure nodes / 35 examples; new data.lite.jsonl 568,333 bytes /
  287 lines / LF (was 415,017 CRLF working copy).
- Caveats: cloud sessions must keep passing --dump input/data.lite.jsonl
  (bare build now defaults to data.pruned.jsonl, absent in cloud; fails
  with a clear SystemExit before touching any db). DBs built before
  entry_source existed still serve graphs but show a note instead of
  the JSON. logs/verify_fetch.py kept as a reusable offset verifier.
- Commits: 07071e2 (code + tests + pre-rebuild snapshot), then this
  note + regenerated examples/ + input/data.lite.jsonl + .gitattributes
  + logs/verify_fetch.py + logs/post_pruned_rebuild/. NOT pushed.

## Diacritic stripping expansion (2026-12-29) — FINAL STATE
- Query-time fallback chain in query_word_variants: exact word first,
  then per-lang normalized forms; first variant with rows wins, so
  later tiers never reorder or regress earlier ones.
- STRIP_DIACRITICS_LANGS (drop all Mn marks, NFC compose back):
  ang la he arc aii syc goh odt osx dum gml ofs enm ha aa cu
  (16 langs; marks are notation, not letters — near-zero conflation
  verified on full DB). Safe set alone: 5,453 refs newly resolvable.
- STRIP_MARK_CODEPOINTS: ru uk be bg drop only stress acutes
  (U+0301+U+0300), preserving ё/й/ї/ў as letters. Verified: 27,647
  refs newly resolvable, ZERO ambiguous resolutions, ~0 conflate keys.
- grc (TONOS_ONLY_LANGS): primary fallback keeps only tonos (U+0301);
  query_word_variants appends a second fallback keeping tonos +
  breathings (psili U+0313 / dasia U+0314) — fixes la:aer -> grc:ἀήρ
  (40.9% of grc entries carry breathings). grc dangling ref pairs
  resolved 2,661 -> 4,056 (+1,395, zero regressions; a plain switch
  of the primary norm would have lost 2 refs: γονόῥροια, ὖ ψῑλόν).
  aer/ro ancestry now reconstructs the full chain to PIE roots.
- Still unsafe, pinned in tests: ar sh lt ro yo sa (contrastive
  letters). Deferred ideas: both-sides norm-key matching for grc
  (would add +1,753 refs but 5.6% multi-match even with etym_id
  filters); category-B refs (entry carries the marks, ~17k).
- Scan tooling (rerun after dump updates): scan_diacritic_langs.py
  -> logs/diacritic_langs.txt (per-lang dangling classification);
  scan_diacritic_risk.py -> logs/diacritic_risk.txt (conflate /
  ambiguity safety metrics).
- Side findings (NOT diacritics): malformed parent_lang codes
  (['ar, +suf, ...) = template parsing artifacts; la-lat/la-vul/
  la-med/la-new/fa-cls/grc-koi etc. have ZERO entries -> lang-code
  mapping issue, needs its own fix.
- Session commits: a41bd75 (la), bd6a658 (scan tooling + reports),
  6aa60cd (safe set), 32540f7 (per-lang dispatch: Cyrillic + grc
  keep-tonos), 00a8926 (grc breathing fallback), + this note.
  Breadcrumbs append-only commits squashed into this note at
  conclude (user choice); no code was reverted during the session.

## Session conclusion (2026-12-29, diacritics session)
- 106 tests green at HEAD; working tree clean. input/etym.db is
  built from data.pruned.jsonl (02:08 build; meta dump_size staleness
  guard matches) — query-time changes need no DB rebuild.
- Concluded with breadcrumbs squash (above), then push origin/main
  (fast-forward; includes 07071e2 + deff661, the idle "Ancestry JSON
  viewer" session's completed pruned-dump build work) and archive.

## Session conclusion (2026-12-29, pruned-JSON ancestry session)
- Squash review: session commits 07071e2 (code + tests + pre-rebuild
  snapshot) and deff661 (regenerated lite dump/examples + .gitattributes
  + verification logs + breadcrumbs) show NO add-then-revert pattern -
  deff661 regenerated artifacts as part of the same feature, not a
  revert; kept separate per past practice. No squash.
- Push state: both commits were already on origin/main when this session
  resumed - the diacritics session's conclude push (fast-forward to
  5866413) included them (noted in their conclusion section above).
  This note is the only new commit; pushed as a fast-forward.
- Final sanity on the merged tree: 106 tests green (96 mine + 10
  diacritics), working tree clean, input/etym.db still the 02:08
  pruned-dump build with entry_source (diacritics changes are
  query-time only, no rebuild needed). logs/verify_fetch.py remains
  available for offset re-verification after any future dump update.
- Session archived per the conclude rule.

## SESSION CONCLUDED (2026-12-29 ~08:20)

- Work: (1) input/pipeline.md - clickable Mermaid diagram of the input/
  pipeline (unzip > prune > build > lite), file nodes link to GitHub URLs,
  transitions simulated as two edges + a small clickable script node.
  (2) User-directed refactor, all scripts kept in root: logsetup.py now
  holds LOG_PATH/setup_logging (etylearn.py re-exports both for backwards
  compat; make_pruned.py no longer imports etylearn at all); new
  unzip_dump.py (streaming gunzip, overwrite protection) and build_db.py
  (thin wrapper over etylearn.cmd_build; `etylearn.py build` unchanged);
  make_lite.py remains the lite entry point. pipeline.md + this file
  updated. One entry point per step: unzip_dump.py, make_pruned.py,
  build_db.py, make_lite.py.
- Squash review per past practice: 3 session commits (a0174a3 pipeline
  doc; 04c2b5a logsetup extraction; fad0cef step scripts + docs) - NO
  add-then-revert pattern, distinct requests, kept separate. No squash.
- Verification (cloud session, lite data only): 106/106 tests green;
  py_compile + import smoke on all touched modules; unzip_dump.py
  byte-identical round-trip + refusal paths; build_db.py real build from
  data.lite.jsonl (20 entries/80 edges, sentinel cleaned, no sync on
  limited run); make_pruned.py standalone run OK; etylearn.py build /
  ancestry / make_lite.py / webapp.py CLIs unchanged; pipeline.md passes
  structural check + mermaid@10 parse. NOT verified here (needs local
  session with the full dump): real unzip_dump.py run on the ~26 GiB .gz
  and a full build_db.py build + lite sync.
- Push state: fast-forward push of main (3 session commits + this
  breadcrumbs note); origin/main had not moved at fetch time.
- Session archived per the conclude rule.

## SESSION CONCLUDED (2026-12-29, edge extraction cross-check + 2 fixes)

- Work: full 287-line lite dump cross-check of template args vs DB edges.
  (1) Build fidelity: extract_entry() output matches DB exactly for all
  287 lines — pipeline is faithful. (2) Semantic completeness: found and
  fixed 2 extraction bugs.
- Fix 1 (commit 999caca): SHAPE_A_SINGLE templates (inh/der/bor/...) with
  empty arg 3 now fall back to args 4+ for the parent word. Wiktionary
  editors sometimes leave arg 3 blank (e.g. heteroclitic *sh₂wen- for
  en:sun). Recovered 12 missing edges in the lite dump. 3 new tests.
- Fix 2 (commit 3db29eb): ETY_COMPONENT_ARTIFACT_RE guard was gated behind
  bare_component, so colon-prefixed etymon templates (arg2=':inh') with
  nested <ety:...> serializations bypassed it and produced edges with
  orphaned '>' brackets (e.g. itc-pro:akʷā>>). Removed the bare_component
  condition. Zero artifact edges remain. 2 new tests.
- 111 tests pass (was 109). Both commits pushed to origin/main.
- Known remaining issues (NOT fixed, user said "rest ignore"):
  (a) 7 templates use '-' as parent word placeholder (e.g. ja:寸 -> ltc:-)
  — relation info lost, possibly intentional. (b) ANNOT_RE '<[^>]*>' is
  not recursive — nested <> leave orphaned '>' after clean_term; the
  artifact guard now catches them but a proper recursive strip would be
  cleaner. (c) Full-dump prevalence of the empty-arg3 pattern unknown —
  needs a local session scan of data.jsonl.
- Cloud session: only lite data available (287 lines). Full-dump rebuild
  and lite sync need a local session with data.pruned.jsonl.
