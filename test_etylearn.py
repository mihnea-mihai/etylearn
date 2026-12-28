import logging
import sqlite3
import unittest

import etylearn
import make_lite


class DiacriticQueryTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(':memory:')
        self.conn.row_factory = sqlite3.Row
        self.conn.execute('CREATE TABLE langs(code TEXT PRIMARY KEY, name TEXT)')
        self.conn.executemany(
            'INSERT INTO langs VALUES (?, ?)',
            [('enm', 'Middle English'), ('ang', 'Old English'),
             ('gmw-pro', 'Proto-West Germanic')])
        self.conn.execute(
            'CREATE TABLE edges(child_lang TEXT, child_word TEXT, '
            'parent_lang TEXT, parent_word TEXT, rel TEXT)')
        self.conn.executemany(
            'INSERT INTO edges VALUES (?, ?, ?, ?, ?)',
            [
                ('enm', 'moder', 'ang', 'mōdor', 'inherited'),
                ('ang', 'modor', 'gmw-pro', 'mōder', 'inherited'),
            ])

    def tearDown(self):
        self.conn.close()

    def test_old_english_query_strips_diacritics(self):
        self.assertEqual(etylearn.normalize_query_word('ang', 'mōdor'), 'modor')
        self.assertEqual(etylearn.normalize_query_word('ang', 'mo\u0304dor'), 'modor')

    def test_other_languages_keep_diacritics(self):
        self.assertEqual(etylearn.normalize_query_word('gmw-pro', 'mōder'), 'mōder')

    def test_bfs_queries_old_english_dump_spelling(self):
        order, edges = etylearn.bfs_ancestry(
            self.conn, ('enm', 'moder'), max_depth=40, max_nodes=400)
        self.assertEqual(order, [
            ('enm', 'moder'),
            ('ang', 'mōdor'),
            ('gmw-pro', 'mōder'),
        ])
        self.assertEqual(edges, [
            (('enm', 'moder'), ('ang', 'mōdor'), 'inherited'),
            (('ang', 'mōdor'), ('gmw-pro', 'mōder'), 'inherited'),
        ])

    def test_lite_closure_uses_old_english_dump_spelling(self):
        nodes = make_lite.compute_closure(
            self.conn, [('moder', 'enm')], 40, 400, logging.getLogger('test'))
        self.assertEqual(nodes, {
            ('enm', 'moder'),
            ('ang', 'modor'),
            ('gmw-pro', 'mōder'),
        })


if __name__ == '__main__':
    unittest.main()
