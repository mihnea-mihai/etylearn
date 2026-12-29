"""Validate input/data.jsonl lines against dump.schema.json.

Usage: python validate_dump_schema.py [stride] [offset]

Validates every line where (n % stride == offset) — by default offset 7 with
stride 100, which is disjoint from the profile_dump_structure.py sample
(n % 20 == 0) — plus ALL special records (redirect records, alt_of records,
records without pos). Failures go to logs/schema_validation_failures.txt,
summary to logs/etylearn.log.
"""
import json
import logging
import sys
from collections import Counter

from jsonschema import Draft202012Validator

logging.basicConfig(
    filename="logs/etylearn.log",
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)


def main():
    stride = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    offset = int(sys.argv[2]) if len(sys.argv) > 2 else 7

    with open("dump.schema.json", encoding="utf-8") as f:
        schema = json.load(f)
    validator = Draft202012Validator(schema)

    n = 0
    validated = 0
    failures = 0
    special_validated = 0
    fail_kinds = Counter()
    with open("input/data.jsonl", encoding="utf-8") as f, \
         open("logs/schema_validation_failures.txt", "w", encoding="utf-8") as fail_file:
        for line in f:
            n += 1
            rec = json.loads(line)
            special = ("title" in rec) or ("alt_of" in rec) or ("pos" not in rec)
            if n % stride != offset and not special:
                continue
            validated += 1
            if special:
                special_validated += 1
            errs = list(validator.iter_errors(rec))
            if errs:
                failures += 1
                fail_file.write(f"FAIL #{n} keys={sorted(rec.keys())}\n")
                if failures <= 25:
                    for e in errs[:6]:
                        fail_file.write(f"  path={list(e.absolute_path)} validator={e.validator}: {e.message[:300]}\n")
                    fail_file.write("\n")
                fail_file.flush()
                for e in errs:
                    fail_kinds[e.validator] += 1
            if n % 1000000 == 0:
                logging.info("validate: %d lines scanned, %d validated, %d failures",
                             n, validated, failures)

    logging.info("validate DONE: %d lines scanned, %d validated (%d special), "
                 "%d failures (%.4f%%), error kinds: %s",
                 n, validated, special_validated, failures,
                 100.0 * failures / max(validated, 1), dict(fail_kinds))
    print(f"DONE scanned={n} validated={validated} special={special_validated} "
          f"failures={failures} kinds={dict(fail_kinds)}")


if __name__ == "__main__":
    main()
