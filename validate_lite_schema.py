"""Verify specs/dump-lite.schema.json.

1. Meta-schema check (Draft 2020-12) + $ref integrity.
2. Unit tests for every lite trim (linkage/sense/root, redirect exclusion,
   removed root nodes).
3. Simulation: stream input/data.jsonl, transform sampled records to lite
   form (drop redirect records, drop removed root nodes, trim senses and
   linkage items) and validate against the lite schema.
   Also validates the real top-level alt_of records captured earlier in
   logs/special_records.txt (rarest kept root field).

Run: python validate_lite_schema.py [stride] [offset]
"""
import json
import re
import sys

from jsonschema import Draft202012Validator

ROOT_REMOVE = {
    "original_title", "head_templates", "inflection_templates", "sounds",
    "categories", "etymology_examples", "synonyms", "antonyms", "hypernyms",
    "hyponyms", "holonyms", "meronyms", "troponyms", "related", "anagrams",
    "abbreviations", "proverbs", "info_templates", "hyphenations",
    "hyphenation", "wikipedia", "literal_meaning", "source",
    # added 2026-12-29 (user request): removed entirely
    "forms", "translations", "etymology_links", "descendants",
    "coordinate_terms", "instances", "derived",
}
SENSE_KEEP = {"glosses", "form_of", "alt_of"}
LINKAGE_KEEP = {"word"}
ROOT_LINKAGE_LISTS = {"form_of", "alt_of"}
SENSE_LINKAGE_LISTS = {"form_of", "alt_of"}

SCHEMA_PATH = "specs/dump-lite.schema.json"


def trim_items(lst, keep):
    return [{k: v for k, v in item.items() if k in keep} for item in lst]


def to_lite(rec):
    """Apply the lite-dump transformation to a raw record.
    Returns None for redirect records (excluded from the lite dump)."""
    if "title" in rec:
        return None
    out = {k: v for k, v in rec.items() if k not in ROOT_REMOVE}
    if "senses" in out:
        senses = []
        for s in out["senses"]:
            s = {k: v for k, v in s.items() if k in SENSE_KEEP}
            for lst in SENSE_LINKAGE_LISTS:
                if lst in s:
                    s[lst] = trim_items(s[lst], LINKAGE_KEEP)
            senses.append(s)
        out["senses"] = senses
    for lst in ROOT_LINKAGE_LISTS:
        if lst in out:
            out[lst] = trim_items(out[lst], LINKAGE_KEEP)
    return out


def check_refs(schema):
    defs = schema["$defs"]
    bad = []

    def walk(node, path):
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                if ref[len("#/$defs/"):] not in defs:
                    bad.append(f"{path}: dangling $ref {ref}")
            for k, v in node.items():
                walk(v, f"{path}.{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")

    walk(schema, "root")
    return bad


def main():
    stride = int(sys.argv[1]) if len(sys.argv) > 1 else 500
    offset = int(sys.argv[2]) if len(sys.argv) > 2 else 3

    with open(SCHEMA_PATH, encoding="utf-8") as f:
        schema = json.load(f)
    Draft202012Validator.check_schema(schema)
    print("meta-schema check: OK")
    bad_refs = check_refs(schema)
    print("ref integrity:", "OK" if not bad_refs else bad_refs)
    assert not bad_refs

    v = Draft202012Validator(schema)

    # --- unit tests ---------------------------------------------------------
    base = {"word": "w", "lang": "German", "lang_code": "de", "pos": "noun",
            "senses": [{"glosses": ["g"]}]}
    tests = [
        ("plain word entry", base, True),
        ("redirect record (must FAIL)",
         {"title": "t", "redirect": "r", "pos": "hard-redirect"}, False),
        ("entry with removed root node (must FAIL)",
         dict(base, sounds=[{"ipa": "/x/"}]), False),
        ("entry with removed forms[] (must FAIL)",
         dict(base, forms=[{"form": "f"}]), False),
        ("entry with removed translations[] (must FAIL)",
         dict(base, translations=[{"lang_code": "en", "word": "w-en"}]), False),
        ("entry with removed descendants[] (must FAIL)",
         dict(base, descendants=[{"lang": "x", "lang_code": "x"}]), False),
        ("entry with removed derived[] (must FAIL)",
         dict(base, derived=[{"word": "w2"}]), False),
        ("sense with removed subnode (must FAIL)",
         dict(base, senses=[{"glosses": ["g"], "tags": ["x"]}]), False),
        ("sense with removed compound_of (must FAIL)",
         dict(base, senses=[{"glosses": ["g"],
                             "compound_of": [{"word": "w2"}]}]), False),
        ("sense with removed instances (must FAIL)",
         dict(base, senses=[{"glosses": ["g"],
                             "instances": [{"word": "w2"}]}]), False),
        ("sense with removed senseid (must FAIL)",
         dict(base, senses=[{"glosses": ["g"], "senseid": ["en:Q1"]}]), False),
        ("linkage item with removed subfield (must FAIL)",
         dict(base, form_of=[{"word": "w2", "roman": "r"}]), False),
        ("trimmed sense/linkage items (valid)",
         dict(base, senses=[{"glosses": ["g"], "form_of": [{"word": "w2"}],
                             "alt_of": [{"word": "w3"}]}],
              form_of=[{"word": "w2"}], alt_of=[{"word": "w3"}]), True),
    ]
    for name, rec, expect_valid in tests:
        errs = list(v.iter_errors(rec))
        ok = (not errs) == expect_valid
        print(f"unit test {'PASS' if ok else 'FAIL'}: {name} "
              f"(valid={not errs}, expected={expect_valid})")
        assert ok, name

    # --- simulation on real records -----------------------------------------
    n = validated = skipped_redirect = failures = 0
    fail_examples = []
    with open("input/data.jsonl", encoding="utf-8") as f:
        for line in f:
            n += 1
            if n % stride != offset:
                continue
            rec = json.loads(line)
            lite = to_lite(rec)
            if lite is None:
                skipped_redirect += 1
                continue
            validated += 1
            errs = list(v.iter_errors(lite))
            if errs:
                failures += 1
                if len(fail_examples) < 10:
                    fail_examples.append(
                        f"record #{n}: " + "; ".join(
                            f"{list(e.absolute_path)} {e.validator}: {e.message[:150]}"
                            for e in errs[:3]))
        # end for
    print(f"simulation: {n} lines scanned, {validated} lite records validated "
          f"({skipped_redirect} redirect records skipped), {failures} failures")
    for ex in fail_examples:
        print("  FAIL", ex)

    # --- real top-level alt_of records (rarest kept root field) --------------
    try:
        text = open("logs/special_records.txt", encoding="utf-8").read()
        count = 0
        for m in re.finditer(r"=== alt_of record #\d+ ===\n(\{.*?\})\n\n", text, re.S):
            rec = json.loads(m.group(1))
            lite = to_lite(rec)
            errs = list(v.iter_errors(lite))
            count += 1
            print(f"alt_of record: {'OK' if not errs else 'FAIL ' + str(errs[:2])}")
        print(f"alt_of records checked: {count}")
    except FileNotFoundError:
        print("logs/special_records.txt not found; skipping alt_of check")

    assert failures == 0, "simulation failures - see above"
    print("ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
