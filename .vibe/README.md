# etylearn — project breadcrumbs

## What this is
Derive etymological relationships + full word ancestry from the Wiktionary
dump (kaikki.org JSONL) and render ancestry as Graphviz DOT/SVG diagrams.
SQLite graph index + CLI + webapp.

## Architecture

Pipeline from the raw kaikki.org Wiktextract dump down to the committable
lite artifacts, plus the webapp that queries the index:

```mermaid
flowchart TB
    raw_gz["raw-wiktextract-data.jsonl.gz"] --> unzip_dump["unzip_dump.py"]
    unzip_dump --> data_jsonl["data.jsonl"]
    data_jsonl --> make_pruned["make_pruned.py"]
    make_pruned --> data_pruned["data.pruned.jsonl"]
    data_pruned --> build_db["build_db.py"]
    build_db --> etym_db[("etym.db")]
    data_pruned --> make_lite["make_lite.py"]
    etym_db --> make_lite
    make_lite --> data_lite["data.lite.jsonl"]
    make_lite --> examples["examples/"]
    data_lite --> build_lite["etylearn.py build"]
    build_lite --> etym_lite_db[("etym.lite.db")]
    etym_db <--> webapp["webapp.py"]
    etym_db --> build_lang_anc["build_lang_ancestors.py"]
    build_lang_anc --> lang_csv["lang_inh_edges.csv + lang_ancestors.csv"]
    build_lang_anc --> lang_tables[("lang_inh_edges + lang_ancestors tables")]
```

- **Dashed border** (in the original Graphviz) = gitignored (too big to
  commit). Only `data.lite.jsonl` and `etym.lite.db` are committed.
- **Cylinders** are SQLite databases; **`examples/`** is a folder.
- Scripts: `unzip_dump.py`, `make_pruned.py`, `build_db.py`, `make_lite.py`,
  `etylearn.py` (build_lite), `webapp.py`, `build_lang_ancestors.py`.

### Steps

