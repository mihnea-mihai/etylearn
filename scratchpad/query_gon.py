import sqlite3
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                  '..', 'input', 'etym.lite.db')
conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row

print("=== All edges FROM en:go entries ===")
for row in conn.execute(
        "SELECT e.child_source_id, e.parent_source_id, e.rel, "
        "   ce.pos AS child_pos, ce.etym_id AS child_etym_id, "
        "   pe.lang AS parent_lang, pe.word AS parent_word, "
        "   pe.pos AS parent_pos, pe.etym_id AS parent_etym_id, "
        "   pe.gloss AS parent_gloss "
        "FROM edges e "
        "JOIN entries ce ON e.child_source_id = ce.source_id "
        "JOIN entries pe ON e.parent_source_id = pe.source_id "
        "WHERE ce.lang = 'en' AND ce.word = 'go' "
        "ORDER BY e.child_source_id, e.parent_source_id"):
    print(f"  child={row['child_source_id']} ({row['child_pos']}, id={row['child_etym_id']!r})")
    print(f"    -> {row['parent_lang']}:{row['parent_word']} sid={row['parent_source_id']} ({row['parent_pos']}, id={row['parent_etym_id']!r}) rel={row['rel']}")
    print(f"       gloss={row['parent_gloss'][:80]!r}")

print()
print("=== What is entry 325? ===")
row = conn.execute("SELECT * FROM entries WHERE source_id = 325").fetchone()
if row:
    print(f"  sid=325 lang={row['lang']} word={row['word']} pos={row['pos']} etym_id={row['etym_id']!r}")
    print(f"  gloss={row['gloss'][:100]!r}")

print()
print("=== All enm entries with word containing 'gon' ===")
for row in conn.execute(
        "SELECT source_id, word, pos, etym_id, gloss FROM entries "
        "WHERE lang = 'enm' AND word LIKE '%gon%'"):
    print(f"  sid={row['source_id']} word={row['word']} pos={row['pos']} etym_id={row['etym_id']!r} gloss={row['gloss'][:60]!r}")

conn.close()
