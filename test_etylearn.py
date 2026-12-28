import logging
import sqlite3
import unittest

import etylearn
import make_lite


class AncestryQueryTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(':memory:')
        self.conn.row_factory = sqlite3.Row
        self.conn.execute('CREATE TABLE langs(code TEXT PRIMARY KEY, name TEXT)')
        self.conn.executemany(
            'INSERT INTO langs VALUES (?, ?)',
            [('enm', 'Middle English'), ('ang', 'Old English'),
             ('gmw-pro', 'Proto-West Germanic'), ('ine-pro', 'Proto-Indo-European')])
        self.conn.execute(
            'CREATE TABLE entries(lang TEXT, word TEXT, pos TEXT)')
        self.conn.executemany(
            'INSERT INTO entries VALUES (?, ?, ?)',
            [('enm', 'moder', 'noun'), ('ang', 'modor', 'noun'),
             ('gmw-pro', 'mōder', 'noun')])
        self.conn.execute(
            'CREATE TABLE edges(child_lang TEXT, child_word TEXT, '
            'parent_lang TEXT, parent_word TEXT, rel TEXT)')
        self.conn.executemany(
            'INSERT INTO edges VALUES (?, ?, ?, ?, ?)',
            [
                ('enm', 'moder', 'ang', 'mōdor', 'inherited'),
                ('enm', 'moder', 'ine-pro', 'missing', 'inherited'),
                ('ang', 'modor', 'gmw-pro', 'mōder', 'inherited'),
                ('ang', 'modor', 'gmw-pro', 'absent', 'inherited'),
            ])

    def tearDown(self):
        self.conn.close()

    def test_old_english_query_strips_diacritics(self):
        self.assertEqual(etylearn.normalize_query_word('ang', 'mōdor'), 'modor')
        self.assertEqual(etylearn.normalize_query_word('ang', 'mo\u0304dor'), 'modor')

    def test_other_languages_keep_diacritics(self):
        self.assertEqual(etylearn.normalize_query_word('gmw-pro', 'mōder'), 'mōder')

    def test_exact_entry_spelling_is_preferred(self):
        self.conn.execute(
            'INSERT INTO entries VALUES (?, ?, ?)', ('ang', 'mōdor', 'noun'))
        self.assertEqual(
            etylearn.resolve_entry_word(self.conn, 'ang', 'mōdor'), 'mōdor')

    def test_bfs_shows_only_valid_entries_with_canonical_labels(self):
        order, edges = etylearn.bfs_ancestry(
            self.conn, ('enm', 'moder'), max_depth=40, max_nodes=400)
        self.assertEqual(order, [
            ('enm', 'moder'),
            ('ang', 'modor'),
            ('gmw-pro', 'mōder'),
        ])
        self.assertEqual(edges, [
            (('enm', 'moder'), ('ang', 'modor'), 'inherited'),
            (('ang', 'modor'), ('gmw-pro', 'mōder'), 'inherited'),
        ])
        mmd = etylearn.emit_mermaid(
            order[0], order, edges, etylearn.load_langs(self.conn))
        self.assertIn('modor<br/>Old English', mmd)
        self.assertNotIn('mōdor', mmd)
        self.assertNotIn('missing', mmd)
        self.assertNotIn('absent', mmd)

    def test_bfs_rejects_root_without_an_entry(self):
        self.assertEqual(
            etylearn.bfs_ancestry(
                self.conn, ('ang', 'missing'), max_depth=40, max_nodes=400),
            ([], []))

    def test_bfs_uses_canonical_root_entry(self):
        order, _ = etylearn.bfs_ancestry(
            self.conn, ('ang', 'mōdor'), max_depth=40, max_nodes=400)
        self.assertEqual(order[0], ('ang', 'modor'))

    def test_lite_closure_contains_only_valid_canonical_entries(self):
        nodes = make_lite.compute_closure(
            self.conn, [('moder', 'enm')], 40, 400, logging.getLogger('test'))
        self.assertEqual(nodes, {
            ('enm', 'moder'),
            ('ang', 'modor'),
            ('gmw-pro', 'mōder'),
        })


if __name__ == '__main__':
    unittest.main()
