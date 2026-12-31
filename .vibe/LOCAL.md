# Local session tasks

## OPTIONAL local verification/sync (cloud session 2026-12-31: triggers.json refactor + example audit)

The trigger list moved from make_lite.py to `triggers.json` (objects with
word/lang/render/reason). The initial refactor preserved all 99 pairs with
render=true/reason=""; the follow-up audit now marks **26 OK** entries
render=false/reason="all good" and keeps **73 BAD** entries render=true with
specific reasons. Full evidence and judgment calls: `scratchpad/example_audit.md`;
raw evidence generator: `scratchpad/audit_examples.py`; repeatable classifier:
`scratchpad/review_examples.py`.

Cloud verified after the audit: 239 tests OK, raw audit regeneration covered
99 triggers with 0 errors, check_dot.py passed all existing examples, and JSON
validation confirmed unchanged pair order plus the exact 26/73 split. Existing
`examples/*.md` were intentionally NOT regenerated in the cloud session.

When the full DB is available, run `python logs/verify_lite.py` and optionally
`python make_lite.py` against the existing `input/etym.db` (or plain
`python build_db.py`). The next sync will **intentionally remove the 26 OK
example .md/SVG files and retain the 73 BAD examples**; all 99 triggers still
contribute their ascendant closure to the lite dump. Review those expected
deletions rather than expecting byte-identical examples. No extraction/edge
code changed in the refactor or audit. Parser/graph fixes for the documented
BAD classes remain open, including de:groß's wrong MHG verb parent; the audit
did not implement the previously discussed disambiguation fix.

## DONE (cloud session 2026-12-31, pushed to main as 4817823): example regeneration

The ancestor→descendant arrows (rankdir=TB) + single-root example regeneration
is DONE — performed cloud-side via the lite-DB trick (repoint meta.dump_path at
local input/data.lite.jsonl, call make_lite.write_examples directly; script at
scratchpad/regenerate_examples.py). All 99 examples regenerated, check_dot.py
clean, 234 tests OK, pushed to main. SVGs render wider than the old artifacts
(sandbox font metrics) — known cloud limitation. A local session may optionally
regenerate again against the full DB for pixel-perfect font metrics, but this
is NOT required (content is correct; main/lite byte-identity holds within any
single environment).

## PENDING local verification (full DB only)

- The cloud checkout has no `input/etym.db`, so the full-DB comparison in
  `logs/verify_lite.py` could not run. Run
  `python logs/verify_lite.py` from the project root when the full DB is
  available. No DB rebuild is needed for this rendering-only migration.

## PARKED (per user 2026-12-30): inh+ primary / subsequent inh secondary suppression analysis

User asked: "what would be lost if subsequent inh edges are made secondary
after a successful inh+ edge" — clarified via structured question as:
**inh+ template = primary; after an inh+ edge resolves, suppress subsequent
plain `inh` templates from the same entry.** User then said "park this for
now" — analysis only, NO code changes, NO rebuild.

### Key findings (full DB: 11.07M entries / 9.09M edges / 357,563 inherited)

- Current code (`etylearn.py:493`) does `name.rstrip('+')` — `inh` and `inh+`
  are treated identically, both produce `inherited` edges.
- In the kaikki dump, `inh+` is typically a **duplicate of the first `inh`**
  (same parent), and subsequent plain `inh` templates carry the actual chain
  steps to deeper ancestors.
- **27,727 entries** have a plain `inh` after an `inh+` template.
- With the **"successful inh+" constraint** (suppression only when the inh+
  edge resolves in DB):
  - 11,877 entries trigger suppression; 15,850 have dangling inh+ (no trigger).
  - 17,561 suppressed inh edges; 10,913 exist in DB as `inherited`.
  - **9,539 (87%) redundant** — parent still reachable via kept edges.
  - **1,374 (13%) LOST** — parent unreachable without the suppressed edge.
- Without the "successful" constraint (unconditional): **9,407 lost**, incl.
  8,034 entries that would lose ALL inheritance connections (kept inh+
  dangles, suppressed inh was the only resolved edge).
