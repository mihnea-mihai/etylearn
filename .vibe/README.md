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
- **lite**: computes ascendant closure of TRIGGERS (95 word/lang pairs),
  copies matching lines byte-identically → `input/data.lite.jsonl` (committed,
  758 lines). Builds `etym.lite.db` + `examples/*.md`. Auto-syncs after full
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
- `examples/`: generated Mermaid + pruned JSON examples for 95 trigger words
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
- **Cloud sessions**: no `input/data.jsonl`; use `data.lite.jsonl` (758 lines).
  Full-dump work needs a local session. Test blindly if needed; evening local
  session verifies.
- **All scripts log** to `logs/etylearn.log` via `logsetup.py`.
- **Commit but don't push** mid-session; push on conclude.
- **Encoding**: local sessions run Windows with rich characters — be mindful.
- **Large data**: never load full dump into context; write extraction scripts.
- **Coordinate** with other sessions via `.vibe/README.md` before heavy
  dump scans or DB rebuilds (check for running builds first).

## Current state (2026-12-29 evening, post 95-trigger regeneration)
- 143 tests passing (incl. LiteSyncTests end-to-end over all 95 triggers:
  main/lite graphs + examples byte-identical).
- Full DB rebuilt 21:46 local from `data.pruned.jsonl` with current code:
  5,162 langs / 11,071,367 entries / 4,445,616 edges; `entries.gloss` now
  populated (10,561,260 entries with gloss). Edge count is -34,062 vs the
  old 02:08 build (4,479,678) because extraction fixes 999caca (empty-arg3
  fallback) + 3db29eb (artifact guard) landed after that build; entries
  identical. Old README numbers were stale, not a regression.
- Triggers: 95 = original 35 (EN/DE/RO family/elements/sky) + 60 most-used
  content words (nouns/verbs/adjectives, no function words; user-confirmed
  list) added 2026-12-29: EN time/people/year/way/day/work/make/go/good/new,
  DE Zeit/Jahr/Mensch/Tag/Land/machen/gehen/sehen/gut/groß, RO
  timp/an/om/zi/viață/face/merge/vedea/bun/mare, IS
  ár/tími/maður/dagur/land/gera/fara/sjá/góður/stór, FR
  temps/an/jour/homme/vie/faire/aller/voir/bon/grand, ES
  tiempo/año/día/hombre/vida/hacer/ir/ver/bueno/grande.
- Lite: 758 lines, 561 closure nodes, 25 langs; lite DB 758 entries /
  1,524 edges (757 with gloss). Examples: 95 files; only Zeit_de and
  groß_de have 0 edges (no extractable etymology templates on those entries).
- `scratchpad/preflight_triggers.py`: checks every TRIGGERS pair resolves
  (lang code + entries row) against a DB; gloss-free queries so it works on
  pre-gloss DBs too. All 95 resolved clean before the rebuild.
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

## History
See git log for details. This file is periodically compressed to current
status only — old session notes are deleted, not archived.
