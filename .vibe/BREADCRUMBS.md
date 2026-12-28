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
- 7 sample outputs in `output_*.mmd`, all pass `check_mmd.py` structural
  validation (header, node/edge syntax, no orphan nodes, no unknown refs).
- No node/npm on this machine → Mermaid validated structurally, not rendered.
- Probe scripts (logs/probe*.py) were one-off scratch; deleted after use.

## Usage examples
```
python etylearn.py ancestry mother --lang en --out mother.mmd
python etylearn.py ancestry window --lang en --exclude-rels "affix,surface analysis,compound,blend,clipping"
python etylearn.py ancestry Wasser --lang de        # lang name or code
python etylearn.py info cat --lang en
python check_mmd.py output_*.mmd                    # structural validation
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
  subset of the dump. TRIGGERS list at top of file = (word, lang) pairs,
  currently `[('mother', 'en')]`; add pairs there to widen coverage.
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
  accounting was removed. The committed `output_mother.mmd` is historical and
  must be regenerated from the full local DB before being updated.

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
- Local follow-up: regenerate the lite dump with `python make_lite.py`, rebuild
  `input/etym.lite.db`, then compare full-vs-lite mother ancestry using
  `--exclude-rels "affix,surface analysis,compound,blend,clipping"`. Update
  `output_mother.mmd` only from the verified full-db result; do not hand-edit
  the generated lite dump.