- **Why the 1,374 losses happen:**
  - 827 (60%): inh+ parent is a dead end in the DB (0 own edges) — the direct
    inh edge is the ONLY path to that ancestor. E.g. `gl:color`: inh+ →
    `roa-opt:color` (dead end), suppressed inh → `la:color` (exists).
  - 545 (40%): the inh+ chain leads to a **different word** than the
    suppressed inh claims — the intermediate entry's own etymology contradicts
    the child's. E.g. `fr:son`: chain `fro:son` → `la:suus`, but direct inh →
    `la:sonus`. `fr:fruit`: chain → `la:fructus`, direct inh → `la:fruitus`.
    The direct inh edge is often MORE accurate than chain reconstruction.
- **Conclusion**: direct inh edges from the child often carry more accurate
  etymological info than BFS through intermediate entries reconstructs.

### Artifacts (committed in scratchpad/)

- `scratchpad/analyze_inh_plus_suppression.py` — unconditional variant
- `scratchpad/analyze_inh_plus_v2.py` — "successful inh+" constraint variant
- `scratchpad/investigate_lost_connections.py` — root-cause investigation
- `scratchpad/investigate_lost_v2.py` — root-cause (successful constraint)
- `scratchpad/inh_plus_suppression_report.txt` — full unconditional report
- `scratchpad/inh_plus_suppression_report_v2.txt` — full successful-constraint report

## PENDING (ON HOLD per user 2026-12-30): etymology_links / m-mention fallback — NOT implemented

Session "No-edge m template fallback" concluded 2026-12-30 evening with NO code
changes and NO rebuild. **This supersedes the ossum PENDING section below**,
which assumed this session would ship the fallback + rebuild — treat the
la:ossum → la:os(bone) verification as blocked/on-hold as well, and do not
wait on this session for rebuild coordination.

