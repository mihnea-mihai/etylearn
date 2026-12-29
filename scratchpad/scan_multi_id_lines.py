# -*- coding: utf-8 -*-
"""Extract ALL dump lines with >1 distinct ety/etymon template id, with full
template detail, to inform the one-main-ID-per-line rule (tiebreaks, fallbacks).

Writes logs/multi_id_lines.txt (one JSON per line + summary).
"""
import json
import io
import sys
import datetime
from collections import Counter

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

DUMP = "D:/etylearn/input/data.jsonl"
OUT = "logs/multi_id_lines.txt"
LOG = "logs/etylearn.log"
PAT = b'"name": "ety'

def log(msg):
    stamp = datetime.datetime.now().isoformat(timespec="seconds")
    line = f"{stamp} [multi_id_scan] {msg}"
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line, flush=True)

def num_args(args):
    return tuple(sorted((k for k in args if str(k).isdigit()), key=int))

records = []
summary = Counter()
n_lines = 0
chunk = 64 * 1024 * 1024
with open(DUMP, "rb") as fin, open(OUT, "w", encoding="utf-8") as fout:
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
            ids = []
            for name, args in templates:
                i = str(args.get("id") or "").strip()
                if i and i not in ids:
                    ids.append(i)
            if len(ids) <= 1:
                continue
            # multi-ID line: record full detail
            sig_counts = Counter(
                (name, str(args.get("id") or "").strip(), num_args(args))
                for name, args in templates
            )
            dup_ids = []
            for (name, i, _na), c in sig_counts.items():
                if c >= 2 and i and i not in dup_ids:
                    dup_ids.append(i)
            base_ids = []
            for name, args in templates:
                if set(num_args(args)) <= {"1"}:
                    i = str(args.get("id") or "").strip()
                    if i and i not in base_ids:
                        base_ids.append(i)
            rec = {
                "line": n_lines, "lang": obj.get("lang_code"),
                "word": obj.get("word"), "pos": obj.get("pos"),
                "ids": ids, "dup_ids": dup_ids, "base_ids": base_ids,
                "templates": [
                    {"name": name, "id": str(args.get("id") or "").strip(),
                     "num_args": list(num_args(args)),
                     "arg2": (str(args.get("2"))[:80] if args.get("2") is not None else None),
                     "count": sig_counts[(name, str(args.get("id") or "").strip(), num_args(args))]}
                    for name, args in templates
                ],
            }
            records.append(rec)
            fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
            summary["multi_id_lines"] += 1
            summary[f"dup_ids_{len(dup_ids)}"] += 1
            if not dup_ids:
                summary["no_dup"] += 1
            if len(dup_ids) > 1:
                summary["multi_dup"] += 1
            if base_ids:
                summary["has_base"] += 1
            if set(base_ids) == set(dup_ids) and dup_ids:
                summary["base_eq_dup"] += 1
        if n_lines % 1_000_000 == 0:
            log(f"  ... {n_lines:,} lines, multi-id so far: {summary['multi_id_lines']}")

log(f"done: {n_lines:,} lines, {summary['multi_id_lines']} multi-id lines")
for k, v in sorted(summary.items()):
    log(f"  {k}: {v}")
with open(OUT, "a", encoding="utf-8") as f:
    f.write("\n# summary\n")
    for k, v in sorted(summary.items()):
        f.write(f"# {k}: {v}\n")
log(f"wrote {OUT}")
