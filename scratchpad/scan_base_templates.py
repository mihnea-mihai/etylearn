# -*- coding: utf-8 -*-
"""Blast-radius scan for the 'one main etym ID per entry' rule change.

For every dump line with ety/etymon templates, count:
- distinct template ids (current duplication: entry stored under each)
- 'base' templates: numeric args subset of {'1'} (no arg 2+) — the arg-less ones
- base ids (any template name) vs base etymon ids only
- 'dup' ids: template ids appearing >=2 times in the line (kaikki duplicates
  the entry's own section template)
- divergence: base id set != dup id set (the two candidate rules disagree)

Writes logs/base_template_scan.txt; logs to logs/etylearn.log.
"""
import json
import io
import sys
import datetime
from collections import Counter

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

DUMP = "D:/etylearn/input/data.jsonl"
OUT = "logs/base_template_scan.txt"
LOG = "logs/etylearn.log"
PAT = b'"name": "ety'

def log(msg):
    stamp = datetime.datetime.now().isoformat(timespec="seconds")
    line = f"{stamp} [base_scan] {msg}"
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line, flush=True)

counts = Counter()
diverge_examples = []

def num_args(args):
    return {k for k in args if str(k).isdigit()}

n_lines = 0
chunk = 64 * 1024 * 1024
with open(DUMP, "rb") as fin:
    tail = b""
    while True:
        block = fin.read(chunk)
        if not block:
            break
        data = tail + block
        lines = data.split(b"\n")
        tail = lines.pop()
        for line in lines:
            n_lines += 1
            if PAT not in line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            templates = []
            for t in obj.get("etymology_templates") or []:
                if not isinstance(t, dict):
                    continue
                name = (t.get("name") or "").lower().rstrip("+").strip()
                if name not in ("ety", "etymon"):
                    continue
                args = t.get("args") or {}
                if isinstance(args, dict):
                    templates.append((name, args))
            if not templates:
                continue
            counts["lines_with_ety"] += 1

            ids = []
            for name, args in templates:
                i = str(args.get("id") or "").strip()
                if i and i not in ids:
                    ids.append(i)
            if len(ids) > 1:
                counts["multi_id_lines"] += 1

            # base = numeric args subset of {'1'} (no arg 2+)
            base_ids, base_etymon_ids = [], []
            for name, args in templates:
                if num_args(args) <= {"1"}:
                    i = str(args.get("id") or "").strip()
                    if i:
                        if i not in base_ids:
                            base_ids.append(i)
                        if name == "etymon" and i not in base_etymon_ids:
                            base_etymon_ids.append(i)
            if base_ids:
                counts["has_base"] += 1
                if base_etymon_ids:
                    counts["has_base_etymon"] += 1
                if len(base_ids) > 1:
                    counts["multi_base_ids"] += 1
            if len(ids) > 1 and not base_ids:
                counts["multi_id_no_base"] += 1

            # dup ids: template (name, id, numeric args) appearing >=2 times
            sig_counts = Counter(
                (name, str(args.get("id") or "").strip(),
                 tuple(sorted(num_args(args))))
                for name, args in templates
            )
            dup_ids = []
            for (name, i, _na), c in sig_counts.items():
                if c >= 2 and i and i not in dup_ids:
                    dup_ids.append(i)
            if dup_ids:
                counts["has_dup"] += 1

            # divergence between the two candidate base rules
            if base_ids and dup_ids and set(base_ids) != set(dup_ids):
                counts["base_ne_dup"] += 1
                if len(diverge_examples) < 15:
                    diverge_examples.append({
                        "lang": obj.get("lang_code"), "word": obj.get("word"),
                        "pos": obj.get("pos"), "ids": ids,
                        "base_ids": base_ids, "dup_ids": dup_ids,
                    })
            if base_ids and dup_ids and set(base_ids) == set(dup_ids):
                counts["base_eq_dup"] += 1
        if n_lines % 1_000_000 == 0:
            log(f"  ... {n_lines:,} lines, ety lines so far: {counts['lines_with_ety']:,}")

log(f"done: {n_lines:,} lines")
for k, v in sorted(counts.items()):
    log(f"  {k}: {v:,}")

with open(OUT, "w", encoding="utf-8") as f:
    f.write("# base-template rule blast-radius scan\n")
    f.write(f"# dump: {DUMP}\n# lines: {n_lines:,}\n\n")
    for k, v in sorted(counts.items()):
        f.write(f"{k}: {v:,}\n")
    f.write("\n## divergence examples (base_ids != dup_ids)\n")
    for e in diverge_examples:
        f.write(json.dumps(e, ensure_ascii=False) + "\n")
log(f"wrote {OUT}")
