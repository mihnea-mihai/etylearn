#!/usr/bin/env python3
"""Investigate closure table size on the lite DB.

Computes the transitive closure (both directions) and reports:
- Number of nodes and edges in the original graph
- Number of closure entries (source, target, depth) pairs
- Ratio of closure size to original edges
- Same metrics with certain edge types excluded (affix, prefix, suffix)

Usage:
    python scratchpad/closure_size.py [--db input/etym.lite.db]
"""
import argparse
import sqlite3
import sys
import os
from collections import deque

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def compute_closure(conn, exclude_rels=frozenset(), max_depth=100):
    """Compute transitive closure in both directions.

    Returns dict {(source_id, target_id): min_depth} for all reachable pairs.
    Direction is implicit: if there's an edge child→parent, then
    (child, parent) is an 'up' entry and (parent, child) is a 'down' entry.
    """
    # Build adjacency lists
    parents = {}   # child_id -> [(parent_id, rel), ...]
    children = {}  # parent_id -> [(child_id, rel), ...]
    for row in conn.execute(
            'SELECT child_source_id, parent_source_id, rel FROM edges'):
        c, p, rel = row
        if rel in exclude_rels:
            continue
        parents.setdefault(c, []).append((p, rel))
        children.setdefault(p, []).append((c, rel))

    all_nodes = set()
    for row in conn.execute('SELECT source_id FROM entries'):
        all_nodes.add(row[0])

    closure = {}  # (source, target) -> min_depth

    for start in all_nodes:
        # BFS upward (following child→parent edges)
        visited = {start: 0}
        queue = deque([(start, 0)])
        while queue:
            node, depth = queue.popleft()
            if depth >= max_depth:
                continue
            for parent, _rel in parents.get(node, []):
                if parent not in visited:
                    visited[parent] = depth + 1
                    queue.append((parent, depth + 1))
        for target, depth in visited.items():
            if target != start:
                key = (start, target)
                if key not in closure or depth < closure[key]:
                    closure[key] = depth

        # BFS downward (following parent→child edges)
        visited = {start: 0}
        queue = deque([(start, 0)])
        while queue:
            node, depth = queue.popleft()
            if depth >= max_depth:
                continue
            for child, _rel in children.get(node, []):
                if child not in visited:
                    visited[child] = depth + 1
                    queue.append((child, depth + 1))
        for target, depth in visited.items():
            if target != start:
                key = (start, target)
                if key not in closure or depth < closure[key]:
                    closure[key] = depth

    return closure, len(all_nodes), parents, children


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default='input/etym.lite.db')
    args = ap.parse_args()

    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row

    # Original stats
    n_entries = conn.execute('SELECT COUNT(*) FROM entries').fetchone()[0]
    n_edges = conn.execute('SELECT COUNT(*) FROM edges').fetchone()[0]
    print(f'=== Original graph ===')
    print(f'  Nodes (entries): {n_entries:,}')
    print(f'  Edges:           {n_edges:,}')

    # Edge type breakdown
    print(f'\n=== Edge types ===')
    for row in conn.execute(
            'SELECT rel, COUNT(*) as cnt FROM edges GROUP BY rel ORDER BY cnt DESC'):
        print(f'  {row["rel"]}: {row["cnt"]:,}')

    # Full closure
    print(f'\n=== Closure (all edge types) ===')
    closure, n_nodes, parents, children = compute_closure(conn)
    n_closure = len(closure)
    print(f'  Closure entries: {n_closure:,}')
    print(f'  Ratio to edges:  {n_closure / n_edges:.1f}x')
    print(f'  Ratio to nodes:  {n_closure / n_nodes:.1f}x')
    print(f'  Avg per node:    {n_closure / n_nodes:.1f} connections/node')

    # Depth distribution
    depth_counts = {}
    for depth in closure.values():
        depth_counts[depth] = depth_counts.get(depth, 0) + 1
    print(f'\n  Depth distribution:')
    for d in sorted(depth_counts)[:20]:
        print(f'    depth {d}: {depth_counts[d]:,}')
    if len(depth_counts) > 20:
        rest = sum(v for k, v in depth_counts.items() if k > 20)
        print(f'    depth >20: {rest:,}')

    # Closure with affix/prefix/suffix excluded
    exclude = frozenset({
        'affix', 'affix-base', 'prefix', 'prefix-base',
        'suffix', 'suffix-base', 'confix', 'confix-base',
        'surface analysis',
    })
    print(f'\n=== Closure (excluding: {", ".join(sorted(exclude))}) ===')
    n_edges_filtered = conn.execute(
        'SELECT COUNT(*) FROM edges WHERE rel NOT IN (%s)' %
        ','.join('?' * len(exclude)), list(exclude)).fetchone()[0]
    print(f'  Filtered edges:   {n_edges_filtered:,}')
    closure2, n_nodes2, _, _ = compute_closure(conn, exclude_rels=exclude)
    n_closure2 = len(closure2)
    print(f'  Closure entries:  {n_closure2:,}')
    print(f'  Ratio to edges:   {n_closure2 / n_edges_filtered:.1f}x')
    print(f'  Ratio to nodes:   {n_closure2 / n_nodes2:.1f}x')
    print(f'  Avg per node:     {n_closure2 / n_nodes2:.1f} connections/node')
    print(f'  Reduction:        {(1 - n_closure2/n_closure)*100:.1f}% smaller')

    # Depth distribution for filtered
    depth_counts2 = {}
    for depth in closure2.values():
        depth_counts2[depth] = depth_counts2.get(depth, 0) + 1
    print(f'\n  Depth distribution:')
    for d in sorted(depth_counts2)[:20]:
        print(f'    depth {d}: {depth_counts2[d]:,}')
    if len(depth_counts2) > 20:
        rest = sum(v for k, v in depth_counts2.items() if k > 20)
        print(f'    depth >20: {rest:,}')

    # Connected component analysis
    print(f'\n=== Connected components ===')
    # Build undirected adjacency for component detection
    undirected = {}
    for row in conn.execute(
            'SELECT child_source_id, parent_source_id FROM edges'):
        c, p = row
        undirected.setdefault(c, set()).add(p)
        undirected.setdefault(p, set()).add(c)

    all_nodes = {row[0] for row in conn.execute('SELECT source_id FROM entries')}
    seen = set()
    components = []
    for node in all_nodes:
        if node in seen:
            continue
        comp = set()
        queue = deque([node])
        while queue:
            n = queue.popleft()
            if n in comp:
                continue
            comp.add(n)
            seen.add(n)
            for neighbor in undirected.get(n, ()):
                if neighbor not in comp:
                    queue.append(neighbor)
        components.append(comp)

    components.sort(key=len, reverse=True)
    print(f'  Total components: {len(components):,}')
    print(f'  Largest 10 components:')
    for i, comp in enumerate(components[:10]):
        # Count edges within this component
        comp_edges = sum(
            1 for row in conn.execute(
                'SELECT child_source_id, parent_source_id FROM edges')
            if row[0] in comp and row[1] in comp)
        # Count closure entries within this component
        comp_closure = sum(
            1 for (s, t) in closure if s in comp and t in comp)
        print(f'    #{i+1}: {len(comp):,} nodes, {comp_edges:,} edges, '
              f'{comp_closure:,} closure entries '
              f'({comp_closure/max(1,comp_edges):.1f}x edges)')

    # Top nodes by closure count
    print(f'\n=== Top 10 nodes by closure connections ===')
    node_closure_counts = {}
    for (s, t) in closure:
        node_closure_counts[s] = node_closure_counts.get(s, 0) + 1
    top_nodes = sorted(node_closure_counts.items(), key=lambda x: -x[1])[:10]
    for sid, count in top_nodes:
        info = conn.execute(
            'SELECT word, lang FROM entries WHERE source_id = ?',
            (sid,)).fetchone()
        word = info['word'] if info else '?'
        lang = info['lang'] if info else '?'
        print(f'    {word} ({lang}, id={sid}): {count:,} connections')

    # Estimate for full DB
    print(f'\n=== Extrapolation to full DB ===')
    print(f'  Full DB: ~11M entries, ~4.5M edges')
    print(f'  Lite DB is a biased sample (closure of 95 trigger words)')
    print(f'  Full DB has many isolated nodes + some large components')
    print(f'')
    # The key insight: closure size depends on connected component sizes
    # In the full DB, PIE roots can have 100K+ descendants
    # A node with N connections in its component contributes ~N closure entries
    # Total closure = sum over all nodes of (component_size - 1)
    # For a component of size S: closure entries ≈ S * (S-1) (all pairs)
    # But real etymology graphs are DAGs, not complete graphs
    # So closure ≈ S * avg_depth instead
    largest_comp = len(components[0]) if components else 0
    print(f'  Largest component in lite: {largest_comp:,} nodes')
    print(f'  Largest component closure: '
          f'{sum(1 for (s,t) in closure if s in components[0] and t in components[0]):,} entries')
    print(f'')
    print(f'  For the full DB, if the largest component (PIE) has ~100K nodes:')
    print(f'    Naive all-pairs: {100_000 * 100_000:,} entries (100 GB+)')
    print(f'    Realistic (avg depth ~10): {100_000 * 10:,} entries (~2 GB)')
    print(f'')
    print(f'  Recommendation: closure table is feasible for lite/small DBs')
    print(f'  but potentially very large for the full DB. Consider:')
    print(f'    - Depth-limited closure (e.g. max depth 5-10)')
    print(f'    - Computed on-demand with recursive CTEs instead')
    print(f'    - Materialized only for frequent query roots')

    conn.close()


if __name__ == '__main__':
    main()
