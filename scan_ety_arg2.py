# -*- coding: utf-8 -*-
"""Scan the full dump for ety/etymon templates whose arg 2 is NOT a ':rel' marker.

The current extract_entry() skips such templates entirely (rel_arg must start
with ':'), which is why ine-pro/-éh₂ has no edge to *-h₂. This scanner counts
how widespread that shape is, to size the TODO item.

Writes logs/ety_arg2_scan.txt and logs to logs/etylearn.log.
"""
import json
import io
import sys
import datetime
from collections import Counter

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

DUMP = "D:/etylearn/input/data.jsonl"
OUT = "logs/ety_arg2_scan.txt"
LOG = "logs/etylearn.log"

def log(msg):
    stamp = datetime.datetime.now().isoformat(timespec="seconds")
    line = f"{stamp} [ety_arg2_scan] {msg}"
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line, flush=True)

PATTERNS = [b'"name": "ety', b'"name":"ety']

def classify(args):
    """Return shape tag for one ety/etymon template's args."""
    if not isinstance(args, dict):
        return "args-not-dict"
    a2 = args.get("2")
    if a2 is None:
        return "arg2-missing"
    a2s = str(a2).strip()
    if not a2s:
        return "arg2-empty"
    if a2s.startswith(":"):
        return "arg2-relmarker"
    return "arg2-component"  # <- the gap: skipped by extract_entry

def main():
    log(f"scanning {DUMP}")
    shape_counts = Counter()          # template-level
    entry_counts = Counter()          # line-level: does the line have >=1 gap template
    gap_examples = []
    gap_langs = Counter()
    gap_words = Counter()
    n_lines = n_matched = n_json = 0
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
                if not any(p in line for p in PATTERNS):
                    continue
                n_matched += 1
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                n_json += 1
                has_gap = False
                for t in obj.get("etymology_templates") or []:
                    if not isinstance(t, dict):
                        continue
                    name = (t.get("name") or "").lower().rstrip("+").strip()
                    if name not in ("ety", "etymon"):
                        continue
                    shape = classify(t.get("args"))
                    shape_counts[(name, shape)] += 1
                    if shape == "arg2-component":
                        has_gap = True
                        if len(gap_examples) < 40:
                            gap_examples.append({
                                "lang": obj.get("lang_code"), "word": obj.get("word"),
                                "pos": obj.get("pos"), "template": name,
                                "args": json.dumps(t.get("args"), ensure_ascii=False)[:300],
                            })
                        gap_langs[obj.get("lang_code")] += 1
                        gap_words[(obj.get("lang_code"), obj.get("word"))] += 1
                if has_gap:
                    entry_counts["lines_with_gap"] += 1
                else:
                    entry_counts["lines_without_gap"] += 1
            if n_lines % 1_000_000 == 0:
                log(f"  ... {n_lines:,} lines, {n_matched:,} prefilter hits, "
                    f"gap lines so far: {entry_counts['lines_with_gap']:,}")
        if tail and any(p in tail for p in PATTERNS):
            try:
                obj = json.loads(tail)
                n_json += 1
            except Exception:
                pass

    log(f"done: {n_lines:,} lines, {n_matched:,} prefilter hits, {n_json:,} parsed")
    log(f"template shapes: {dict(shape_counts)}")
    log(f"lines with >=1 arg2-component ety/etymon template: {entry_counts['lines_with_gap']:,}")
    log(f"distinct (lang,word) with gap templates: {len(gap_words):,}")

    with open(OUT, "w", encoding="utf-8") as f:
        f.write("# ety/etymon arg-2 shape scan\n")
        f.write(f"# dump: {DUMP}\n# lines scanned: {n_lines:,}\n\n")
        f.write("## template-level shape counts\n")
        for (name, shape), c in sorted(shape_counts.items()):
            f.write(f"{name:10s} {shape:18s} {c:,}\n")
        f.write(f"\n## line-level\nlines with >=1 arg2-component template: {entry_counts['lines_with_gap']:,}\n")
        f.write(f"distinct (lang,word) affected: {len(gap_words):,}\n")
        f.write("\n## top languages by gap-template count\n")
        for lang, c in gap_langs.most_common(25):
            f.write(f"{lang:10s} {c:,}\n")
        f.write("\n## top (lang,word) by gap-template count\n")
        for (lang, word), c in gap_words.most_common(40):
            f.write(f"{lang:10s} {word!r:30s} {c:,}\n")
        f.write("\n## examples (first 40)\n")
        for e in gap_examples:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    log(f"wrote {OUT}")

if __name__ == "__main__":
    main()
