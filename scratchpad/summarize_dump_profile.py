"""Summarize logs/dump_profile.json (from profile_dump_structure.py) into a
human-readable outline: logs/dump_profile_summary.txt.

Usage: python summarize_dump_profile.py [profile.json] [summary.txt]
"""
import json
import sys

RARE = 0.001  # presence fraction below which keys are listed compactly


def fmt_types(types):
    return "/".join(f"{t}:{c}" for t, c in sorted(types.items(), key=lambda x: -x[1]))


def summarize_node(node, label, lines, depth):
    indent = "  " * depth
    lines.append(f"{indent}{label} [{fmt_types(node['types'])}] count={node['count']}")
    for ex in node.get("examples", []):
        lines.append(f"{indent}  e.g. {ex}")
    if node["dicts"]:
        lines.append(f"{indent}  ({node['dicts']} dicts)")
        common, rare = [], []
        for k, kn in sorted(node["keys"].items(), key=lambda x: -x[1]["count"]):
            frac = kn["count"] / node["dicts"]
            (rare if frac < RARE else common).append((k, kn, frac))
        for k, kn, frac in common:
            lines.append(f"{indent}  key {k!r} present {frac * 100:.2f}%")
            summarize_node(kn, "", lines, depth + 2)
        if rare:
            lines.append(f"{indent}  rare keys (<0.1%): " + ", ".join(
                f"{k!r}({frac * 100:.3f}%)" for k, kn, frac in rare))
    if node["item"] is not None:
        summarize_node(node["item"], "[] item:", lines, depth + 1)


def main():
    profile_path = sys.argv[1] if len(sys.argv) > 1 else "logs/dump_profile.json"
    out_path = sys.argv[2] if len(sys.argv) > 2 else "logs/dump_profile_summary.txt"
    with open(profile_path, encoding="utf-8") as f:
        p = json.load(f)

    lines = []
    lines.append(f"file: {p['path']}")
    lines.append(f"records: {p['records']}, deep-walked: {p['deep_records']} "
                 f"(stride {p['stride']}), bad lines: {p['bad_lines']}, "
                 f"non-dict: {p['non_dict_records']}")
    lines.append("")
    lines.append("== TOP LEVEL (exact, all records) ==")
    n = p["records"]
    for k, c in sorted(p["top_keys"].items(), key=lambda x: -x[1]):
        types = fmt_types(p["top_types"].get(k, {}))
        lines.append(f"  {k!r}: present {c}/{n} ({c / n * 100:.2f}%)  [{types}]")
    lines.append("")
    lines.append("== DEEP STRUCTURE (sampled records) ==")
    deep = p["deep"]
    for k, kn in sorted(deep["keys"].items(), key=lambda x: -x[1]["count"]):
        frac = kn["count"] / deep["dicts"] if deep["dicts"] else 0
        lines.append(f"{k!r} present in {frac * 100:.1f}% of sampled records")
        summarize_node(kn, "", lines, 1)

    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"wrote {out_path}: {len(lines)} lines")


if __name__ == "__main__":
    main()
