"""Trim the wiktextract dump down to the nodes kept by the JSON spec.

Reads the dump (input/wiktextract.jsonl) line by line and writes one trimmed
line per input line, keeping only the nodes described in wiktextract.jsonc:

  top level: word, lang_code, lang, pos, etymology_templates
  etymology_templates: only entries whose `name` is "root" or "etymon",
    each trimmed to the fields of its respective spec entry:
      root   -> {name, args: {2, 3}}
      etymon -> {name, args: {2, 3, id}}

Every input line is replicated (entries with no matching templates get an
empty etymology_templates list; missing top-level fields become null).
Output lines are LF-terminated, like the original dump.

All progress and stats are appended to logs/etylearn.log as well as printed
to the console.

Usage:
    python pipeline/trim_dump.py                     # full dump
    python pipeline/trim_dump.py --limit 50000       # first 50k lines (test)
    python pipeline/trim_dump.py -i in.jsonl -o out.jsonl
"""

import argparse
from datetime import datetime, timezone
import json
import os
import sys
import time

# Fields kept per template name, per wiktextract.jsonc.
TEMPLATE_ARGS = {
    "root": ("2", "3"),           # 2: target lang_code, 3: target lemma
    "etymon": ("2", "3", "id"),   # 2: edge type, 3: target, id: disambiguation ID
}

TOP_LEVEL_FIELDS = ("word", "lang_code", "lang", "pos")


def trim_entry(entry: dict) -> dict:
    out = {field: entry.get(field) for field in TOP_LEVEL_FIELDS}

    templates = []
    for template in entry.get("etymology_templates") or []:
        name = template.get("name")
        keep_args = TEMPLATE_ARGS.get(name)
        if keep_args is None:
            continue  # only keep entries matching a spec `name`
        args = template.get("args") or {}
        templates.append({
            "args": {k: args[k] for k in keep_args if k in args},
            "name": name,
        })
    out["etymology_templates"] = templates
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("-i", "--input", default="input/wiktextract.jsonl")
    parser.add_argument("-o", "--output", default="input/wiktextract.trimmed.jsonl")
    parser.add_argument("--limit", type=int, default=None,
                        help="stop after this many input lines (for testing)")
    parser.add_argument("--progress", type=int, default=500_000,
                        help="log progress every N lines (0 = off)")
    parser.add_argument("--log", default="logs/etylearn.log",
                        help="log file, appended to (default: logs/etylearn.log; '' disables)")
    args = parser.parse_args()

    log_file = None
    if args.log:
        log_dir = os.path.dirname(args.log)
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)
        log_file = open(args.log, "a", encoding="utf-8")

    def log(msg: str) -> None:
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        print(f"{stamp} {msg}", flush=True)
        if log_file:
            log_file.write(f"{stamp} {msg}\n")
            log_file.flush()

    started = time.time()
    written = skipped = 0
    log(f"trim_dump started: input={args.input} output={args.output} "
        f"limit={args.limit}")

    try:
        with open(args.input, "r", encoding="utf-8") as fin, \
             open(args.output, "w", encoding="utf-8", newline="\n") as fout:
            for i, line in enumerate(fin, 1):
                if args.limit is not None and i > args.limit:
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    skipped += 1
                    continue
                fout.write(json.dumps(trim_entry(entry), ensure_ascii=False,
                                      separators=(",", ":")) + "\n")
                written += 1
                if args.progress and i % args.progress == 0:
                    rate = i / (time.time() - started)
                    log(f"progress: {i:,} lines read, {written:,} written "
                        f"({rate:,.0f} lines/s)")
        log(f"trim_dump done: {written:,} lines written, "
            f"{skipped:,} malformed skipped, "
            f"{time.time() - started:.1f}s -> {args.output}")
    except Exception as exc:
        log(f"trim_dump FAILED: {exc!r}")
        raise
    finally:
        if log_file:
            log_file.close()


if __name__ == "__main__":
    sys.exit(main())
