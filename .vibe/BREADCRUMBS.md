# etylearn — project breadcrumbs

## What this is
Derive etymological relationships + full word ancestry from the Wiktionary
dump (kaikki.org JSONL) and render ancestry as Mermaid diagrams. SQLite
graph index + CLI + webapp.

## Pipeline (see architecture.md for diagram)
`unzip_dump.py` → `make_pruned.py` → `build_db.py` → `make_lite.py`
- **unzip**: raw .gz → `input/data.jsonl` (~26.6 GB, gitignored)
- **prune**: `data.jsonl` → `input/data.pruned.jsonl` (~4.15 GiB, gitignored).
  Fields kept are driven dynamically by `specs/dump-lite.schema.jsonc`.
- **build**: `data.pruned.jsonl` → `input/etym.db` (~1.07 GB, gitignored).
  `build_db.py` is a thin wrapper over `etylearn.py build`.
- **lite**: computes ascendant closure of TRIGGERS (35 word/lang pairs),
  copies matching lines byte-identically → `input/data.lite.jsonl` (committed,
  287 lines). Builds `etym.lite.db` + `examples/*.md`. Auto-syncs after full
  builds unless `--no-sync-lite`.
- **webapp**: `webapp.py` queries `etym.db`, serves ancestry graphs + pruned
  JSON at `/ancestry`. Warns when a DB rebuild is in progress (sentinel file).

## Key technical decisions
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
  normalized. STRIP_DIACRITICS_LANGS (16 langs, Mn marks are notation),
  STRIP_MARK_CODEPOINTS (ru/uk/be/bg: stress acutes only), grc keeps
  tonos+breathings. Unsafe langs pinned in tests: ar sh lt ro yo sa.
- **Build performance.** BATCH=500000, PRAGMA journal_mode=MEMORY,
  synchronous=OFF, cache_size=-200000 (build-time only). ~15 min → ~5 min.
- **entry_source table** stores (source_id, line_no, byte_offset) into the
  pruned dump; webapp fetches original JSON via seek+readline (~0.1 ms).
  Replaces the old entry_json text store.
- **Cognate templates excluded** (cog/ncog/doublet/dbt) — not ancestry.

## File organization
- Root: pipeline scripts + `etylearn.py` (core engine) + `webapp.py` +
  `logsetup.py` (shared logging) + `test_etylearn.py` + `check_mmd.py`
  + schema tools (`make_lite_schema.py`, `validate_lite_schema.py`, `make_jsonc.py`)
- `scratchpad/`: one-off analysis/scan/bench scripts (not part of the flow)
- `logs/`: log output + `verify_lite.py` / `verify_fetch.py` (reusable verifiers)
- `specs/`: JSON schemas + JSONC sketches (dump.schema, dump-lite.schema)
- `examples/`: generated Mermaid + pruned JSON examples for 35 trigger words
- `input/`: gitignored except `data.lite.jsonl` and `.gitkeep`

## Active concerns / open items
- **~26.5% dangling parent refs** (TODO #2, parked): edges point to parents
  with no entries row; silently dropped at query time.
- **Trimmed-dump variant undecided**: options A (~3 GB) / B (~1.3 GB) /
  A+glosses / B+glosses. Content examples in `logs/field_examples.md`.
- **check_mmd.py orphan check can never fire** (root exemption makes it
  vacuous) — candidate for removal.
- **Known extraction gaps** (user said "rest ignore"):
  (a) 7 templates use `-` as parent word placeholder;
  (b) ANNOT_RE `<[^>]*>` not recursive — nested <> leave orphaned `>`;
  (c) full-dump prevalence of empty-arg3 pattern unknown.
- **Malformed parent_lang codes** from template parsing artifacts
  (e.g. `ar, +suf`); some lang codes (la-lat, grc-koi...) have zero entries.

## Conventions & rules (from AGENTS.md)
- **Never back up** `input/etym.db` or `input/data.jsonl` — regenerate instead.
- **Cloud sessions**: no `input/data.jsonl`; use `data.lite.jsonl` (287 lines).
  Full-dump work needs a local session. Test blindly if needed; evening local
  session verifies.
- **All scripts log** to `logs/etylearn.log` via `logsetup.py`.
- **Commit but don't push** mid-session; push on conclude.
- **Encoding**: local sessions run Windows with rich characters — be mindful.
- **Large data**: never load full dump into context; write extraction scripts.
- **Coordinate** with other sessions via `.vibe/BREADCRUMBS.md` before heavy
  dump scans or DB rebuilds (check for running builds first).

## Current state (2026-12-29)
- 111 tests passing.
- Full DB: 5,162 langs / 11,071,367 entries / 4,479,678 edges.
- Lite: 35 triggers, 287 lines, 225 closure nodes, 17 langs.
- 144 tests passing (was 111; +8 FullGlossTests, +11 MermaidGlossTests,
  +14 DisambiguationTests).
- **Query-time disambiguation** (same branch): when a parent reference matches
  multiple entries (empty parent_id), disambiguate_parent() picks one candidate.
  Strategy: etym_id match → gloss similarity (Jaccard + stemming + stopwords,
  child+edge gloss vs candidate) → POS match → prefer noun → first by etym_id.
  get_parents() returns 5-tuple (now includes edge gloss). On lite data: 13
  ambiguous cases, 8 resolved by similarity, 5 by fallback. Brother: 3→1 edges.
- **entries.gloss column added** (this session, branch vibe/add-entry-gloss-8600bf,
  committed not pushed): extract_full_gloss() concatenates senses[].glosses[] —
  single gloss as-is, multiple numbered "1. ...; 2. ...". Lite DB rebuilt:
  286/287 entries have glosses, 115 numbered. Full etym.db needs a local
  session rebuild to pick up the column.
- **Gloss in Mermaid node labels** (same branch): format_gloss_for_label()
  truncates to 50 chars at word boundary + ellipsis, word-wraps at 25 chars/line
  with <br/>. emit_mermaid() takes optional conn param; fetch_glosses() handles
  old DBs without gloss column gracefully. All call sites pass conn.
- Last session: moved one-off scripts to `scratchpad/`; compressed this
  file from 1326 → 88 lines (current status only, no history archive).

## History
See git log for details. This file is periodically compressed to current
status only — old session notes are deleted, not archived.
