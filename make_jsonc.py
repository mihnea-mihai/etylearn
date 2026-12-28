"""Generate friendly JSONC sketches of the dump schemas.

For each specs/*.schema.json, writes a same-named .jsonc file where:
- every node appears as a key with an empty-string placeholder value
  (const values are shown as their actual constant, e.g. "en")
- each line carries a // comment with the node's description
  (required nodes are marked "(required)")
- arrays contain a single example item: one object with its nodes and
  descriptions for object items, one pair for pair items (linkPair /
  rubyPair / offsetPair), one empty string for string items
- recursive structures (descendant) are shown with a recursion note
- the full schema's redirectEntry is sketched as a commented block at the
  bottom (the root object shows the word-entry shape)

The generated JSONC is verified by stripping comments and parsing the
result, then comparing the skeleton against the schema node by node.

Run: python make_jsonc.py
"""
import json

SCHEMAS = ["specs/dump.schema.json", "specs/dump-lite.schema.json"]


def clean(text):
    return " ".join(str(text).split())


def wrap_comment(text, prefix="// ", width=110):
    words = clean(text).split()
    lines, cur = [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width and cur:
            lines.append(prefix + cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(prefix + cur)
    return lines


def render_prop(name, prop, defs, indent, stack, required, comma):
    """Render one property; returns list of lines. `comma` is placed before
    the // comment on single-line renders, and on the last line of
    multi-line renders."""
    pad = "  " * indent
    if "$ref" in prop:
        target = defs[prop["$ref"].split("/")[-1]]
        merged = dict(target)
        merged.update({k: v for k, v in prop.items() if k != "$ref"})
        prop = merged
    desc = clean(prop.get("description", ""))
    req = " (required)" if required else ""
    comment = f" // {desc}{req}" if (desc or req) else ""
    key = f'{pad}"{name}": '

    if "const" in prop:
        val = json.dumps(prop["const"], ensure_ascii=False)
        return [f"{key}{val}{comma}{comment}"]

    t = prop.get("type")
    if t == "object" and "properties" not in prop:
        # open string map (template args)
        return [f'{key}{{ "1": "", "t": "" }}{comma}{comment}'
                f' // open map: argument name -> string value']
    if t == "object":
        lines = [f"{key}{{{comment}"]
        lines.extend(render_body(prop, defs, indent + 1, stack))
        lines.append(f"{pad}}}{comma}")
        return lines
    if t == "array":
        items = prop.get("items", {})
        if "$ref" in items:
            ref_name = items["$ref"].split("/")[-1]
            target = defs[ref_name]
            if target.get("type") == "array" and "prefixItems" in target:
                pair = "[" + ", ".join('""' for _ in target["prefixItems"]) + "]"
                return [f"{key}[ {pair} ]{comma}{comment}"]
            if ref_name in stack:
                return [f"{key}[ {{}} ]{comma}{comment}"
                        f" // recursive: same node structure as this object"]
            lines = [f"{key}[{comment}"]
            lines.append(f"{pad}  {{")
            lines.extend(render_body(target, defs, indent + 2, stack + [ref_name]))
            lines.append(f"{pad}  }}")
            lines.append(f"{pad}]{comma}")
            return lines
        return [f'{key}[""]{comma}{comment}']
    # string / integer / number / boolean leaf: empty-string placeholder
    return [f'{key}""{comma}{comment}']


def render_body(defn, defs, indent, stack):
    props = defn.get("properties", {})
    req = set(defn.get("required", []))
    lines = []
    names = list(props)
    for i, name in enumerate(names):
        comma = "," if i < len(names) - 1 else ""
        lines.extend(render_prop(name, props[name], defs, indent, stack,
                                 name in req, comma))
    return lines


def render_root_object(defn, defs, stack):
    lines = ["{"]
    lines.extend(render_body(defn, defs, 1, stack))
    lines.append("}")
    return lines


def make_jsonc(schema_path):
    with open(schema_path, encoding="utf-8") as f:
        schema = json.load(f)
    defs = schema["$defs"]
    out_path = schema_path.replace(".json", ".jsonc")
    name = schema_path.split("/")[-1].replace(".json", "")

    lines = []
    lines.append(f"// {out_path.split('/')[-1]} - friendly sketch of {schema_path}")
    lines.extend(wrap_comment(schema.get("description", "")))
    lines.append("// Conventions: leaf values are empty-string placeholders")
    lines.append("// (const values are shown as-is); // comments carry each")
    lines.append("// node's description; (required) marks required nodes; arrays")
    lines.append("// show a single example item; objects are closed")
    lines.append("// (additionalProperties: false) except template args maps.")
    lines.append("")

    if "oneOf" in schema:
        branches = [b["$ref"].split("/")[-1] for b in schema["oneOf"]]
        main, extra = branches[0], branches[1:]
        lines.append(f"// Root shape shown below: {main}.")
        lines.append("// Alternative root shape(s) sketched at the bottom.")
        lines.append("")
        lines.extend(render_root_object(defs[main], defs, [main]))
        for b in extra:
            lines.append("")
            lines.append(f"// --- alternative root shape: {b} ---")
            for bl in render_root_object(defs[b], defs, [b]):
                lines.append("// " + bl if bl.strip() else "//")
    else:
        ref_name = schema["$ref"].split("/")[-1]
        lines.extend(render_root_object(defs[ref_name], defs, [ref_name]))

    text = "\n".join(lines) + "\n"
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"wrote {out_path} ({len(lines)} lines)")
    return out_path, schema, text


def strip_comments(text):
    out = []
    for line in text.split("\n"):
        idx = line.find("//")
        out.append(line[:idx] if idx >= 0 else line)
    return "\n".join(out)


def verify_skeleton(schema, skeleton, path="root"):
    """Compare the parsed JSONC skeleton against the schema, node by node."""
    defs = schema["$defs"]
    problems = []

    def check(defn, node, path, stack):
        if "$ref" in defn:
            ref_name = defn["$ref"].split("/")[-1]
            if ref_name in stack:
                if node != {} and node != [{}]:
                    problems.append(f"{path}: recursive node not empty: {node!r}")
                return
            check(defs[ref_name], node, path, stack + [ref_name])
            return
        t = defn.get("type")
        if "const" in defn:
            if node != defn["const"]:
                problems.append(f"{path}: const {defn['const']!r} != {node!r}")
            return
        if t == "object" and "properties" not in defn:
            return  # open map
        if t == "object":
            if not isinstance(node, dict):
                problems.append(f"{path}: expected object, got {type(node).__name__}")
                return
            props = defn.get("properties", {})
            for k in props:
                if k not in node:
                    problems.append(f"{path}: missing key {k!r}")
                    continue
                check(props[k], node[k], f"{path}.{k}", stack)
            for k in node:
                if k not in props:
                    problems.append(f"{path}: extra key {k!r}")
            return
        if t == "array":
            items = defn.get("items", {})
            if not isinstance(node, list) or len(node) != 1:
                problems.append(f"{path}: expected single-item list, got {node!r}")
                return
            if "$ref" in items:
                ref_name = items["$ref"].split("/")[-1]
                target = defs[ref_name]
                if target.get("type") == "array" and "prefixItems" in target:
                    if not isinstance(node[0], list) or \
                       len(node[0]) != len(target["prefixItems"]):
                        problems.append(f"{path}: bad pair {node[0]!r}")
                    return
                if ref_name in stack:
                    if node[0] != {}:
                        problems.append(
                            f"{path}: recursive item not empty object: {node[0]!r}")
                    return
                check(target, node[0], f"{path}[]", stack + [ref_name])
                return
            if node[0] != "":
                problems.append(f"{path}: string item not empty: {node[0]!r}")
            return
        # leaf
        if node != "":
            problems.append(f"{path}: leaf not empty string: {node!r}")

    # root
    if "oneOf" in schema:
        main = schema["oneOf"][0]["$ref"].split("/")[-1]
        check({"$ref": f"#/$defs/{main}"}, skeleton, path, [])
    else:
        check({"$ref": schema["$ref"]}, skeleton, path, [])
    return problems


def main():
    for schema_path in SCHEMAS:
        out_path, schema, text = make_jsonc(schema_path)
        skeleton = json.loads(strip_comments(text))
        problems = verify_skeleton(schema, skeleton)
        if problems:
            print(f"VERIFY FAILED for {out_path}:")
            for p in problems[:20]:
                print("  -", p)
            raise SystemExit(1)
        print(f"verified {out_path}: skeleton matches schema node by node")


if __name__ == "__main__":
    main()