1. **unzip** — `unzip_dump.py` streams `raw-wiktextract-data.jsonl.gz`
   (downloaded manually from <https://kaikki.org>) to `input/data.jsonl`
   (~26.6 GB, gitignored), refusing to overwrite an existing output unless
   `--force`.
2. **prune** — `make_pruned.py` streams `data.jsonl` and writes
   `input/data.pruned.jsonl` (~4.15 GiB, gitignored): every line is kept,
   but each object is trimmed (recursively) to the fields shown in
   `specs/dump-lite.schema.jsonc`.
3. **build** — `build_db.py` (thin wrapper over `etylearn.py build`)
   streams `data.pruned.jsonl` into `input/etym.db` (~1.07 GB, gitignored),
   the SQLite graph index (`langs`, `entries`, `edges`, `entry_source`,
   `meta`).
4. **lite** — `make_lite.py` computes the ascendant closure of triggers
   (100 word/lang pairs in `triggers.json`) from `etym.db`, scans
   `data.pruned.jsonl` once and copies the closure lines byte-identically
   into `input/data.lite.jsonl` (committed, 793 lines); it then runs
   `etylearn.py build` on the lite dump to produce `etym.lite.db`, verifies
   that main/lite ancestry graphs, Markdown examples, and their `data/` SVG
   renderings are byte-identical, and only then publishes both files plus
   `examples/*`. The same sync runs automatically after a full `build_db.py`
   / `etylearn.py build` of `data.pruned.jsonl` (unless `--no-sync-lite` is
   passed).
5. **webapp** — `webapp.py` queries `etym.db`, serves ancestry graphs +
   pruned JSON at `/ancestry`. The word page shows source_id/pos/
   etymology ID/dump line number, a Wiktionary link, the server-rendered
   inline SVG graph (nodes link to this webapp's own `/ancestry` pages
   via relative URLs), and the entry's full pruned dump JSON. Warns when
   a DB rebuild is in progress (sentinel file). PDF export available at
   `/api/ancestry/pdf` (same params; server-side `dot -Tpdf`, requires
   Graphviz on server PATH).

### Graphviz rendering

- `etylearn.py ancestry` emits Graphviz DOT. Use `dot -Tsvg graph.dot -o
  graph.svg` to render locally.
- `make_lite.py` needs the Graphviz `dot` executable, located via
  `etylearn.find_dot()` (user spec 2027-01-02): `PATH` first, then
  well-known install locations (`C:\Program Files\Graphviz\bin\dot.exe`,
  `/usr/bin/dot`, `/opt/homebrew/bin/dot`, ...), so tests and the webapp
  PDF endpoint work even when the process was started without Graphviz on
  `PATH`. It writes one `.md` file per example with an absolute
  `main`-branch image URL and fenced DOT. SVG renderings are written to
  `examples/data/`.
- The webapp renders the graph server-side to inline SVG via `dot -Tsvg`
  (no browser internet needed); when Graphviz is missing on the server it
  falls back to browser rendering with Viz.js (Graphviz compiled to
  WebAssembly) from a pinned CDN URL. Graph node URLs are relative
  `/ancestry?word=..&lang=..&source_id=..` links (via `emit_dot`'s
  `node_url_func`), so clicking a node opens that entry's own page;
  CLI/examples keep absolute Wiktionary node URLs.
- The webapp also offers PDF download at `/api/ancestry/pdf` — rendered
  server-side via `dot -Tpdf` (requires Graphviz on the server's PATH).
- `check_dot.py` compiles fenced DOT sources with Graphviz and validates
  inline SVG or the local `data/` SVG referenced by each Markdown page.

## Key technical decisions
- **Integer source_id graph.** `entries.source_id INTEGER PRIMARY KEY`;
  `edges(child_source_id, parent_source_id, rel, gloss)`. Two-pass build:
  pass 1 builds entries + in-memory lookup, pass 2 resolves parent refs to
  source_ids with build-time disambiguation. Dangling refs skipped at build
  time. Each dump line is a separate graph node. `get_parents`/`get_children`/
  `bfs_ancestry`/`bfs_descendants`/`bfs_bidirectional` all take source_id(s).
- **Edge orientation**: all BFS functions return edges as
  `(parent_source_id, child_source_id, rel)` — arrows point from ancestor to
  descendant. `emit_dot` defaults to `rankdir=TB` (ancestors on top). The DB
  `edges` table stores `(child_source_id, parent_source_id, rel)`; only
  query-time/rendering orientation changed.
- **Rendering**: Graphviz DOT/SVG (replaced Mermaid). `emit_dot()` produces
  DOT; CLI and webapp API expose `dot`; the webapp page inlines
  server-rendered SVG (Viz.js CDN fallback); `render_dot_svg()` uses the
  Graphviz `dot` executable. Examples publish one
  `.md` per trigger with absolute `raw.githubusercontent.com/.../main/examples/data/`
  image URL and a fenced DOT block. SVGs live under `examples/data/`.
  `check_dot.py` validates all examples.
- **Node labels**: language + POS are 10pt, lemmas are 16pt bold, glosses are
  8pt italic using Graphviz HTML-like labels. Nodes render as bare text
  (`shape=plaintext`: no border, no background); only the trigger word
  (`highlight_root=True`) is a yellow `#fff3cd` rounded box with a thick dark
  border. Reconstructed words (`*-pro` langs) are marked only by a `*` prefix.
- **Star-style edges + query-time recursion.** Templates repeat the entry lang
  as arg 1; direct edges stored, true chain reconstructed at query time via
  BFS + transitive reduction.
- **One main etymology ID per dump line.** First ety/etymon template with
  non-empty `id` wins; all of a line's edges get that child_id.
- **Bare arg-2 ety/etymon** (no `:rel` marker) → parsed as first component
  with default relation `derived`. Bracket-artifact serializations skipped.
- **Inline `<ety:...>` etymologies (Module:etymon tree notation, user spec
  2027-01-02 hendō → ine-pro:gʰed-).** ety/etymon term args may carry nested
  `<...>` mods — `<alt:>`/`<id:>`/`<t:>` and inline etymologies
  `<ety:kw<term>...>` (a term whose page has no etymon of its own gets its
  etymology inlined on the linking page, written in the wikitext).
  `split_term_mods` parses term args nested-aware (flat ANNOT_RE left orphan
  brackets and broke the whole component loop). When the direct term does
  NOT resolve to an entry, `_inline_fallback_edges` walks the inline tree
  (stop-at-resolvable per branch, depth-capped at 12) emitting edges with
  the INLINE keyword's rel via ETY_REL_MAP + component_relations (affix/base
  roles across sibling cells); resolvable direct terms keep star-style (no
  flattening — chains continue via the parent's own templates). Build pass 2
  passes a resolver into `extract_entry_tagged(obj, resolve)` bound to
  `_resolve_parent_at_build`; `resolve=None` is pure direct-only extraction.
  Fallback edges are tagged `(tidx, False)` (the etymon template is not
  affix-family, so secondary-affix suppression neither skips nor triggers).
  Known limits: first keyword group only (bare `:kw` runs stop the walk);
  `<<...>>` unknown-term cells skipped; unmapped inline keywords yield no
  edges; non-ety templates (inh/af/com…) with `<` in word args still use
  flat clean_term; `<id:...>` on a cell strictly filters etym_id (no match →
  dead end).
- **Affix/base roles.** `af`/`suffix`/`prefix`/`confix` etc. distinguish
  `affix` from `affix-base` via inline/`typeN` overrides and hyphenation.
- **Secondary-affix suppression (unconditional).** Every build skips an
  entry's later affix-family templates (af/suffix/prefix/confix incl. ety
  `:af`) once its first affix-family template stored an edge. Same-template
  multi-edges all kept, dangling first template does not trigger, non-affix
  templates untouched.
- **Diacritic-insensitive lookup.** Fallback chain: exact → per-lang
  normalized → per-lang letter substitutions (query-time only; exact always
  wins first). STRIP_DIACRITICS_LANGS (16 langs), STRIP_MARK_CODEPOINTS
  (ru/uk/be/bg: stress acutes only), KEEP_MARK_CODEPOINTS (gmh: drop all
  marks EXCEPT umlaut U+0308), LETTER_SUBSTITUTIONS (gmh/goh: ȥ→z, Ȥ→Z —
  extendable per-lang dict). grc keeps tonos+breathings. Unsafe langs pinned
  in tests: ar sh lt ro yo sa.
- **Paren-strip lookup fallback (user spec 2027-01-02).** Last tiers of
  `query_word_variants`, composed on every earlier tier: unwrap parens
  (`(s)ten-` → `sten-`) then drop parenthesized groups (`(s)ten-` →
  `ten-`). Exact/normalized/substitution matches always win first, so only
  previously-dangling refs and queries change. Case: gem-pro:stunōną
  (source_id 4541549) whose der template refs ine-pro:*(s)ten- — no exact
  entry, so no parent edge; now resolves to ine-pro:sten- 'to groan' (the
  ideal ine-pro:(s)tenh₂- 'to thunder' is unreachable — the ref itself
  lacks the h₂). Measured on the full dump (scratchpad/scan_paren_refs.py):
  8,952 distinct paren refs / 22,514 edge occurrences, 547 distinct already
  resolve exactly; of the dangling occurrences drop-group fixes 6,359,
  unwrap 337, both forms exist for 282 (152 distinct refs — unwrap tried
  first, see the etylearn.py comment), 8,447 still dangle. Reverse
  direction (entry carries the parens, ref does not — e.g. poz-pro ref
  `aku` vs entry `(i-)aku`): 519 occurrences query-side stripping cannot
  fix; would need entry-side aliasing at build time. Build-verified vs
  base 046977d (full rebuild, scratchpad/diff_base_new.py): +7,151 edges
  added, -1 removed — the removal is secondary-affix suppression on
  es:estoconazo, which trades its secondary `-azo` edge for the correct
  affix-base es:estocada now that `estoc(ada)` resolves.
- **Language code aliases.** `LANG_ALIASES` dict + `lang_fallback_chain()`
  handle Wiktionary special codes (la-lat, en-US, de-AT, etc.). Fallback is
  transitive (la-eme → la-med → la) and cycle-safe. Original lang always
  tried first; fallbacks only kick in on zero results. Integrated into
  `_resolve_parent_at_build` (build time) and `resolve_entry_word`,
  `find_entry_source_ids`, `find_first_entry_source_id` (query time). Source:
  `input/lang_code_aliases.csv` (411 aliases from 742 special codes).
- **Build performance.** BATCH=500000, PRAGMA journal_mode=MEMORY,
  synchronous=OFF, cache_size=-200000 (build-time only).
- **entry_source table** stores (source_id, line_no, byte_offset) into the
  pruned dump; webapp fetches original JSON via seek+readline.
- **Cognate templates excluded** (cog/ncog/doublet/dbt) — not ancestry.
- **form_of linkage captured as rel `form_of`.** Sense-level
  (`senses[].form_of`) and word-level `form_of` both yield edges; parent
  lang = entry lang, sense gloss as edge gloss, dedup by normalized parent
  word, self-refs skipped. Exclusion: CLI `--exclude-rels form_of`; webapp
  `?exclude=form_of` on /ancestry + /api/ancestry.
- **form_of lemma disambiguation.** For rel == form_of, build-time
  disambiguation prefers candidates that are not themselves form_of entries
  (between etym_id match and gloss similarity tiers).
- **Downward rel allowlist.** `bfs_descendants` follows ONLY
  DOWNWARD_ALLOWED_RELS = {inherited, derived, borrowed, learned borrowing,
  semi-learned borrowing, root, back-formation, calque, partial calque}.
  Upward (bfs_ancestry) keeps ALL rels; exclude_rels applies on top;
  get_children/get_parents/cmd_info stay raw. Query-time only.
- **Lite sync skips triggers with unknown langs.** make_lite
  ._resolve_trigger_lang warns + returns None; compute_closure +
  write_examples skip such triggers. LiteSyncTests iterate only resolvable
  triggers.
- **Triggers in `triggers.json`.** List of `{"word", "lang", "render",
  "reason"}` objects. `render=false` skips example .md/SVG generation only —
  the trigger still contributes its full ascendant closure to the lite dump.
  (The webapp no longer auto-appends queried words — removed 2027-01-02
  because it mutated the committed triggers.json on every query.)

## Current state
- **Tests**: 272 pass, 0 failures (verified 2027-01-02 post-merge, incl. the
  paren-strip and inline-`<ety:...>` suites).
- **Full DB** (`input/etym.db`): 5,162 langs, 11,071,367 entries,
  9,093,444 edges (5,666,588 form_of). Pass 2: 9,409,783 resolved,
  1,112,918 dangling skipped, 1,636,260 disambiguated, 1,120,576
  secondary-affix suppressed.
- **Lite** (`input/data.lite.jsonl`): 821 lines / 821 entries, 1,269 edges
  in `etym.lite.db`. 101 triggers (75 render=true, 26 render=false).
  75 Markdown + 75 SVG examples.
- **Verification**: `logs/verify_lite.py` 100/100 PASS; `check_dot.py`
  75/75 OK (75 examples, verified 2027-01-02 post-merge).
- **Graphviz**: 16.1.3 at `C:\Program Files\Graphviz\bin` (local). Cloud
  sessions need user-local install (see below).

## File organization
- Root: pipeline scripts + `etylearn.py` (core engine) + `webapp.py` +
  `logsetup.py` (shared logging) + `test_etylearn.py` + `check_dot.py`
  + `triggers.json`
- `scratchpad/`: one-off analysis/scan/bench scripts (not part of the flow)
- `logs/`: log output + `verify_lite.py` / `verify_fetch.py` (reusable verifiers)
- `specs/`: JSONC sketches (dump.schema.jsonc, dump-lite.schema.jsonc)
- `examples/`: Markdown with absolute SVG URLs, fenced DOT, pruned JSON, and `data/*.svg`
- `input/`: gitignored except `data.lite.jsonl`, `lang_code_aliases.csv`,
  `wiktionary_special_languages.csv`, and `.gitkeep`

## Local session tasks

### Open (local session, needs full input/etym.db): purge webapp-queried triggers
The webapp auto-append feature (removed 2027-01-02) left two triggers.json
entries with reason="webapp-queried": seară/ro and ploaie/ro (both
render=true). User decision 2027-01-02: keep them for now. Optional
follow-up in a local session with the full input/etym.db: delete both
entries, re-run make_lite.py (regenerates data.lite.jsonl, etym.lite.db,
examples/ — drops seară_ro.md, ploaie_ro.md and their data/*.svg), then
re-run the test suite and check_dot.py.

### Parked: inh+ primary / subsequent inh secondary suppression
User asked what would be lost if subsequent `inh` edges are made secondary
after a successful `inh+` edge. Analysis only, NO code changes.

Key findings (full DB: 11.07M entries / 9.09M edges / 357,563 inherited):
- Current code treats `inh` and `inh+` identically (both → `inherited` edges).
- 27,727 entries have a plain `inh` after an `inh+` template.
- With "successful inh+" constraint: 11,877 entries trigger suppression;
  17,561 suppressed inh edges; 9,539 (87%) redundant, 1,374 (13%) LOST.
- Without constraint: 9,407 lost, incl. 8,034 entries that would lose ALL
  inheritance connections.
- Direct inh edges often carry MORE accurate etymological info than BFS
  chain reconstruction.

Artifacts in `scratchpad/`: `analyze_inh_plus_suppression.py`,
`analyze_inh_plus_v2.py`, `investigate_lost_connections.py`,
`investigate_lost_v2.py`, `inh_plus_suppression_report.txt`,
`inh_plus_suppression_report_v2.txt`.

### On hold: etymology_links / m-mention fallback
Not implemented. If revived, verified findings:
- la:scamnum (source_id 2608585) has 0 edges — its inh parents are not in
  the dump. PIE skabʰ- IS in the dump (source_id 8374034). The link exists
  only as etymology_links.
- etymology_links: 2,871,251 lines of data.jsonl carry the field; 0 in
  data.pruned.jsonl (dropped by specs/dump-lite.schema.jsonc). A fallback
  needs: schema change + prune regen + full DB rebuild + relaxing the
  pass-2 guard.
- la:ossum (source_id 4687781): no templates, etymology_links
  [["os","os#Latin"]] → 2 candidates (bone 6116 / mouth 6115); build-time
  disambiguation case.
- Cognate risk: etymology_links mixes m-mentions, template renderings and
  cog links; a naive all-links fallback would add wrong cognate edges.
- Survey script: `scratchpad/survey_etym_links.py`.

### Open: variety-code parent refs dangle
149 `la-cla:` refs in the pruned dump, 0 `la-cla` entries (e.g. la:retundus
→ `la-cla:rotundus`). Candidate fix: map variety codes (la-cla) to base
lang (la) at extraction or resolution. Unassigned.

### Open: parser fixes for audited BAD example graphs
Example audit (26 OK / 73 BAD) documented in `scratchpad/example_audit.md`.
Regeneration: `scratchpad/audit_examples.py`; validation/application:
`scratchpad/review_examples.py`. Parser/graph fixes for the documented BAD
classes remain open, including de:groß's wrong MHG verb parent.

### Known issue (user decision: leave as is): ro:seară → la:sera
disambiguation picks the wrong la:sera candidate (noun "bar/bolt" instead
of the intended Late Latin sēra). The correct entry doesn't exist in the
dump. Fixing would need etymology_text mining for disambiguation hints.

## Active concerns / open items
- **Dangling parent refs**: ~1.1M refs (~12% of all parent refs) skipped at
  build time.
- **bfs_ancestry/bfs_descendants don't validate edge endpoints**: a
  hand-built DB with dangling edges yields nonexistent source_ids in results.
  Unreachable via the two-pass build; only affects synthetic DBs.
- **Trimmed-dump variant undecided**: options A (~3 GB) / B (~1.3 GB) /
  A+glosses / B+glosses. Content examples in `logs/field_examples.md`.
- **Known extraction gaps**: (a) 7 templates use `-` as parent word
  placeholder; (b) ANNOT_RE `<[^>]*>` not recursive — nested <> leave
  orphaned `>`; (c) full-dump prevalence of empty-arg3 pattern unknown.
- **Malformed parent_lang codes** from template parsing artifacts
  (e.g. `ar, +suf`); some lang codes (la-lat, grc-koi...) have zero entries
  (now handled by LANG_ALIASES fallback).

## Conventions & rules
- **Never back up** `input/etym.db` or `input/data.jsonl` — regenerate instead.
- **Cloud sessions**: no `input/data.jsonl`; use `data.lite.jsonl` (793 lines).
  Full-dump work needs a local session.
- **All scripts log** to `logs/etylearn.log` via `logsetup.py`.
- **Commit but don't push** mid-session; push on conclude.
- **Encoding**: local sessions run Windows with rich characters — be mindful.
  Windows console is cp1252; run with PYTHONIOENCODING=utf-8 or reconfigure
  streams (build_db.py/make_lite.py already do).
- **Large data**: never load full dump into context; write extraction scripts.
- **Coordinate** with other sessions via `.vibe/README.md` before heavy
  dump scans or DB rebuilds.
- **Verify bug reports against the DB first** (one SQL query) before any
  code change.
- **Diacritic fixes are query-time only** — never rebuild the full DB for
  them; re-run `python make_lite.py` + the test suite.
- **Measure conflation before widening any strip/keep list** (scripts in
  `scratchpad/`). Prefer the narrowest mechanism that fixes the case.
- **Umlaut (U+0308) is contrastive in gmh/de** — never strip it there.
- **Check list_sessions before committing in a shared checkout**; commit
  explicit paths only, never `git add -A`.
- **Preflight trigger lists** with `scratchpad/preflight_triggers.py`
  before any full rebuild.

## Cloud session: Graphviz setup without root
Cloud sandboxes lack Graphviz. Install user-locally via `apt download` +
`dpkg -x`:

```bash
mkdir -p /tmp/apt/lists/partial /tmp/apt/cache/archives/partial
APT_OPTS="-o Dir::State::Lists=/tmp/apt/lists -o Dir::Cache=/tmp/apt/cache"
apt $APT_OPTS update
cd /tmp && apt $APT_OPTS download $(apt $APT_OPTS depends graphviz \
  --recurse --no-recommends --no-suggests --no-conflicts --no-breaks \
  --no-replaces --no-enhances 2>/dev/null | grep '^\w' | sort -u)
mkdir -p /tmp/graphviz-local
for f in /tmp/*.deb; do dpkg -x "$f" /tmp/graphviz-local/; done
export LD_LIBRARY_PATH=/tmp/graphviz-local/usr/lib/x86_64-linux-gnu:/tmp/graphviz-local/lib/x86_64-linux-gnu:$LD_LIBRARY_PATH
cd /tmp/graphviz-local/usr/lib/x86_64-linux-gnu/graphviz && /tmp/graphviz-local/usr/bin/dot -c
cp config6a config6
export PATH=/tmp/graphviz-local/usr/bin:$PATH
dot -V
```

Known limitation: SVGs render ~39% wider than committed artifacts (sandbox
lacks proper fonts). Byte-identity tests still pass (main and lite DBs
render consistently with the same font metrics).

## Language-family graph + ancestor mapping (build_lang_ancestors.py)

`build_lang_ancestors.py` aggregates the inh-family edges (rel `inherited`,
from the inh/inh+ templates) of `etym.db` to the language level. User spec
2027-01-02 (v2): entry-based counting, ALL parents counted (an entry counts
toward every parent lang it has an inh edge to; ~20% of entries carry
chained inh templates storing the whole chain as direct edges, e.g. en
'cat' -> enm + ang + gem-pro + gmw-pro). A fixed 75% share cutoff was
rejected ("75% is not a good metric"). Instead:

1. CERTAIN DIRECT PARENTS: parent P is a certain direct parent of lang L
   iff P is L's raw top parent by distinct-entry count and its lead over
   the runner-up (raw margin = top share - runner-up share) is >=
   `--margin` (default 0.25).
2. ONE-PASS EXCLUSION: for each lang L, parent P is removed from L's
   candidate list iff a certain child C of P (cert[C] == P) is also in L's
   raw list (optionally only when C's share in L's list is >=
   `--min-child-share`, default 0). Example (user spec): es has la 0.87 /
   osp 0.23; osp has la 0.99 (margin 0.95), so la is a certain parent of
   osp; la is therefore excluded from es's list and osp wins for es.
3. ANCESTOR = top of the filtered list (no margin re-applied at the end;
   every lang with inh edges gets one). All support columns are stored
   (raw stats, certain_parent, excluded_parents, filtered runner-up and
   margin), so stricter rules can be re-applied later with pure SQL.

Outputs (re-run after every `build_db.py` — the tables are dropped and
rebuilt each run, and a full DB rebuild wipes them):
- `input/lang_inh_edges.csv` — the family graph: one row per
  (child lang, parent lang) pair (n_edges, n_entries, entry_share,
  excluded flag).
- `input/lang_ancestors.csv` — the ancestor mapping + support columns.
- DB tables `lang_inh_edges` + `lang_ancestors` in `input/etym.db`, plus
  `meta` keys `lang_ancestors_built_at` / `lang_ancestors_margin` /
  `lang_ancestors_min_child_share` / `lang_ancestors_rule`.

Full-DB state 2027-01-02 (margin 0.25, min-child-share 0): 2,058 langs
with inh edges, 4,412 lang pairs, 1,735 pairs excluded by the rule;
ancestor differs from the raw top parent for 521 langs. Notable results:
es->osp, fr->frm, en->enm, pt->roa-opt, ru/uk/be->orv, hi->pra,
sa->iir-pro, nl->dum, it/fro/osp->la, la->itc-pro, ang->gmw-pro,
enm->ang, pl->zlw-opl, tr->ota, el->grc. Known weakness: when the certain
child is only a tiny minority path, the raw top still gets excluded — 72
picks have raw share < 10% (e.g. kk->qwm 1%, ca->roa-oca 2%, uk->orv 7%);
re-run with `--min-child-share 0.10` to suppress those (0 low-share picks,
es->osp and ru->orv preserved, 446 langs still re-parented). de stays at
gmw-pro because neither goh nor gmh is itself a certain child. A fixpoint
variant (recomputing certain parents on filtered lists) was prototyped in
`scratchpad/proto_exclusion.py` and rejected: it cascades and collapses
candidate lists (cim->bar at 0.1% raw share, 552 picks backed by one
entry). Tiny langs (n_inh_entries=1) can still get spurious ancestors
(e.g. ine-pro->sit-pro); filter via `n_inh_entries` /
`ancestor_n_entries`. Self-loops (1 edge) excluded. Point
`--db input/etym.lite.db` at the lite DB to capture the mapping there too
(computed from lite edges only). Exploration scripts in `scratchpad/`
(explore_inh_*.py, margin_sweep.py, proto_exclusion.py, scan_exclusion.py,
scan_onepass.py).

## Pending (noted 2027-01-02; stuno-na-proto-germanic-source-id +
ancestry-word-hendo-lang-itc-pro sessions)

- **Rebuild main's `input/etym.db`.** The D:/etylearn DB is a 2027-01-01
  19:48 build: it predates the lang-code aliases (e0f052b), the
  paren-strip tiers (eff759a) and the inline-`<ety:...>` parsing (see
  Key technical decisions). After merging, run `python build_db.py`
  (auto-syncs lite) and re-run `python build_lang_ancestors.py` per the
  section above. Build-verified effect of the paren tiers alone vs base
  046977d: +7,151 edges, -1 (es:estoconazo secondary-affix suppression).
- **Inline-`<ety:...>` edges ride on the same rebuild** (merged from
  vibe/ancestry-word-hendo-lang-itc-pro): they are extracted at build
  time, so the `build_db.py` rebuild above also produces them — expected
  ~16k recovered direct edges + ~47k fallback edges, ~8k currently-isolated
  entries gaining their first connection (full-dump scan,
  scratchpad/scan_inline_ety*.py; lite-closure rebuild diff measured
  +16 edges, 0 removed). Verification after rebuild:
  `/ancestry?word=hendō&lang=itc-pro` must show parents ine-pro:gʰed-
  (etym_id find), ine-pro:-né- (nasal infix) and ine-pro:-ti (etym_id
  verb, picked by `<id:verb>`); source_ids renumber on rebuild. Caution:
  the pre-merge committed `etym.lite.db` had already drifted 8 edges from
  a HEAD-code rebuild (incl. 3 self-loops via the itc-ola→la lang
  fallback; the full DB has 88 self-loops — separate pre-existing issue,
  not fixed here).
- **Webapp servers need a restart** to pick up the persistent user PATH
  that now includes `C:\Program Files\Graphviz\bin` (added 2027-01-02) so
  `/api/ancestry/pdf` stops 500ing; `etylearn.find_dot()` also covers
  processes started without it on PATH once this branch is merged. The
  restart also picks up the removal of the triggers.json auto-append
  (reason="webapp-queried") — until then, a running old server keeps
  appending queried words to the main checkout's triggers.json.
- **Optional follow-up:** reverse-direction paren refs (entry carries the
  parens, ref does not — e.g. poz-pro ref `aku` vs entry `(i-)aku`, 519
  edge occurrences) are not fixable query-side; they would need entry-side
  aliasing at build time. Measured in `scratchpad/scan_paren_refs.py`.
