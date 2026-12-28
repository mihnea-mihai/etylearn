"""Generate specs/dump-lite.schema.json from specs/dump.schema.json.

Applies the requested lite reductions:
- redirectEntry excluded (root becomes a plain $ref to wordEntry;
  redirect records - lines with 'title' - are dropped from the lite dump)
- root nodes removed: original_title + the 21 listed fields
- each senses[] entry trimmed to: glosses, form_of, alt_of, compound_of,
  instances, senseid
- form objects (forms[]) trimmed to only: form
- linkage objects trimmed to only: word
- translation objects trimmed to: lang_code, word, sense; only
  English-language entries are kept, marked via lang_code const "en"
  (required) - lang/code are removed, so lang_code carries the constraint
- $defs that become unreachable after the trims are pruned automatically

Run: python make_lite_schema.py
"""
import json

SRC = "specs/dump.schema.json"
DST = "specs/dump-lite.schema.json"

ROOT_REMOVE = [
    "original_title",
    "head_templates", "inflection_templates", "sounds", "categories",
    "etymology_examples", "synonyms", "antonyms", "hypernyms", "hyponyms",
    "holonyms", "meronyms", "troponyms", "related", "anagrams",
    "abbreviations", "proverbs", "info_templates", "hyphenations",
    "hyphenation", "wikipedia", "literal_meaning", "source",
]

SENSE_KEEP = ["glosses", "form_of", "alt_of", "compound_of", "instances", "senseid"]
FORM_KEEP = ["form"]
LINKAGE_KEEP = ["word"]
TRANSLATION_KEEP = ["lang_code", "word", "sense"]

ROOT_DESCRIPTION = (
    "JSON schema for one line of the LITE kaikki.org Wiktionary dump, a reduced "
    "variant of specs/dump.schema.json (which describes the full raw dump, "
    "input/data.jsonl). Differences from the full schema: "
    "(1) redirect records are excluded (no redirectEntry; dump lines with "
    "'title' are dropped); "
    "(2) these root nodes are removed: " + ", ".join(ROOT_REMOVE) + "; "
    "(3) each senses[] entry is trimmed to only: " + ", ".join(SENSE_KEEP) + "; "
    "(4) form objects (forms[]) are trimmed to only: " + ", ".join(FORM_KEEP) + "; "
    "(5) linkage objects are trimmed to only: " + ", ".join(LINKAGE_KEEP) + "; "
    "(6) translation objects are trimmed to: " + ", ".join(TRANSLATION_KEEP) +
    ", and translations[] keeps only English-language entries, marked via "
    "lang_code const \"en\" (required) in the translation definition. "
    "All other root nodes are kept unchanged: word, lang, lang_code, pos, "
    "senses, forms, translations, etymology_text, etymology_links, "
    "etymology_templates, etymology_number, descendants, coordinate_terms, "
    "instances, derived, form_of, alt_of, redirects. "
    "additionalProperties remains false throughout (except the open template "
    "args maps), so the schema describes the lite dump exactly."
)


def trim_properties(defn, keep, what):
    for k in list(defn["properties"]):
        if k not in keep:
            del defn["properties"][k]
    assert sorted(defn["properties"]) == sorted(keep), f"{what} trim mismatch"


