"""Verify specs/dump-lite.schema.json.

1. Meta-schema check (Draft 2020-12) + $ref integrity.
2. Unit tests for every lite trim (form/linkage/translation/sense/root,
   English-only const, redirect exclusion).
3. Simulation: stream input/data.jsonl, transform sampled records to lite
   form (drop redirect records, drop removed root nodes, trim senses, forms,
   linkage items, translations; keep only English translations) and validate
   against the lite schema. Hunts English-translation records across the
   whole file (cap 300) to exercise the lang_code const with real data.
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
}
SENSE_KEEP = {"glosses", "form_of", "alt_of", "compound_of", "instances", "senseid"}
FORM_KEEP = {"form"}
LINKAGE_KEEP = {"word"}
TRANSLATION_KEEP = {"lang_code", "word", "sense"}
ROOT_LINKAGE_LISTS = {"coordinate_terms", "instances", "derived", "form_of", "alt_of"}
SENSE_LINKAGE_LISTS = {"form_of", "alt_of", "compound_of", "instances"}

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
    if "forms" in out:
        out["forms"] = trim_items(out["forms"], FORM_KEEP)
    for lst in ROOT_LINKAGE_LISTS:
        if lst in out:
            out[lst] = trim_items(out[lst], LINKAGE_KEEP)
    if "translations" in out:
        kept = [t for t in out["translations"] if t.get("lang") == "English"]
        out["translations"] = trim_items(kept, TRANSLATION_KEEP)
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
        ("English translation entry (lang_code const)",
         dict(base, translations=[{"lang_code": "en", "word": "w-en", "sense": "s"}]), True),
        ("non-English translation entry (must FAIL)",
         dict(base, translations=[{"lang_code": "de", "word": "w-de"}]), False),
        ("translation with removed lang field (must FAIL)",
         dict(base, translations=[{"lang_code": "en", "lang": "English"}]), False),
        ("translation missing lang_code (must FAIL)",
         dict(base, translations=[{"word": "w-en"}]), False),
        ("redirect record (must FAIL)",
         {"title": "t", "redirect": "r", "pos": "hard-redirect"}, False),
        ("entry with removed root node (must FAIL)",
         dict(base, sounds=[{"ipa": "/x/"}]), False),
        ("sense with removed subnode (must FAIL)",
         dict(base, senses=[{"glosses": ["g"], "tags": ["x"]}]), False),
        ("form item with removed subnode (must FAIL)",
         dict(base, forms=[{"form": "f", "tags": ["plural"]}]), False),
        ("linkage item with removed subfield (must FAIL)",
         dict(base, derived=[{"word": "w2", "roman": "r"}]), False),
        ("trimmed form/linkage/translation items (valid)",
         dict(base, forms=[{"form": "f"}], derived=[{"word": "w2"}],
              translations=[{"lang_code": "en", "word": "w-en"}]), True),
    ]
    for name, rec, expect_valid in tests:
        errs = list(v.iter_errors(rec))
        ok = (not errs) == expect_valid
        print(f"unit test {'PASS' if ok else 'FAIL'}: {name} "
              f"(valid={not errs}, expected={expect_valid})")
        assert ok, name

    # --- simulation on real records -----------------------------------------
    n = validated = skipped_redirect = failures = 0
    en_translation_records = 0
    en_translation_entries = 0
    fail_examples = []
    with open("input/data.jsonl", encoding="utf-8") as f:
        for line in f:
            n += 1
            rec = json.loads(line)
            is_sample = (n % stride == offset)
            hunt = en_translation_records < 300 and any(
                isinstance(t, dict) and t.get("lang") == "English"
                for t in rec.get("translations", []))
            if not is_sample and not hunt:
                continue
            lite = to_lite(rec)
            if lite is None:
                skipped_redirect += 1
                continue
            if hunt:
                en_translation_records += 1
                en_translation_entries += sum(
                    1 for t in rec.get("translations", [])
                    if isinstance(t, dict) and t.get("lang") == "English")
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
    print(f"English-translation records validated: {en_translation_records} "
          f"({en_translation_entries} English entries)")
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
