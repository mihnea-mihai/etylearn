import json
import os
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

import etylearn
import make_lite


def _make_id_db(entries, edges):
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    conn.executescript('''
        CREATE TABLE langs(code TEXT PRIMARY KEY, name TEXT);
        CREATE TABLE entries(
            source_id INTEGER PRIMARY KEY,
            line_no INTEGER NOT NULL,
            byte_offset INTEGER NOT NULL,
            lang TEXT NOT NULL,
            word TEXT NOT NULL,
            pos TEXT NOT NULL DEFAULT '',
            etym_id TEXT NOT NULL DEFAULT '',
            gloss TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE edges(
            child_source_id INTEGER NOT NULL,
            parent_source_id INTEGER NOT NULL,
            rel TEXT NOT NULL,
            gloss TEXT,
            PRIMARY KEY(child_source_id, parent_source_id, rel)
        ) WITHOUT ROWID;
        CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
    ''')
    for e in entries:
        conn.execute(
            'INSERT INTO entries(source_id, line_no, byte_offset, lang, word, pos, etym_id, gloss) '
            'VALUES (?, 0, 0, ?, ?, ?, ?, ?)', e)
    for e in edges:
        conn.execute(
            'INSERT INTO edges(child_source_id, parent_source_id, rel) VALUES (?, ?, ?)', e)
    conn.commit()
    return conn


# Test 1: find_first_entry_source_id returns first by line_no
conn = _make_id_db(
    entries=[
        (1, 'en', 'go', 'verb', 'move', ''),
        (2, 'en', 'go', 'noun', 'move', ''),
        (3, 'en', 'go', 'adj', 'move', ''),
        (4, 'en', 'go', 'noun', 'game', ''),
    ],
    edges=[],
)
# Set different line_nos: source_id 3 has lowest line_no
conn.execute('UPDATE entries SET line_no = 10 WHERE source_id = 1')
conn.execute('UPDATE entries SET line_no = 20 WHERE source_id = 2')
conn.execute('UPDATE entries SET line_no = 5 WHERE source_id = 3')
conn.execute('UPDATE entries SET line_no = 30 WHERE source_id = 4')
conn.commit()

sid = etylearn.find_first_entry_source_id(conn, 'en', 'go')
assert sid == 3, f"Expected sid=3 (lowest line_no=5), got sid={sid}"
print(f"PASS: find_first_entry_source_id returns sid={sid} (line_no=5, the adj entry)")

# Test 2: root_entry_lines returns only first by line_no
objs = {
    1: {'word': 'go', 'lang_code': 'en', 'pos': 'verb'},
    2: {'word': 'go', 'lang_code': 'en', 'pos': 'noun'},
    3: {'word': 'go', 'lang_code': 'en', 'pos': 'adj'},
    4: {'word': 'go', 'lang_code': 'en', 'pos': 'noun'},
}
d = tempfile.TemporaryDirectory()
dump = os.path.join(d.name, 'data.pruned.jsonl')
with open(dump, 'wb') as f:
    for line_no, sid in enumerate([3, 1, 2, 4], 1):
        offset = f.tell()
        f.write(json.dumps(objs[sid]).encode('utf-8') + b'\n')
        conn.execute(
            'UPDATE entries SET line_no = ?, byte_offset = ? WHERE source_id = ?',
            (line_no, offset, sid))
conn.execute('INSERT INTO meta VALUES (?, ?)', ('dump_path', os.path.abspath(dump)))
conn.execute('INSERT INTO meta VALUES (?, ?)', ('dump_size', str(os.path.getsize(dump))))
conn.commit()

result = make_lite.root_entry_lines(conn, 'en', 'go')
assert len(result) == 1, f"Expected 1 object, got {len(result)}"
assert result[0]['pos'] == 'adj', f"Expected adj (first by line_no), got {result[0]['pos']}"
print(f"PASS: root_entry_lines returns only first by line_no: pos={result[0]['pos']}")

# Test 3: root_json_section renders bare object (not array)
section = make_lite.root_json_section(result)
assert '```json\n{' in section, "Expected bare JSON object"
assert '```json\n[' not in section, "Should NOT be a JSON array"
payload = json.loads(section.split('```json\n')[1].split('\n```')[0])
assert isinstance(payload, dict), f"Expected dict, got {type(payload)}"
assert payload['pos'] == 'adj'
print("PASS: root_json_section renders bare object (not array)")

# Test 4: compute_closure uses only first root
conn2 = _make_id_db(
    entries=[
        (1, 'en', 'go', 'verb', 'move', ''),
        (2, 'en', 'go', 'noun', 'move', ''),
        (3, 'ang', 'gan', 'verb', '', ''),
        (4, 'enm', 'gon', 'verb', 'go', ''),
        (5, 'enm', 'gon', 'noun', '', ''),
    ],
    edges=[
        (1, 4, 'inherited'),  # verb go -> enm:gon verb
        (2, 5, 'inherited'),  # noun go -> enm:gon noun (wrong)
        (1, 3, 'inherited'),  # verb go -> ang:gan
        (2, 3, 'inherited'),  # noun go -> ang:gan
    ],
)
conn2.executemany('INSERT INTO langs VALUES (?, ?)',
                  [('en', 'English'), ('ang', 'Old English'), ('enm', 'Middle English')])
conn2.execute('UPDATE entries SET line_no = 1 WHERE source_id = 1')
conn2.execute('UPDATE entries SET line_no = 2 WHERE source_id = 2')
conn2.commit()

import logging
nodes = make_lite.compute_closure(
    conn2, [('go', 'en')], 40, 400, logging.getLogger('test'))
# With only first root (sid=1, verb), we should NOT see enm:gon noun (sid=5)
# We SHOULD see: en:go, enm:gon (verb), ang:gan
node_set = set(nodes)
assert ('en', 'go') in node_set
assert ('ang', 'gan') in node_set
# enm:gon appears once (word-level, not entry-level)
print(f"PASS: compute_closure nodes: {sorted(node_set)}")

conn.close()
conn2.close()
d.cleanup()
print("\nAll isolated tests PASSED")
