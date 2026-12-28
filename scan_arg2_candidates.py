# -*- coding: utf-8 -*-
"""Classify bare arg-2 ety/etymon values before enabling their extraction."""
import datetime
import io
import json
import re
import sys
from collections import Counter

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
DUMP = "D:/etylearn/input/data.jsonl"
OUT = "logs/arg2_candidates.txt"
LOG = "logs/etylearn.log"
PATTERNS = (b'"name": "ety', b'"name":"ety')
ANNOT_RE = re.compile(r"<[^>]*>")
ARTIFACT_RE = re.compile(r"[\[\]{}<>]")


def log(msg):
    line = f"{datetime.datetime.now().isoformat(timespec='seconds')} [arg2_candidates] {msg}"
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line, flush=True)


def clean(value):
    if not value:
        return None
    value = ANNOT_RE.sub("", str(value)).strip()
    return value or None


def classify(raw, args):
    ref = clean(raw)
    if not ref:
        return "empty", ref
    if ref.startswith(":"):
        return "relmarker", ref
    if ARTIFACT_RE.search(ref) or "<ety:" in str(raw) or "<LINK" in str(raw):
        return "artifact", ref
    numeric = [k for k in args if k.isdigit() and int(k) > 2]
    if numeric:
        return "component-plus-more", ref
    return "simple-component", ref


def main():
    counts = Counter()
    examples = {}
    n_lines = 0
    chunk = 64 * 1024 * 1024
    log(f"scanning {DUMP}")
    with open(DUMP, "rb") as fin:
        tail = b""
        while True:
            block = fin.read(chunk)
            if not block:
                break
            lines = (tail + block).split(b"\n")
            tail = lines.pop()
            for line in lines:
                n_lines += 1
                if not any(p in line for p in PATTERNS):
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                for t in obj.get("etymology_templates") or []:
                    if not isinstance(t, dict):
                        continue
                    name = (t.get("name") or "").lower().rstrip("+").strip()
                    if name not in ("ety", "etymon"):
                        continue
                    args = t.get("args") or {}
                    if not isinstance(args, dict) or args.get("2") is None:
                        continue
                    raw = args.get("2")
                    if str(raw).strip().startswith(":"):
                        continue
                    category, ref = classify(raw, args)
                    key = (name, category)
                    counts[key] += 1
                    if len(examples.setdefault(key, [])) < 8:
                        examples[key].append({
                            "lang": obj.get("lang_code"), "word": obj.get("word"),
                            "pos": obj.get("pos"), "raw": str(raw)[:500],
                            "cleaned": ref, "args": args,
                        })
                if n_lines % 1_000_000 == 0:
                    log(f"... {n_lines:,} lines")
        if tail and any(p in tail for p in PATTERNS):
            try:
                obj = json.loads(tail)
                for t in obj.get("etymology_templates") or []:
                    if not isinstance(t, dict):
                        continue
                    name = (t.get("name") or "").lower().rstrip("+").strip()
                    args = t.get("args") or {}
                    if name in ("ety", "etymon") and isinstance(args, dict) and args.get("2") is not None:
                        raw = args.get("2")
                        if not str(raw).strip().startswith(":"):
                            category, ref = classify(raw, args)
                            counts[(name, category)] += 1
            except Exception:
                pass
    log(f"done: {n_lines:,} lines; {sum(counts.values()):,} bare arg2 templates")
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(f"# lines scanned: {n_lines:,}\n")
        for key, count in sorted(counts.items()):
            f.write(f"{key[0]:10s} {key[1]:22s} {count:,}\n")
        for key, vals in sorted(examples.items()):
            f.write(f"\n## {key[0]} / {key[1]}\n")
            for value in vals:
                f.write(json.dumps(value, ensure_ascii=False) + "\n")
    log(f"wrote {OUT}")


if __name__ == "__main__":
    main()
