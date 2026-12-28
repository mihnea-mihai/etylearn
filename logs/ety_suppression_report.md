# Impact report: ignoring all other templates whenever ety/etymon is present

Date: 2026-12-28 · Author: main-checkout session · Data: full dump `input/data.jsonl`
(11,121,531 lines, scanned in 364 s) · DB baseline: `input/etym.db` rebuilt
17:58:52 (4,433,594 edge rows; built with worktree parser `58efd81`)

## The rule under test

Per dump line (one entry's `etymology_templates` list):

- **Presence-based (literal reading):** if any template named `ety`/`etymon`
  is present, only ety/etymon templates are processed; every other relation
  template (`inh`, `der`, `bor`, `af`, `suffix`, `com`, `surf`, `root`, …)
  is ignored.
- **Yield-based (softer variant):** same, but only when the ety/etymon
  templates actually yield ≥ 1 edge.

Neither rule exists in the code today — both parsers process all templates
independently. This report measures what the rule would cost.

## Method

`logs/report_ety_suppression.py` streams the dump once, buffers lines
grouped by `(lang_code, word)` (dump is near-perfectly grouped: 5 valid
revisits per 1.5M lines measured; 11 ety-child revisits in the full run),
and per parser (main checkout `534a492` + worktree `58efd81`) computes:

- `cur` = all edges the word's lines produce today
- `new` = edges under the rule (per line: ety edges only if ety present)
- `loss = cur − new`, at word level, loose = `(parent_lang, parent_word)`,
  strict = `(parent_lang, parent_word, rel)`

Validation: extraction cross-checked against the built DB —
**worktree parser 150/150 sampled children exact match**, main parser
146/150 (the 4 diffs are only the known `affix` vs `affix-base` rel-label
difference between the two parsers). Zero JSON errors, zero extraction
errors, zero unattributed losses.

## Headline: yes, we lose real information

| Metric (main parser) | Value |
|---|---|
| Lines with ety/etymon | 935,014 (8.4% of all lines) |
| Lines with other relation templates | 1,857,413 |
| **Lines with both (affected)** | **217,220** (2.0% of lines; 23.2% of ety lines) |
| Edges on affected lines: rel-templates vs ety | 437,778 vs 725,646 |
| Affected lines with ≥1 rel-parent not mentioned by ety (line level) | 81,371 (37.5%) |
| **Words (children) losing ≥1 parent (db level)** | **95,272** (4.5% of 2,136,841 words with edges) |
| **Distinct child→parent links that vanish (loose)** | **107,476 = 2.6% of the DB's 4,074,755 word-level edges** |
| Distinct (child→parent, rel) pairs lost (strict) | 197,149 = 4.8% of 4,130,114 |
| Worktree parser (built the current DB): loose / strict | 107,057 (2.6%) / 152,828 (3.7%) — agrees within 0.4% loose |

The loose number is the robust headline: **~107K direct parent links across
~95K words would disappear from the graph**, identical under both parsers.

## What is lost

Lost edges by originating template (main parser; counts are
lost-key × template attributions, so a key produced by two templates counts
twice):

| Template | Lost | Lines where present on affected lines | Loss rate |
|---|---|---|---|
| `suffix` | 55,226 | 29,143 | ~1.9 |
| `compound` | 34,970 | 16,520 | ~2.1 |
| `prefix` | 28,520 | 14,856 | ~1.9 |
| `der` | 22,019 | 34,968 | 0.63 |
| `inh` | 21,042 | 63,152 | 0.33 |
| `surf` | 9,442 | 5,221 | 1.8 |
| `com` | 8,381 | — | — |
| `af` | 6,268 | 74,105 | 0.08 |
| `suf` | 3,474 | — | — |
| `root` | 3,428 | 4,097 | 0.84 |
| `bor` | 2,926 | 25,253 | 0.12 |

By relation: compound 43,351 · suffix 29,446 + suffix-base 29,251 ·
derived 22,430 · **inherited 21,042** · prefix 14,321 + prefix-base 14,199 ·
surface analysis 9,442 · root 3,428 · borrowed 2,950.

**Pattern:** word-formation templates (`suffix`/`prefix`/`compound`/`surf`)
co-occurring with ety trees are almost never covered by the tree (loss rate
~2 edges per line), while `inh`/`af`/`bor` usually are (rate 0.1–0.3). The
ety tree encodes the inheritance chain but frequently omits affix/compound
components and secondary inheritance statements.

**Language concentration:** de 64,530 + it 49,845 = **58% of all strict
losses**; then en 16,335, fr 4,956, ca 4,580, grc 4,009, el 3,141, la 3,072.
German and Italian lean heavily on suffix/prefix/compound templates next to
ety trees.

## Line level vs graph level

- Line-level loose loss sums to 125,020; after merging sibling lines of the
  same word, 107,476 distinct links remain lost → **~14% is rescued by other
  lines of the same word**.
- Strict − loose = 89,673: (parent, rel) pairs lost where the parent
  survives via another edge with a **different rel label** (e.g. ety says
  `derived`, `inh` says `inherited`) — rel-label disagreement, itself a
  data-quality signal.

## Does the ancestry graph actually change? (reachability spot-check)

`logs/reach_check_ety.py` on the 150 collected examples (354 lost parents),
BFS in the current DB, banning the child's lost direct edges (approximation
that **overestimates** survival, so true loss ≥ measured):

- **206/354 (58%) of lost parents become unreachable** — genuine graph loss
- 148/354 (42%) survive via alternate paths (redundant star-style
  short-circuits that query-time recursion reconstructs anyway)