def main():
    with open(SRC, encoding="utf-8") as f:
        schema = json.load(f)
    defs = schema["$defs"]

    # --- wordEntry: remove root nodes -------------------------------------
    we = defs["wordEntry"]
    for k in ROOT_REMOVE:
        assert k in we["properties"], f"root node {k!r} not found in wordEntry"
        del we["properties"][k]
    we["description"] = (
        "A word entry in the LITE dump (reduced variant of the full "
        "specs/dump.schema.json wordEntry): the root nodes listed in the root "
        "description are removed, senses[]/forms[]/linkage/translation objects "
        "are trimmed, and translations[] keeps only English-language entries."
    )
    we["properties"]["translations"]["description"] = (
        "Non-disambiguated translation entries. LITE: only English-language "
        "entries are kept and each entry is trimmed to lang_code, word, sense; "
        "entries for all other languages are removed. Enforced by the "
        "lang_code const \"en\" (required) in the translation definition."
    )

    # --- sense: keep only the listed subnodes ------------------------------
    sense = defs["sense"]
    trim_properties(sense, SENSE_KEEP, "sense")
    sense["description"] = (
        "One word sense within senses[], LITE trim: only " +
        ", ".join(SENSE_KEEP) +
        " are kept per entry; all other sense subnodes (links, tags, "
        "categories, examples, raw_glosses, topics, qualifier, wikidata, "
        "wikipedia, attestations, and all linkage lists except form_of/alt_of/"
        "compound_of/instances) are removed."
    )

    # --- form: keep only 'form' --------------------------------------------
    form = defs["form"]
    trim_properties(form, FORM_KEEP, "form")
    form["description"] = (
        "One inflected or alternative form in forms[], LITE trim: only the "
        "'form' subnode is kept; tags, raw_tags, source, roman, ipa, links, "
        "ruby and head_nr are removed."
    )

    # --- linkage: keep only 'word' -----------------------------------------
    linkage = defs["linkage"]
    trim_properties(linkage, LINKAGE_KEEP, "linkage")
    linkage["description"] = (
        "A link to another word, LITE trim: only the 'word' subfield is kept "
        "(alt, roman, sense, english, translation, extra, qualifier, source, "
        "taxonomic, tags, raw_tags, topics, urls, ruby are removed). Used by "
        "the linkage lists kept in the lite schema (root: coordinate_terms, "
        "instances, derived, form_of, alt_of; sense: form_of, alt_of, "
        "compound_of, instances)."
    )

    # --- translation: keep lang_code/word/sense, English-only via lang_code -
    tr = defs["translation"]
    trim_properties(tr, TRANSLATION_KEEP, "translation")
    tr["required"] = ["lang_code"]
    tr["properties"]["lang_code"] = {
        "const": "en",
        "description": (
            "Wiktionary language code of the translation language. LITE: const "
            "\"en\" (required) - this marks that only English-language "
            "translation entries are kept; entries for other languages do not "
            "validate against this schema."
        ),
    }
    tr["description"] = (
        "One translation entry in translations[], LITE trim: only lang_code, "
        "word and sense are kept (lang, code, roman, alt, note, english, "
        "translation, taxonomic, tags, raw_tags, topics are removed). Only "
        "English-language entries are kept, marked by lang_code const \"en\" "
        "(required)."
    )

    # --- description patches for defs whose user set changed --------------
    defs["template"]["description"] = (
        "A Wiktionary template with its arguments and expansion. In the lite "
        "schema used only by etymology_templates (head_templates, "
        "inflection_templates and info_templates are removed)."
    )
    defs["template"]["properties"]["expansion"]["description"] = (
        "The cleaned text the template expands to."
    )
    defs["linkPair"]["description"] = (
        "A [display text, target] link pair, as in etymology_links. Targets "
        "may retain language or sense anchors (e.g. \"vri#Middle_High_German\")."
    )

    # --- exclude redirectEntry ---------------------------------------------
    del defs["redirectEntry"]

    # --- prune defs that became unreachable --------------------------------
    used = set()

    def walk(node):
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                name = ref[len("#/$defs/"):]
                if name not in used:
                    used.add(name)
                    walk(defs[name])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk({"$ref": "#/$defs/wordEntry"})
    for name in sorted(defs):
        if name not in used:
            print(f"pruning unreachable def: {name}")
            del defs[name]

    # --- new root -----------------------------------------------------------
    lite = {
        "$schema": schema["$schema"],
        "$id": "dump-lite.schema.json",
        "title": "Kaikki.org Wiktionary dump entry - LITE subset (one JSONL line)",
        "description": ROOT_DESCRIPTION,
        "$ref": "#/$defs/wordEntry",
        "$defs": defs,
    }
    with open(DST, "w", encoding="utf-8") as f:
        json.dump(lite, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"wrote {DST}")
    print(f"wordEntry properties kept ({len(we['properties'])}): "
          f"{sorted(we['properties'])}")
    print(f"defs kept ({len(defs)}): {sorted(defs)}")


if __name__ == "__main__":
    main()
