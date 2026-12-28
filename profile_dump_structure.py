"""Profile the nested structure of a kaikki.org JSONL dump.

Usage: python profile_dump_structure.py [path] [stride] [out.json]

Single pass over the dump:
- every record: exact top-level key presence counts and value types
- every STRIDE-th record: full recursive walk (depth-capped), recording per
  path the value types, dict keys with presence counts, list item structure,
  and a few truncated scalar examples.

Writes the profile tree as JSON to `out` and progress to logs/etylearn.log.
"""
import json
import logging
import sys
import time
from collections import Counter

logging.basicConfig(
    filename="logs/etylearn.log",
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)

MAX_DEPTH = 12
MAX_EXAMPLES = 2
EXAMPLE_LEN = 100


def new_node():
    return {"count": 0, "types": Counter(), "dicts": 0, "lists": 0,
            "keys": {}, "item": None, "examples": []}


def walk(value, node, depth):
    node["count"] += 1
    node["types"][type(value).__name__] += 1
    if not isinstance(value, (dict, list)) and len(node["examples"]) < MAX_EXAMPLES:
        s = repr(value)
        if len(s) > EXAMPLE_LEN:
            s = s[:EXAMPLE_LEN] + "..."
        node["examples"].append(s)
    if depth <= 0:
        return
    if isinstance(value, dict):
        node["dicts"] += 1
        for k, v in value.items():
            kn = node["keys"].get(k)
            if kn is None:
                kn = node["keys"][k] = new_node()
            walk(v, kn, depth - 1)
    elif isinstance(value, list):
        node["lists"] += 1
        if node["item"] is None:
            node["item"] = new_node()
        item = node["item"]
        for v in value:
            walk(v, item, depth - 1)


def node_to_json(node):
    return {
        "count": node["count"],
        "types": dict(node["types"]),
        "dicts": node["dicts"],
        "lists": node["lists"],
        "keys": {k: node_to_json(v) for k, v in node["keys"].items()},
        "item": node_to_json(node["item"]) if node["item"] is not None else None,
        "examples": node["examples"],
    }


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "input/data.jsonl"
    stride = int(sys.argv[2]) if len(sys.argv) > 2 else 50
    out = sys.argv[3] if len(sys.argv) > 3 else "logs/dump_profile.json"

    top_keys = Counter()
    top_types = {}
    non_dict = 0
    bad_lines = 0
    n = 0
    n_deep = 0
    deep = new_node()
    t0 = time.time()

    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                bad_lines += 1
                continue
            n += 1
            if not isinstance(rec, dict):
                non_dict += 1
                continue
            for k, v in rec.items():
                top_keys[k] += 1
                top_types.setdefault(k, Counter())[type(v).__name__] += 1
            if n % stride == 0:
                n_deep += 1
                deep["dicts"] += 1
                for k, v in rec.items():
                    kn = deep["keys"].get(k)
                    if kn is None:
                        kn = deep["keys"][k] = new_node()
                    walk(v, kn, MAX_DEPTH)
            if n % 500000 == 0:
                logging.info("profile %s: %d records, %d deep, %.1fs",
                             path, n, n_deep, time.time() - t0)

    profile = {
        "path": path,
        "stride": stride,
        "records": n,
        "deep_records": n_deep,
        "bad_lines": bad_lines,
        "non_dict_records": non_dict,
        "top_keys": dict(top_keys),
        "top_types": {k: dict(v) for k, v in top_types.items()},
        "deep": node_to_json(deep),
    }
    with open(out, "w", encoding="utf-8") as f:
        json.dump(profile, f, ensure_ascii=False, indent=1)
    logging.info("profile %s done: %d records, %d deep-walked, %d bad lines, "
                 "written to %s (%.1fs)",
                 path, n, n_deep, bad_lines, out, time.time() - t0)


if __name__ == "__main__":
    main()
