"""Structural sanity check for raw Mermaid or Markdown/Mermaid files."""
import re
import sys

def check(path):
    problems = []
    with open(path, encoding='utf-8') as f:
        text = f.read()
    if path.lower().endswith('.md'):
        blocks = re.findall(
            r'^```mermaid[ \t]*\r?\n(.*?)^```[ \t]*\r?$', text,
            flags=re.DOTALL | re.IGNORECASE | re.MULTILINE)
        if len(blocks) != 1:
            print(f'{path}: expected exactly one mermaid fence, '
                  f'found {len(blocks)}')
            return False
        text = blocks[0]
    lines = text.splitlines()
    if not lines or lines[0].strip() not in ('flowchart BT', 'flowchart TD', 'flowchart LR', 'flowchart RL'):
        problems.append(f'{path}: bad/missing flowchart header: {lines[0] if lines else "EMPTY"}')
    ids = set()
    node_id_pattern = r'[A-Za-z0-9_]+'
    edge_re = re.compile(r'^\s*(' + node_id_pattern + r') -->\|([^|]*)\| (' + node_id_pattern + r')\s*$')
    node_re = re.compile(r'^\s*(' + node_id_pattern + r')\["(.*)"\]\s*$')
    click_re = re.compile(r'^\s*click ' + node_id_pattern + r' ".*"\s*$')
    for i, l in enumerate(lines[1:], 2):
        s = l.strip()
        if not s:
            continue
        if s.startswith('classDef ') or s.startswith('class '):
            continue
        if click_re.match(l):
            continue
        m = node_re.match(l)
        if m:
            ids.add(m.group(1))
            if m.group(2).count('"') != 0:
                problems.append(f'{path}:{i}: unescaped quote in label')
            continue
        m = edge_re.match(l)
        if m:
            if m.group(1) not in ids or m.group(3) not in ids:
                problems.append(f'{path}:{i}: edge references unknown node: {l.strip()}')
            continue
        problems.append(f'{path}:{i}: unrecognized line: {l.strip()[:80]}')
    # every node except a root should be referenced by >=1 edge.  Roots
    # (nodes with no incoming edges - the query word's etymology variants)
    # may legitimately have no edges at all when their etymology section
    # has no parsed ancestry (single-node graphs, or one section of a
    # multi-section word like ro 'cer').  NOTE: an isolated node always
    # has no incoming edges, so this exemption covers every isolated node;
    # the check cannot distinguish an ancestry-less root variant from a
    # generator bug that dropped a node's edges.
    referenced = set()
    has_incoming = set()
    n_edges = 0
    for l in lines:
        m = edge_re.match(l)
        if m:
            n_edges += 1
            referenced.add(m.group(1)); referenced.add(m.group(3))
            has_incoming.add(m.group(3))
    roots = ids - has_incoming
    orphans = ids - referenced - roots
    if orphans:
        problems.append(f'{path}: orphan nodes (no edges): {sorted(orphans)}')
    print(f'{path}: {len(ids)} nodes, '
          f'{n_edges} edges, '
          f'{"OK" if not problems else "PROBLEMS"}')
    for p in problems:
        print('  ', p)
    return not problems

# evaluate every file (no short-circuit) so all problems are reported
results = [check(p) for p in sys.argv[1:]]
ok = all(results)
sys.exit(0 if ok else 1)
