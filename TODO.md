# TODO

## Done (2026-12-28)

- **One main etymology ID per dump line.** Main ID = id of the first
  ety/etymon template with a non-empty `id`; one entries row per dump line;
  all of a line's edges remapped to that ID. `-éh₂`: 9 webapp candidates -> 3
  (`collective nouns` / `o-grade` / `zero-grade`). Only 230 dump lines had
  >1 template ID; every other line is unchanged. Full DB rebuilt.
  (Conflation investigation parked — see `etymology-entry-conflation.md`.)

## 1. Add the missing `-éh₂ → *-h₂` etymology link (ety/etymon arg-2 component shape)

**Observed:** 2026-12-28 while listing the entries of
`Reconstruction:Proto-Indo-European/-éh₂` (see `logs/eh2_page_entries.txt`).

**Problem.** All 3 dump entries of that page have `etymology_text: "From *-h₂"`
and `ety`/`etymon` templates whose **arg 2 is the parent component itself**,
not a `:rel` marker, e.g.:

```json
{"name": "ety", "args": {"1": "ine-pro", "id": "collective nouns",
  "2": "*-h₂<id:collective nouns><pos:suffix originally used to form collective nouns, ...>",
  "pos": "suffix"}}
```

`extract_entry()` (etylearn.py, `ETY_TEMPLATES` branch) requires arg 2 to start
with `:`; otherwise the whole template is skipped. Net effect: node
`(ine-pro, -éh₂)` has **0 ascending edges** in the DB even though the target
`(ine-pro, -h₂, suffix, etym_id='collective nouns')` exists as an entry, and
every one of the page's entries says "From *-h₂".

**Impact (measured by full-dump scan, `scan_ety_arg2.py` → `logs/ety_arg2_scan.txt`):**

- 8,314 templates with the arg-2-component shape (5,158 `ety` + 3,156 `etymon`),
  on **5,447 dump lines / 4,656 distinct (lang,word)** — small but real.
- Top languages: la 1,301 · pl 1,064 · en 795 · pt 697 · grc 490 · ar 415 ·
  sa 342 · tl 312 · ine-pro 267.
- `-éh₂` is the single most-affected word (10 templates, tied with en `pog`),
  because all 3 of its entries carry the duplicated template pool.
- For contrast: 1,436,113 ety/etymon templates have a proper `:rel` marker in
  arg 2 and are parsed fine.
- The 423,099 arg2-**missing** ety/etymon templates were sampled
  (`sample_ety_arg2missing.py`): all are header-only section markers
  (e.g. `{"1":"en","id":"baked"}`, `{"1":"pt","nl":"1"}`) with no components
  in args 3+ — skipping them is correct, no action needed. (Kaikki numbers
  positional args contiguously, so arg2-missing implies no args 3+.)

**Fix direction.** When arg 2 does not start with `:`, treat it as the first
component (start component extraction at arg 2 instead of arg 3) and assign a
default relation. Open design questions:

- default `rel`: `derived`? `inherited`? does it depend on the template name
  (`ety` vs `etymon`)? Look at the affected words in `logs/ety_arg2_scan.txt`
  before deciding.
- templates with arg 2 missing entirely carry no parent information — keep
  skipping them (verified header-only, see above).
- `<id:...>` / `<pos:...>` / `<t:...>` annotations in the component are already
  handled by `clean_term` / `referenced_id`.

**Verification.** Simulated on the lite dump: with the fix, all 3 `-éh₂` lines
generate the *identical* signature `{(ine-pro, -h₂, <default rel>)}` even though
their raw template lists differ (3 vs 4 vs 3 edges, different `child_id`s,
duplicates). Directly relevant to the etymology-entry conflation proposal —
see `etymology-entry-conflation.md` (the conflation rule should ignore
`child_id`/duplicates and compare edge *sets*).

## 2. (Parked) Dangling parent references

Measured while investigating conflation (20,000 sampled edges): **26.5% of
edges point to a parent (word[, etym_id]) that has no matching entries row**;
`bfs_ancestry` silently drops those edges at query time. Pre-existing data
issue, independent of conflation — worth its own investigation someday
(normalization mismatches? referenced forms that have no lemma page?).