- **User report retracted.** The report ("if no edges are found, m templates
  should be taken into consideration", example scamnum/la) rested on the
  mistaken assumption that `{{m|...}}` mention templates appear in
  etymology_templates. They do NOT — kaikki does not extract them there
  (verified: scamnum's etymology_templates = [inh, inh, cog]; 0 'm' templates
  in the lite dump). The mention surfaces only via **etymology_links**, which
  the prune schema drops. User: "my bad", then concluded the session.
- **If the fallback is ever revived, verified findings (Dec 19 dump + etym.db):**
  - la:scamnum (source_id 2608585) has 0 edges in etym.db: its inh parents
    itc-pro *skaβnom and ine-pro *skabʰ-no-m are NOT in the dump → both
    dangle at build. The etymology's final "from *skabʰ-" exists only as
    etymology_links ["*skabʰ-", "Reconstruction:Proto-Indo-European/skabʰ-"].
  - PIE skabʰ- IS in the dump/DB: source_id 8374034 (ine-pro, pos root).
    Reconstruction entry words are stored WITHOUT the leading '*'
    (norm_node_word strips it; pass 1 stores normalized words; 0/875
    lite-dump words start with '*').
  - etymology_links: 2,871,251 lines of data.jsonl carry the field; 0
    occurrences in data.pruned.jsonl (removed by specs/dump-lite.schema.jsonc,
    keep-set read dynamically by make_pruned.py). A fallback needs: schema
    change + data.pruned.jsonl regeneration (~4.45 GB from 26.6 GB) + full DB
    rebuild, plus relaxing the pass-2 guard (etylearn.py:
    `if not obj.get('etymology_templates') and not has_form_of(obj): continue`).
  - la:ossum (source_id 4687781): no templates, etymology_links
    [["os","os#Latin"]] → edge (la,ossum)->(la,os) has 2 candidates
    (bone 6116 / mouth 6115); dump links carry no `<id:bone>` → build-time
    disambiguation case (gloss similarity should pick 'bone').
  - Cognate risk: etymology_links mixes m-mentions, template renderings and
    cog links; scamnum's links include ["स्कम्भ","स्कम्भ#Sanskrit"] and an
    sa:स्कम्भ entry EXISTS → a naive all-links fallback would add a wrong
    cognate ancestry edge (project convention: cognates excluded).
  - Link-target shapes seen: "Reconstruction:<Lang>/<word>",
    "<word>#<Lang>", bare words. Lang name→code mapping can be built from
    pass-1 langs (code→name) inverted; display texts often carry a leading
    '*' that norm_node_word strips.
- **Open design decisions** (asked via structured question, interrupted by the
  user's conclusion — no answers recorded): (1) trigger — build-time
  "0 resolved edges after template/form_of resolution" (covers scamnum+ossum)
  vs extraction-time "no templates at all" (ossum only, NOT scamnum);
  (2) filtering — skip links matching cognate-template refs
  (cog/ncog/doublet/dbt) + links duplicating extracted template edges, vs keep
  all links; (3) rel — new excludable rel (e.g. 'mention', form_of precedent)
  vs reusing 'derived'; (4) timing — batch prune regen + rebuild with the
  pending carnem rebuild (below) vs run immediately.
- **Survey script committed**: scratchpad/survey_etym_links.py (streams
  data.jsonl with a byte prefilter; counts link-line categories, template-name
  histogram incl. whether 'm' ever appears, link-target shapes, lang-name
  histograms, ossum-like samples; logs to logs/etylearn.log). Results land in
  scratchpad/survey_etym_links_result.json when a run completes (~4-6 min over
  the 26.6 GB dump). NOTE: the conclusion-time run was STOPPED at ~2.0M of
  2.87M link lines (session concluded) — no result JSON was written; re-run
  the script for the numbers.
- **Unassigned known issue (from the ossum session, still open)**: 149
  `la-cla:` variety-code refs dangle (la:retundus, data.jsonl 8967123,
  example); candidate fix = map variety codes to base lang. NOT folded in here.

## PENDING (from "la:ossum etymology link" session — concluded 2026-12-30, no code changes)

- **Verify la:ossum → la:os(bone) after the etymology_links fallback rebuild.**
  User reported the link from live Wiktionary (template
  `{{ety|la|:from<text:variant of>|os<id:bone>|text=+}}`); the Dec 19 dump line
  (data.jsonl 4703147, source_id 4687781) has only etymology_text +
  etymology_links. User decision: solved by the "No-edge m template fallback"
  session's work. After that session's rebuild, check ossum has an edge to
  la:os etym_id 'bone' (source_id 6116), NOT 'mouth' (6115) — two-candidate
  build-time disambiguation case (dump links carry no `<id:bone>`).
- **Variety-code parent refs dangle: 149 `la-cla:` refs, 0 `la-cla` entries.**
  Example: la:retundus (data.jsonl 8967123) → `la-cla:rotundus`, edge extracted
  but dropped at build (rotundus stored as lang 'la'). Candidate fix: map
  variety codes to base lang at extraction/resolution. Unassigned; the
  m-fallback session was informed and may fold it in.
- The "la:ossum etymology link" session is CONCLUDED/archived — do not wait on
  it for rebuild coordination (see updated note in the PENDING rebuild section
  below).

## PENDING: full DB rebuild for form_of lemma disambiguation (user decision 2026-12-30: batch later)

- **Fix implemented + committed** (`4d199e9`, session "la:carnem form_of
  lemma disambiguation"): `_disambiguate_at_build` gained a form_of-only
  tier (between etym_id match and gloss similarity) preferring candidates
  that are not themselves form_of entries; pass-1 lookup tuples gained a
  5th `is_form` element. Fixes la:carnem's form_of edge pointing at
  la:caro 182591 ("dative/ablative singular of caros") instead of the
  lemma 182590 ("flesh, meat"). Suite: 230 tests, 0 failures.
- **NOT yet rebuilt**: `input/etym.db` still stores the wrong edge
  (carnem 2914940 -> 182591). When batching a rebuild: coordinate with
  the "No-edge m template fallback" session (may also need a rebuild;
  the "la:ossum etymology link" session concluded 2026-12-30 with no
  changes — see PENDING section above), check the build sentinel, run
  plain `python build_db.py` (background, ~8-10 min), then verify:
  - carnem (source_id 2914940) form_of edge -> parent 182590;
  - form_of edge-count / disambiguation stats vs the previous build
    (9,175,921 edges total baseline; 1,870,923 disambiguated);
  - lite auto-sync runs automatically after the build; re-run the suite.
- Scratchpad evidence script: `scratchpad/query_carnem.py` (DB + dump
  inspection, old-vs-new disambiguation path on the real candidates).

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
- Webapp auto-appended triggers ('window','en') 16:01 and ('barn','is')
  16:02 committed (c6964d4) + artifacts synced (ff47ba0): data.lite.jsonl
  881 lines, 99 examples.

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

## Secondary-affix suppression is now UNCONDITIONAL (2026-12-30, cloud session)

Per user decision the pilot was adopted as standard build behavior and the
`--drop-secondary-affix` flag was REMOVED everywhere (etylearn.py build,
build_db.py, make_lite.py CLI, sync_lite param, auto-sync forwarding, meta
row). Every build now skips an entry's later affix-family templates once its
first affix-family template (af/suffix/prefix/confix, incl. ety `:af`)
stores an edge. Same-template multi-edges all kept; dangling first template
does not trigger; non-affix templates (inh/der/root/com/...) untouched
(es:ir keeps 3 origins).

- `input/etym.lite.db` rebuilt unconditionally cloud-side: 1168 edges (was
  1192 pre-adoption), langs/entries/edges verified IDENTICAL to the
  flag-built pilot artifact; examples regenerated byte-identical (zero
  diff). meta.dump_path repointed to D:\etylearn\input\data.lite.jsonl so
  source-line fetch keeps working on the Windows checkout.
- Suite cloud-side: 201 tests OK (flag-off test removed); check_mmd.py all OK.

REQUIRED local follow-up (from the cloud session): rebuild the full DB with
a plain `python build_db.py` so the local etym.db matches the committed lite
artifacts; auto-sync regenerates lite DB + examples and runs the main/lite
byte-identity verification that could not run cloud-side. **Done as part of
the 2026-12-30 evening merge** (local form_of line + origin/main
suppression line integrated in one merge commit; full rebuild + auto-sync
ran on the merged code — see git log).

## Active / coordinated work (2026-12-30 evening)

- **"Downward etymology edges" session** (separate Vibe session, same
  checkout): implementing the user-locked downward rel allowlist in
  bfs_descendants (only inherited/derived/borrowed/learned borrowing/
  semi-learned borrowing/root/back-formation/calque/partial calque going
  down; form_of + affix family + compound + surface analysis + blend +
  clipping excluded). Query-time only, no schema change. Its allowlist
  SUBSUMES the form_of always-skip committed in c329068 — fold into one
  rule when it lands. It agreed to implement after this session's merge
  concludes and made no git ops during the merge.
- **Merge integration (this session)**: local main (7 form_of commits,
  0024eac..ff47ba0) merged with origin/main (6 commits, 33a7ecd..09b3fdc,
  secondary-affix suppression). Conflict resolution: form_of extraction
  moved into _extract_entry_impl with sentinel tags (-1, False) so
  suppression never touches form_of edges; pass-2 guard keeps
  `not etymology_templates and not has_form_of(obj)`; both test classes
  kept (SecondaryAffixSuppressionTests + FormOf* + UnknownLangTriggerTests).
  Full DB rebuild + lite auto-sync run on the merged code.

(Previous tasks — the integer-ids test rewrite and full DB rebuild were
completed by the local session on 2026-12-30. See git log for details:
`81d90e1` test rewrite, `a0ef3c1` full DB rebuild, `607e5ca` webapp
TRIGGERS auto-append.)
