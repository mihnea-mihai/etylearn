#!/usr/bin/env python3
"""Export every lite example graph with source etymology text for review."""

import argparse
import json
import logging
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import etylearn
import logsetup
import make_lite

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def clean_text(value):
    return ' '.join((value or '').split())


def load_dump(path):
    objects = {}
    with open(path, 'rb') as handle:
        for line_no, line in enumerate(handle, 1):
            try:
                objects[line_no] = json.loads(line)
            except Exception:
                continue
    return objects


def node_record(conn, objects, source_id):
    row = conn.execute(
        'SELECT source_id, line_no, lang, word, pos, etym_id, gloss '
        'FROM entries WHERE source_id = ?', (source_id,)).fetchone()
    if row is None:
        return None
    obj = objects.get(row['line_no'], {})
    templates = [
        {'name': template.get('name', ''), 'args': template.get('args', {})}
        for template in obj.get('etymology_templates') or []
        if isinstance(template, dict)
    ]
    return {
        'source_id': row['source_id'],
        'lang': row['lang'],
        'word': row['word'],
        'pos': row['pos'] or '',
        'etym_id': row['etym_id'] or '',
        'gloss': row['gloss'] or '',
        'etymology_text': obj.get('etymology_text') or '',
        'templates': templates,
        'form_of': obj.get('form_of') or [
            form for sense in obj.get('senses') or []
            if isinstance(sense, dict) for form in sense.get('form_of') or []
        ],
    }


def label(node):
    return '%s:%s [%s]' % (node['lang'], node['word'], node['pos'] or '?')


def audit(trigger, conn, objects, langs):
    word = trigger['word']
    lang_arg = trigger['lang']
    result = {
        'word': word,
        'lang_arg': lang_arg,
        'render': trigger.get('render', True),
        'reason': trigger.get('reason', ''),
        'example': None,
        'error': None,
        'nodes': [],
        'edges': [],
    }
    try:
        code = etylearn.resolve_lang(conn, langs, lang_arg)
        normalized, _ = etylearn.norm_node_word(
            etylearn.clean_term(word) or word.strip())
        entry_word = etylearn.resolve_entry_word(conn, code, normalized)
        if entry_word is None:
            result['error'] = 'root word not found'
            return result
        source_id = etylearn.find_first_entry_source_id(conn, code, entry_word)
        if source_id is None:
            result['error'] = 'root source_id not found'
            return result
        order, edges = etylearn.bfs_ancestry(
            conn, source_id, make_lite.EXAMPLE_DEPTH, make_lite.EXAMPLE_MAX_NODES)
        raw_edge_count = len(edges)
        if edges:
            edges = etylearn.transitive_reduction(order, edges)
        nodes = {sid: node_record(conn, objects, sid) for sid in order}
        result['code'] = code
        result['root_source_id'] = source_id
        result['example'] = '%s_%s.md' % (make_lite.sanitize_filename(word), code)
        result['raw_edge_count'] = raw_edge_count
        result['nodes'] = [nodes[sid] for sid in order if nodes[sid] is not None]
        result['edges'] = [
            {'parent': parent, 'child': child, 'rel': rel}
            for parent, child, rel in edges
        ]
    except Exception as exc:
        result['error'] = '%s: %s' % (type(exc).__name__, exc)
    return result


def render_markdown(results):
    lines = [
        '# Example graph audit raw report',
        '',
        'Generated from input/etym.lite.db and input/data.lite.jsonl.',
        'Edges are written child -[rel]-> parent (ancestry direction).',
        '',
    ]
    for index, result in enumerate(results, 1):
        lines.append('## %d. %s (%s)' % (index, result['word'], result['lang_arg']))
        lines.append('')
        if result['example']:
            lines.append('Example: `%s`; root source_id: %s; raw/reduced edges: %s/%d' % (
                result['example'], result.get('root_source_id'),
                result.get('raw_edge_count'), len(result['edges'])))
        if result['error']:
            lines.append('ERROR: ' + result['error'])
        nodes = {node['source_id']: node for node in result['nodes']}
        parents = {}
        for edge in result['edges']:
            parents.setdefault(edge['child'], []).append(edge)
        for node in result['nodes']:
            lines.append('')
            lines.append('### %s (source_id %d)' % (label(node), node['source_id']))
            lines.append('Gloss: ' + (clean_text(node['gloss']) or '(none)'))
            lines.append('Etymology text: ' + (
                clean_text(node['etymology_text']) or '(none)'))
            outgoing = parents.get(node['source_id'], [])
            if not outgoing:
                lines.append('Graph parents: (none)')
            for edge in outgoing:
                parent = nodes.get(edge['parent'])
                parent_label = label(parent) if parent else 'source_id %d' % edge['parent']
                lines.append('Graph parent: -[%s]-> %s' % (edge['rel'], parent_label))
        lines.append('')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', default=os.path.join(ROOT, 'input', 'etym.lite.db'))
    parser.add_argument('--dump', default=os.path.join(ROOT, 'input', 'data.lite.jsonl'))
    parser.add_argument('--triggers', default=os.path.join(ROOT, 'triggers.json'))
    parser.add_argument('--output', default=os.path.join(ROOT, 'scratchpad', 'example_audit_raw.md'))
    parser.add_argument('--json', default=os.path.join(ROOT, 'scratchpad', 'example_audit_raw.json'))
    args = parser.parse_args()
    logsetup.setup_logging()
    log = logging.getLogger('audit_examples')
    with open(args.triggers, encoding='utf-8') as handle:
        triggers = json.load(handle)
    objects = load_dump(args.dump)
    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row
    try:
        langs = etylearn.load_langs(conn)
        results = [audit(trigger, conn, objects, langs) for trigger in triggers]
    finally:
        conn.close()
    with open(args.json, 'w', encoding='utf-8', newline='\n') as handle:
        json.dump(results, handle, ensure_ascii=False, indent=2)
        handle.write('\n')
    with open(args.output, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(render_markdown(results))
    errors = [result for result in results if result['error']]
    log.info('audited %d triggers: %d errors, %d node appearances, %d edges; report %s',
             len(results), len(errors), sum(len(r['nodes']) for r in results),
             sum(len(r['edges']) for r in results), args.output)
    print('wrote %s and %s (%d triggers, %d errors)' % (
        args.output, args.json, len(results), len(errors)))
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
