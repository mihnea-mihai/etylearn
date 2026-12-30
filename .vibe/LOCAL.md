# Local session tasks

## Secondary-affix pilot (added 2026-12-30, cloud session, branch vibe/affix-pilot-d268a5)

`etylearn.py build --drop-secondary-affix` (also in `build_db.py`) is an
opt-in pilot: once an entry's first affix-family template (af/suffix/prefix/
confix, incl. ety `:af`) stores an edge, edges from its later affix-family
templates are skipped. Default is OFF; default builds are unchanged
(verified: fresh default lite build = 1192 edges = committed etym.lite.db).

On the lite dump the pilot removes 24 edges (1192 -> 1168); 69 entries lose
nodes via ancestry-chain cascade (max -3, e.g. en:brother 12->9, de:Zeit
13->10 through ine-pro:bʰréh₂tēr losing its second af analysis).

Local-session follow-ups:
- Measure on the full dump: `python build_db.py --drop-secondary-affix
  --no-sync-lite --db /tmp/etym.pilot.db` and compare edge counts plus a
  graph sample against the current etym.db before deciding.
- If adopted: flip the default, wire the flag through
  `make_lite.sync_lite` (its `SimpleNamespace` build call currently lacks
  the attr, so `getattr` defaults to False), rebuild the full DB, and let
  the lite sync regenerate examples.
- User to confirm the cascade is acceptable (brother/Zeit/sun graphs shrink
  because bʰréh₂tēr-style alternative segmentations disappear).

(Previous tasks — the integer-ids test rewrite and full DB rebuild were
completed by the local session on 2026-12-30. See git log for details:
`81d90e1` test rewrite, `a0ef3c1` full DB rebuild, `607e5ca` webapp
TRIGGERS auto-append.)
