# Local session tasks

## Secondary-affix pilot APPLIED to lite artifacts (2026-12-30, cloud session)

The user chose to apply the pilot. Done cloud-side and pushed to main:
- `input/etym.lite.db` rebuilt from `input/data.lite.jsonl` WITH
  `--drop-secondary-affix`: 1168 edges (was 1192), meta.drop_secondary_affix=1.
  meta.dump_path repointed to the previous value (D:\etylearn\input\data.lite.jsonl)
  so source-line fetch keeps working on the Windows checkout.
- `examples/*.md` regenerated from the pilot lite DB via
  `make_lite.write_examples` (96 files). Verified the regeneration process is
  faithful: a DEFAULT build + write_examples reproduces the previously
  committed examples byte-identically, so all example diffs are pilot effects.
- Flag now wired through `make_lite.sync_lite` (new `drop_secondary_affix`
  param), the auto-sync call in `etylearn._build_database`, and the
  `make_lite.py` CLI, so main and lite builds can stay consistent.
- Suite: 202 tests OK; `check_mmd.py examples/*.md` all OK.

REQUIRED local follow-up (do not run plain builds meanwhile):
- Rebuild the full DB WITH the flag so main/lite stay consistent:
  `python build_db.py --drop-secondary-affix`
  (auto-sync now propagates the flag to the lite build + examples).
  Until then the local etym.db is unsuppressed while the committed lite
  artifacts are suppressed, so main/lite graphs differ by design.
- Note the lite dump closure may shrink on re-sync (fewer reachable nodes
  after suppression); data.lite.jsonl was NOT regenerated cloud-side.
- The code default is still OFF. If the pilot should be sticky, flip the
  default (or always pass the flag); otherwise a plain local
  `python make_lite.py` / `build_db.py` run will regenerate UNSUPPRESSED
  artifacts and overwrite the pilot ones.
- Cloud-side caveat: sync_lite's main/lite byte-identity verification could
  not run here (no full etym.db / data.pruned.jsonl in cloud); the local
  re-sync above restores that verification.

Pilot semantics (as implemented): once an entry's first affix-family
template (af/suffix/prefix/confix, incl. ety `:af`) stores an edge, edges
from its later affix-family templates are skipped. Same-template multi-edges
all kept; dangling first template does not trigger; non-affix templates
(inh/der/root/com/...) untouched (es:ir keeps 3 origins). Lite measurement:
-24 edges; 69 entries lose nodes via chain cascade (max -3, e.g. brother
14->11 nodes in examples, Zeit 13->10).

(Previous tasks — the integer-ids test rewrite and full DB rebuild were
completed by the local session on 2026-12-30. See git log for details:
`81d90e1` test rewrite, `a0ef3c1` full DB rebuild, `607e5ca` webapp
TRIGGERS auto-append.)