- 98/150 example words keep real damage; 52/150 lose only redundant edges

Concrete: `en/free` loses 4 direct `inherited` edges but all 4 ancestors
survive via `enm/fre`; `fr/chien` loses `fro/chien`, `frm/chien`,
`la/canis` and none survive (its ety tree points straight at `ine-pro/ḱwṓ`).

## Concrete demo on the project's own examples

`logs/lite_rule_demo.py`: two temp DBs built from `input/data.lite.jsonl`
(main parser), current rule vs suppression rule, ancestry diff:

| Query | Current | Suppression | Effect |
|---|---|---|---|
| mother/en | 22 nodes / 23 edges | 17 / 17 | loses *muþraz, *múHtrom, *-tḗr, *-an, both *fukkōną nodes, the motherfucker compound branch |
| sister/en | 10 / 9 | 6 / 5 | loses *h₁ésh₂r̥, *-sōr, *swé, sistren, and the *swestēr→*swésōr edge |
| modren/enm | 10 / 9 | 8 / 7 | loses *-an and *-tḗr nodes |
| father/en | 8 / 7 | 8 / 7 | nodes kept; *ph₂tḗr's suffix edges to *peh₂- and *-tḗr gone (edge set shifts after reduction) |
| brother/en | 13 / 12 | 13 / 12 | nodes kept; *h₂éh₁tēr's suffix edges gone |

## Presence-based vs yield-based

Barely different: 107,477 vs 103,371 loose loss events (−3.8%). Only 3,397
affected lines have an ety template that yields zero edges (5,133 rel edges
at risk); the yield-based variant rescues exactly those.

## Collateral across etymology sections

2.3% of line-level lost strict edges (5,042 of 217,876) carry a different
child `etym_id` than the line's ety edges — line-level suppression bleeds
into *other* etymology sections of the same entry, not just the section the
ety tree belongs to.

## The reverse direction (context)

Ety templates are not a superset either: on affected lines they mention
65,773 parents (on 63,209 lines) that the plain templates don't mention.
The two template families overlap only partially, in both directions.

## Caveats

- Word-level projection merges `etym_id` sections; the DB stores id-level
  edges, so percentages vs the DB are approximate (loose counts are exact
  at word level).
- Grouping assumption: near-perfect dump grouping measured; 11 ety-child
  revisits in the full run (negligible).
- Reachability check bans only the root's lost edges (deeper affected nodes
  keep theirs) → overestimates survival; true reachability loss ≥ 58%.
- Examples are first-encountered, capped at 10 per language.
- Lite demo uses the main parser on the lite dump (which predates the
  worktree arg-2 fix); the rule-vs-no-rule diff on identical input is
  unaffected by that.

## Bottom line

**Yes — we lose things.** Line-level suppression of all other templates
when ety/etymon is present would remove ~107K distinct child→parent links
(2.6% of word-level edges) across ~95K words, concentrated in German/Italian
and in suffix/prefix/compound/surface-analysis relations, and a majority
(~58% in the spot-check, a lower bound) of those are genuine reachability
losses, not redundant short-circuits. It would also visibly shrink the
project's own example graphs (mother 22→17 nodes, sister 10→6).

If the goal is deduplication, edge-level dedup (drop a plain-template edge
only when the same parent **and rel** is already produced by an ety template
on the same line) loses zero parent links by construction; the residual
question is only the ~90K rel-label disagreements, which are information in
their own right.

## Artifacts

- `logs/report_ety_suppression.py` — scanner (both parsers, both rule variants)
- `logs/ety_suppression_results.json` — full results (stats, breakdowns, 150 examples, cross-check samples)
- `logs/crosscheck_ety.py` — DB cross-check (worktree 150/150)
- `logs/reach_check_ety.py` — reachability spot-check
- `logs/lite_rule_demo.py` — trigger-word graph diff demo

---

## Addendum: yield-based variant, full-dump re-run (2026-12-28 20:12)

Re-ran the scanner with yield-based example collection (suppress other
templates only when the line's ety/etymon templates yield >= 1 edge).
Main parser only (the worktree parser path was removed with the PIE
session's worktree cleanup). Full results:
`logs/ety_suppression_results_yield.json`; compact example listing:
`logs/ety_examples_yield_compact.txt`.

| Metric (main parser) | Presence-based | Yield-based | Delta |
|---|---|---|---|
| Groups (words) with loss | 95,272 | 93,374 | −1,898 (−2.0%) |
| Loose loss events | 107,477 | 103,371 | −4,106 (−3.8%) |
| Strict loss events | 197,150 | 192,967 | −4,183 (−2.1%) |

The entire spared margin comes from the 3,397 affected lines whose ety
template is present but yields 0 edges (5,133 rel edges on them) — exactly
the lines yield-based spares. In the capped 150-example sample: 9 children
fully spared (e.g. `ab-/de`, `abdomen/la`, `in/la`, `o/pt` — header-only
etymon + real `inh`/`der`/`suffix` templates), 4 more partially spared
(13 edges). The bulk of the loss is NOT from ety-empty lines: top yield
examples still lose 4–5 edges each (`cat/en`, `December/en`, `libre/fr`,
`wolf/af`, `is/ang`, `dictionary/en`, …), so yield-based barely dents the
headline conclusion. mother/en under yield-based: 19 nodes / 19 edges
(vs 17/17 presence, 23/25 current) — saves `*-an` and `*-tḗr`; the muþraz
and fukk- branches still die (details: `logs/mother_loss_detail.txt`,
`logs/mother_yield_demo.py`).
