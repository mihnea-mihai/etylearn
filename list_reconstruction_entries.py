# -*- coding: utf-8 -*-
"""List all dump entries for one reconstruction page (default: ine-pro/-éh₂).

Streams the kaikki dump once with a fast byte prefilter, keeps only lines whose
word+lang_code match the requested page, writes the raw matching lines plus a
human-readable summary, and logs status to logs/etylearn.log.

Usage:
    python list_reconstruction_entries.py [--dump D:/etylearn/input/data.jsonl]
        [--lang ine-pro] [--word "-éh₂"] [--outdir logs]
"""
import argparse
import datetime
import io
import json
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")


def make_logger(log_path):
    def log(msg):
        stamp = datetime.datetime.now().isoformat(timespec="seconds")
        line = f"{stamp} [list_reconstruction_entries] {msg}"
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        print(line, flush=True)
    return log


def entry_matches(obj, lang, word):
    """Return whether a decoded dump line matches the requested page."""
    return (obj.get("lang_code") == lang
            and obj.get("word") in (word, word.lstrip("*-")))


def summarize(obj):
    """Human-readable summary of one dump entry (all top-level fields)."""
    out = []
    out.append(f"word: {obj.get('word')!r}  lang: {obj.get('lang')!r} ({obj.get('lang_code')})  pos: {obj.get('pos')!r}")
    for key in ("etymology_number", "etymology_text"):
        if obj.get(key):
            out.append(f"{key}: {obj[key]}")
    templates = obj.get("etymology_templates") or []
    out.append(f"etymology_templates ({len(templates)}):")
    for t in templates:
        out.append(f"  - {t.get('name')}: args={json.dumps(t.get('args'), ensure_ascii=False)}")
        if t.get("expansion"):
            out.append(f"    expansion: {t['expansion'][:400]}")
    links = obj.get("etymology_links") or []
    if links:
        out.append(f"etymology_links ({len(links)}): {json.dumps(links, ensure_ascii=False)[:600]}")
    senses = obj.get("senses") or []
    out.append(f"senses ({len(senses)}):")
    for s in senses[:60]:
        glosses = s.get("glosses") or []
        tags = s.get("tags") or []
        out.append(f"  - glosses={glosses} tags={tags}")
    if len(senses) > 60:
        out.append(f"  ... {len(senses) - 60} more senses")
    known = {"word", "lang", "lang_code", "pos", "etymology_number", "etymology_text",
             "etymology_templates", "etymology_links", "senses"}
    extra = [k for k in obj if k not in known]
    if extra:
        out.append(f"other top-level keys: {extra}")
        for k in extra:
            v = json.dumps(obj[k], ensure_ascii=False)
            out.append(f"  {k}: {v[:300]}")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", default="D:/etylearn/input/data.jsonl")
    ap.add_argument("--lang", default="ine-pro")
    ap.add_argument("--word", default="-éh₂")
    ap.add_argument("--outdir", default="logs")
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    log = make_logger(os.path.join(args.outdir, "etylearn.log"))
    log(f"scanning {args.dump} for lang={args.lang!r} word={args.word!r}")

    # byte prefilter patterns: the word field is the first field of each line
    patterns = [f'"word": "{args.word}"'.encode("utf-8")]
    if args.word.startswith("-"):
        patterns.append(f'"word": "{args.word[1:]}"'.encode("utf-8"))
    if args.word.startswith("*"):
        patterns.append(f'"word": "{args.word[1:]}"'.encode("utf-8"))

    raw_out = os.path.join(args.outdir, "eh2_page_entries.jsonl")
    matches = []
    n_lines = 0
    chunk = 64 * 1024 * 1024
    with open(args.dump, "rb") as fin, open(raw_out, "wb") as fraw:
        tail = b""
        while True:
            block = fin.read(chunk)
            if not block:
                break
            data = tail + block
            lines = data.split(b"\n")
            tail = lines.pop()  # last partial line
            for line in lines:
                n_lines += 1
                if any(p in line for p in patterns):
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    if entry_matches(obj, args.lang, args.word):
                        matches.append(obj)
                        fraw.write(line + b"\n")
            if n_lines % 2_000_000 < 60_000:
                log(f"  ... {n_lines:,} lines scanned, {len(matches)} matches so far")
        if tail:
            n_lines += 1
            if any(p in tail for p in patterns):
                try:
                    obj = json.loads(tail)
                    if entry_matches(obj, args.lang, args.word):
                        matches.append(obj)
                        fraw.write(tail + b"\n")
                except Exception:
                    pass

    log(f"done: {n_lines:,} lines scanned, {len(matches)} matching entries "
        f"(raw lines in {raw_out})")

    summary_path = os.path.join(args.outdir, "eh2_page_entries.txt")
    with open(summary_path, "w", encoding="utf-8") as f:
        f.write(f"# Entries for Reconstruction page: lang={args.lang} word={args.word!r}\n")
        f.write(f"# {len(matches)} entries found in {args.dump}\n\n")
        for i, obj in enumerate(matches, 1):
            f.write(f"===== entry {i} =====\n")
            f.write(summarize(obj) + "\n\n")
    log(f"summary written to {summary_path}")
    for i, obj in enumerate(matches, 1):
        log(f"entry {i}: word={obj.get('word')!r} pos={obj.get('pos')!r} "
            f"keys={sorted(obj.keys())}")


if __name__ == "__main__":
    main()
