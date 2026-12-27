"""Keep only lines whose word is referenced by at least one other line.

Parses the trimmed dump (input/wiktextract.trimmed.jsonl) and decides for
each line whether it is worth keeping. A line is worth keeping iff the value
of its `word` node appears in any OTHER line of the file, in one of these
raw-text forms:

    "WORD"   a standalone quoted string (another entry's `word` node, a root
             template's target lemma, any JSON string equal to WORD)
    :WORD"   an etymon target without disambiguation ID ("lang:WORD")
    :WORD<   an etymon target with disambiguation ID ("lang:WORD<id:...>")

If the word is missing from every other line, the line is excluded — not by
deleting it, but by writing an empty line instead, so line numbers still
match between the dumps.

Three streaming passes over the input:
  1. collect every `word` value (the word index)
  2. for each line, collect the words it references in any of the 3 forms and
     count, per word, in how many lines it is referenced; a line always
     references its own word through its own "WORD" token, so a word
     referenced in exactly one line is referenced only by itself and its
     line is excluded
  3. write kept lines verbatim, excluded lines as empty lines

Notes:
- Matching is textual, exactly as specified: a word that collides with any
  other JSON string in the file (a lang_code like "en", a pos like "noun",
  a key like "word") counts as referenced, and words with several entries
  reference each other through their "word" nodes.
- Kept lines are written verbatim (line endings normalized to LF).
- The full trimmed dump needs a few GB of RAM for the word index
  (~9.2M unique words).

Usage:
    python pipeline/filter_dump.py                  # full trimmed dump
    python pipeline/filter_dump.py --limit 100000   # test on first 100k lines
    python pipeline/filter_dump.py -i in.jsonl -o out.jsonl
"""

import argparse
from datetime import datetime, timezone
import json
import os
import re
import sys
import time

TOKEN_RE = re.compile(r'"(?:[^"\\]|\\.)*"')        # a JSON string token
REF_QUOTE_RE = re.compile(r':([^"\\<>{}\[\],]+)"')  # :WORD"
REF_ANGLE_RE = re.compile(r':([^"\\<>{}\[\],]+)<')  # :WORD<
MULTI = -1  # stats sentinel: word referenced in 2 or more lines


def decode_token(raw: str):
    """Value of a raw JSON string token (quotes included), None if invalid."""
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def referenced_words(raw_line: str, words: dict) -> set:
    """Indexed words that raw_line references in any of the 3 forms."""
    refs = set()
    for match in TOKEN_RE.finditer(raw_line):
        canon = words.get(decode_token(match.group()))
        if canon is not None:
            refs.add(canon)                       # "WORD" form
    for pattern in (REF_QUOTE_RE, REF_ANGLE_RE):
        for match in pattern.finditer(raw_line):
            canon = words.get(decode_token('"' + match.group(1) + '"'))
            if canon is not None:
                refs.add(canon)                   # :WORD" / :WORD< forms
    return refs


def pass_word_index(fin, limit, log, progress):
    """Pass 1: map every word value to its canonical string object."""
    words = {}
    n = 0
    for i, line in enumerate(fin, 1):
        if limit is not None and i > limit:
            break
        n = i
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        w = entry.get("word") if isinstance(entry, dict) else None
        if isinstance(w, str):
            words.setdefault(w, w)
        if progress and i % progress == 0:
            log(f"pass 1: {i:,} lines, {len(words):,} unique words")
    return words, n


def pass_reference_counts(fin, words, limit, log, progress):
    """Pass 2: word -> first referencing line, or MULTI if 2+ lines."""
    stats = {}
    for i, line in enumerate(fin, 1):
        if limit is not None and i > limit:
            break
        for w in referenced_words(line, words):
            prev = stats.get(w)
            if prev is None:
                stats[w] = i
            elif prev != MULTI:
                stats[w] = MULTI
        if progress and i % progress == 0:
            log(f"pass 2: {i:,} lines, {len(stats):,} referenced words")
    return stats


def pass_write(fin, fout, stats, limit, log, progress):
    """Pass 3: kept lines verbatim, excluded lines as empty lines."""
    kept = blanked = malformed = noword = 0
    for i, line in enumerate(fin, 1):
        if limit is not None and i > limit:
            break
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            entry = None
        w = entry.get("word") if isinstance(entry, dict) else None
        keep = False
        if isinstance(w, str):
            v = stats.get(w)
            # MULTI: referenced in 2+ lines; otherwise the single referencing
            # line must not be this line itself.
            keep = v is not None and (v == MULTI or v != i)
        if keep:
            fout.write(line if line.endswith("\n") else line + "\n")
            kept += 1
        else:
            fout.write("\n")
            blanked += 1
            if entry is None:
                malformed += 1
            elif not isinstance(w, str):
                noword += 1
        if progress and i % progress == 0:
            log(f"pass 3: {i:,} lines, {kept:,} kept, {blanked:,} blanked")
    return kept, blanked, malformed, noword


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("-i", "--input", default="input/wiktextract.trimmed.jsonl")
    parser.add_argument("-o", "--output",
                        default="input/wiktextract.trimmed.kept.jsonl")
    parser.add_argument("--limit", type=int, default=None,
                        help="only process the first N lines (for testing)")
    parser.add_argument("--progress", type=int, default=500_000,
                        help="log progress every N lines (0 = off)")
    parser.add_argument("--log", default="logs/etygraph.log",
                        help="log file, appended to (default: logs/etygraph.log; '' disables)")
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
    log(f"filter_dump started: input={args.input} output={args.output} "
        f"limit={args.limit}")

    try:
        with open(args.input, "r", encoding="utf-8") as fin:
            words, n = pass_word_index(fin, args.limit, log, args.progress)
        log(f"pass 1 done: {n:,} lines, {len(words):,} unique words "
            f"({time.time() - started:.1f}s)")

        with open(args.input, "r", encoding="utf-8") as fin:
            stats = pass_reference_counts(fin, words, args.limit, log,
                                          args.progress)
        log(f"pass 2 done: {len(stats):,} referenced words "
            f"({time.time() - started:.1f}s)")
        del words  # stats keys share the same string objects

        with open(args.input, "r", encoding="utf-8") as fin, \
             open(args.output, "w", encoding="utf-8", newline="\n") as fout:
            kept, blanked, malformed, noword = pass_write(
                fin, fout, stats, args.limit, log, args.progress)
        log(f"filter_dump done: {kept:,} kept, {blanked:,} blanked "
            f"({malformed:,} malformed, {noword:,} without word), "
            f"{time.time() - started:.1f}s -> {args.output}")
    except Exception as exc:
        log(f"filter_dump FAILED: {exc!r}")
        raise
    finally:
        if log_file:
            log_file.close()


if __name__ == "__main__":
    sys.exit(main())
