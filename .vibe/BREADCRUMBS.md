# etylearn — project breadcrumbs (agent-only notes)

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

## Final independent review + reconstruction tail fix (2026-12-28)

- Explore subagent reviewed all nine session commits and recommended KEEP for
  every one / SQUASH none: distinct investigation, parser, verification, sync,
  artifact, and origin-integration changes; no implementation was reverted.
- It found one concrete edge case in list_reconstruction_entries.py: the final
  unterminated-line path checked lang_code but not word, so a nested word
  prefilter hit could become a false entry. Fixed with shared entry_matches()
  for normal + tail paths. Two actual-CLI subprocess tests cover a no-newline
  nested-word false positive and a genuine exact match. Final suite: 77/77.
