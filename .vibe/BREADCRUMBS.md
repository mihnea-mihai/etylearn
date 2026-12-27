# Breadcrumbs

## Project
Etylearn: builds etymology graphs from the Wiktionary dump.

## Key files
- `input/wiktextract.jsonl` — the dump (26.6 GB, 11.1M lines, LF endings, raw UTF-8). Never load into context; stream only.
- `wiktextract.jsonc` — the JSON spec: which nodes to keep when trimming.
- `pipeline/trim_dump.py` — streams the dump, writes `input/wiktextract.trimmed.jsonl`
  keeping only spec nodes: top-level `word`, `lang_code`, `lang`, `pos`, `etymology_templates`;
  templates filtered to `name` in {root, etymon}, args trimmed to
  root={2,3}, etymon={2,3,id}. Logs to `logs/etylearn.log` (append, `--log` to override, '' disables).
  Output written with `newline="\n"` (LF) — first version had CRLF, regenerated.
- `pipeline/filter_dump.py` — parses the TRIMMED dump (per user, not the main dump), 3 streaming passes:
  1) word index (dict word->canonical str), 2) per-word reference line counts via raw-text patterns
  `"WORD"` (JSON token decode + index membership), `:WORD"` and `:WORD<` (regex `:([^"\\<>{}\[\],]+)"` / `<`),
  3) write kept lines verbatim, excluded lines as bare `\n` (line numbers preserved).
  Keep rule: word referenced in >=2 lines, or its single referencing line is not itself
  (own line always self-refs via its "word" token). Default output `input/wiktextract.trimmed.kept.jsonl`.
  Also logs to `logs/etylearn.log`. Needs a few GB RAM at full scale (~9.2M unique words).

## Data shape notes (confirmed against dump)
- Template entries look like `{"name": "etymon", "args": {...}, "expansion": "..."}`;
  `id` lives inside `args`; extra args keys ("1", "tree", "title") and `expansion` are dropped.
- Trimmed dump: 11,121,531 lines, 9,233,203 unique words, 50,133 lines with non-string (null) word,
  110,635 lines with templates (59,330 root + 114,542 etymon entries). ~1.09 GB vs 26.6 GB dump.
- Git Bash converts POSIX argv paths (/tmp/x, /c/...) for native exes, but NOT paths inside heredoc
  scripts — use explicit `C:/Users/...` there. Windows temp = /c/Users/Mihnea/AppData/Local/Temp.
- Windows: use `PYTHONIOENCODING=utf-8` when printing non-ASCII to console; write files with
  `newline="\n"` to avoid CRLF translation.

## Verification done
- trim_dump: 100k-line sample schema-validated + cross-checked vs source; full run 226s, all 11.1M
  lines schema-valid.
- filter_dump: 2000-line sample — all 2000 keep/blank decisions match an independent brute-force
  implementation of the literal rule (substring `"W"` / `:W"` / `:W<` in any other line), kept lines
  verbatim; 100k sample — 0 structural violations, 300 random spot-checks match, 1.8s runtime
  (full run extrapolates to ~3-4 min). Sample: 97,606 kept / 2,394 blanked of 100k.
- Caveat of the textual rule (by design): words colliding with other JSON strings (lang_code "en",
  pos "noun", key "word") always count as referenced; words with multiple entries reference each other.

## Status
- Trim regen done (2026-12-27T17:06Z): 11,121,531 lines, 0 malformed, 234.7s, LF endings, logged in
  logs/etylearn.log. User keeps logs/.gitkeep in git -> .gitignore uses `logs/*.log`, not `logs/`.
- Full filter run done (2026-12-27T17:10Z, 174.9s): input/wiktextract.trimmed.kept.jsonl (287 MB),
  2,905,520 kept / 8,216,011 blanked (incl. 50,133 null-word lines), 0 malformed.
  Verified: line count 1:1 (11,121,531), 0 verbatim mismatches over all lines, grep spot-checks
  (blanked words appear in exactly 1 line = own; kept word "dictionary" in 10 lines).
- Session concluded 2026-12-27: pipeline scripts + .gitignore + this file committed by the session;
  user's own changes (AGENTS.md "Conventions" section, logs/.gitkeep) deliberately left uncommitted.
