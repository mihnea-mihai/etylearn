"""Generate specs/dump-lite.schema.json from specs/dump.schema.json.

Applies the requested lite reductions:
- redirectEntry excluded (root becomes a plain $ref to wordEntry;
  redirect records - lines with 'title' - are dropped from the lite dump)
- root nodes removed: original_title + the listed fields, plus (added
  2026-12-29, user request) forms, translations, etymology_links,
  descendants, coordinate_terms, instances, derived - removed entirely
- each senses[] entry trimmed to: glosses, form_of, alt_of
- linkage objects trimmed to only: word
- $defs that become unreachable after the trims are pruned automatically
  (form, translation, descendant, linkPair, rubyPair fall out)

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
    # added 2026-12-29 (user request): removed entirely, root level
    "forms", "translations", "etymology_links", "descendants",
    "coordinate_terms", "instances", "derived",
]

SENSE_KEEP = ["glosses", "form_of", "alt_of"]
LINKAGE_KEEP = ["word"]
# forms[] and translations[] are removed entirely (see ROOT_REMOVE), so
# FORM_KEEP / TRANSLATION_KEEP no longer exist.

ROOT_DESCRIPTION = (
    "JSON schema for one line of the LITE kaikki.org Wiktionary dump, a reduced "
    "variant of specs/dump.schema.json (which describes the full raw dump, "
    "input/data.jsonl). Differences from the full schema: "
    "(1) redirect records are excluded (no redirectEntry; dump lines with "
    "'title' are dropped); "
    "(2) these root nodes are removed: " + ", ".join(ROOT_REMOVE) + " - "
    "forms[], translations[], etymology_links[], descendants[], "
    "coordinate_terms[], instances[] and derived[] are removed entirely; "
    "(3) each senses[] entry is trimmed to only: " + ", ".join(SENSE_KEEP) + "; "
    "(4) linkage objects are trimmed to only: " + ", ".join(LINKAGE_KEEP) + ". "
    "All other root nodes are kept unchanged: word, lang, lang_code, pos, "
    "senses, etymology_text, etymology_templates, etymology_number, form_of, "
    "alt_of, redirects. "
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
        "description are removed (forms[], translations[], etymology_links[], "
        "descendants[], coordinate_terms[], instances[] and derived[] are "
        "removed entirely), senses[] entries are trimmed, and linkage "
        "objects keep only 'word'."
    )

    # --- sense: keep only the listed subnodes ------------------------------
    sense = defs["sense"]
    trim_properties(sense, SENSE_KEEP, "sense")
    sense["description"] = (
        "One word sense within senses[], LITE trim: only " +
        ", ".join(SENSE_KEEP) +
        " are kept per entry; all other sense subnodes (links, tags, "
        "categories, examples, raw_glosses, topics, qualifier, wikidata, "
        "wikipedia, attestations, senseid, and all linkage lists except "
        "form_of/alt_of (including compound_of and instances) are removed."
    )

    # (the form def is no longer touched: forms[] is removed entirely, so the
    # def becomes unreachable and is auto-pruned below)

    # --- linkage: keep only 'word' -----------------------------------------
    linkage = defs["linkage"]
    trim_properties(linkage, LINKAGE_KEEP, "linkage")
    linkage["description"] = (
        "A link to another word, LITE trim: only the 'word' subfield is kept "
        "(alt, roman, sense, english, translation, extra, qualifier, source, "
        "taxonomic, tags, raw_tags, topics, urls, ruby are removed). Used by "
        "the linkage lists kept in the lite schema (root: form_of, alt_of; "
        "sense: form_of, alt_of)."
    )

    # (the translation def is no longer touched: translations[] is removed
    # entirely, so the def becomes unreachable and is auto-pruned below)

    # --- description patches for defs whose user set changed --------------
    defs["template"]["description"] = (
        "A Wiktionary template with its arguments and expansion. In the lite "
        "schema used only by etymology_templates (head_templates, "
        "inflection_templates and info_templates are removed)."
    )
    defs["template"]["properties"]["expansion"]["description"] = (
        "The cleaned text the template expands to."
    )
    # (linkPair needs no patch: etymology_links[] is removed entirely, so the
    # def becomes unreachable and is auto-pruned below)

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
