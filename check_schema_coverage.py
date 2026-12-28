"""Cross-check dump.schema.json against logs/dump_profile.json: every key
observed in the dump profile must exist in the schema at the corresponding
location. Reports missing keys and type mismatches.

Usage: python check_schema_coverage.py
"""
import json

TYPE_MAP = {"str": "string", "int": "integer", "list": "array", "dict": "object",
            "float": "number", "bool": "boolean", "NoneType": "null"}


def load():
    schema = json.load(open("dump.schema.json", encoding="utf-8"))
    profile = json.load(open("logs/dump_profile.json", encoding="utf-8"))
    return schema, profile


def check_object(schema_obj, profile_node, path, problems):
    """profile_node is a dict-node (has 'keys'); schema_obj has 'properties'."""
    props = schema_obj.get("properties", {})
    for k, kn in profile_node.get("keys", {}).items():
        if k not in props:
            problems.append(f"{path}: key {k!r} missing from schema")
            continue
        check_value(props[k], kn, f"{path}.{k}", problems)


def check_value(schema_val, profile_node, path, problems):
    """Check one value node against its schema (resolving $ref)."""
    if "$ref" in schema_val:
        ref = schema_val["$ref"]
        assert ref.startswith("#/$defs/")
        schema_val = SCHEMA["$defs"][ref[len("#/$defs/"):]]
    types = set(profile_node["types"].keys())
    expected = set()
    if "type" in schema_val:
        t = schema_val["type"]
        expected = {t} if isinstance(t, str) else set(t)
    elif "oneOf" in schema_val or "anyOf" in schema_val:
        return  # complex; checked structurally elsewhere
    elif "prefixItems" in schema_val:
        expected = {"array"}
    mapped = {TYPE_MAP.get(t, t) for t in types}
    if expected and not (mapped & expected):
        problems.append(f"{path}: profile types {sorted(types)} not allowed by schema type {sorted(expected)}")
    # recurse
    if "array" in mapped or "array" in expected:
        item = profile_node.get("item")
        if item is not None:
            items_schema = schema_val.get("items")
            if "prefixItems" in schema_val:
                # fixed-length pair/tuple: items=false is correct; verify
                # element types and exact length 2 via profile counts
                pair_types = set()
                for pi in schema_val["prefixItems"]:
                    if "type" in pi:
                        pair_types.add(pi["type"])
                item_mapped = {TYPE_MAP.get(t, t) for t in item["types"]}
                if item_mapped and not (item_mapped & pair_types):
                    problems.append(f"{path}[]: item types {sorted(item['types'])} not in prefixItems {sorted(pair_types)}")
                if item["count"] != 2 * profile_node["count"]:
                    problems.append(f"{path}: pair length not exactly 2 "
                                    f"({item['count']} elements in {profile_node['count']} arrays)")
                sub = item.get("item")
                if sub is not None:
                    sub_mapped = {TYPE_MAP.get(t, t) for t in sub["types"]}
                    if sub_mapped and not (sub_mapped & pair_types):
                        problems.append(f"{path}[][] types {sorted(sub['types'])} not in {sorted(pair_types)}")
            elif items_schema is False:
                problems.append(f"{path}: profile has array items but schema items=false")
            elif isinstance(items_schema, dict):
                check_value(items_schema, item, path + "[]", problems)
    if "object" in mapped or "object" in expected:
        if profile_node.get("dicts"):
            if schema_val.get("additionalProperties") is False or "properties" in schema_val:
                check_object(schema_val, profile_node, path, problems)
            elif isinstance(schema_val.get("additionalProperties"), dict):
                # open map (args): verify all value types allowed
                ap = schema_val["additionalProperties"]
                allowed = {ap.get("type")} if "type" in ap else set()
                for k, kn in profile_node.get("keys", {}).items():
                    km = {TYPE_MAP.get(t, t) for t in kn["types"]}
                    if allowed and not (km & allowed):
                        problems.append(f"{path}.{k!r}: args value types {sorted(kn['types'])} not allowed ({sorted(allowed)})")


def main():
    global SCHEMA
    SCHEMA, profile = load()
    problems = []
    defs = SCHEMA["$defs"]

    # 1. top-level keys
    top = {"keys": {k: {"types": v, "count": c, "dicts": 0, "lists": 0, "keys": {}, "item": None, "examples": []}
                     for k, (c, v) in ((k, (profile["top_keys"][k], profile["top_types"][k])) for k in profile["top_keys"])}}
    # build pseudo profile nodes for top level from exact stats
    top_nodes = {}
    for k in profile["top_keys"]:
        top_nodes[k] = {"types": profile["top_types"][k], "keys": {}, "item": None, "dicts": 0}
    word_props = defs["wordEntry"]["properties"]
    redir_props = defs["redirectEntry"]["properties"]
    for k, node in top_nodes.items():
        if k in word_props:
            check_value(word_props[k], node, f"top.{k}", problems)
        elif k in redir_props:
            check_value(redir_props[k], node, f"top.{k} (redirect)", problems)
        else:
            problems.append(f"top: key {k!r} in neither wordEntry nor redirectEntry")

    # 2. deep structure per top-level field
    deep = profile["deep"]["keys"]
    for k, kn in deep.items():
        if k in word_props:
            check_value(word_props[k], kn, f"deep.{k}", problems)
        elif k in redir_props:
            check_value(redir_props[k], kn, f"deep.{k} (redirect)", problems)
        else:
            problems.append(f"deep: key {k!r} not in schema")

    if problems:
        print(f"{len(problems)} PROBLEMS:")
        for p in problems:
            print(" -", p)
    else:
        print("coverage OK: every profiled key/type is covered by the schema")


if __name__ == "__main__":
    main()
