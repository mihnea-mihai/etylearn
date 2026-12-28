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


class EtyExtractionTests(unittest.TestCase):
    """Shape C: ety/etymon etymology-tree templates (first link only)."""

    def extract(self, templates, word='father', lang='en'):
        obj = {'word': word, 'lang_code': lang, 'etymology_templates': templates}
        return etylearn.extract_edges(obj)

    def test_etymon_inh_lang_word(self):
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'en', 'id': 'male parent', '2': ':inh',
            '3': 'enm:fader<id:father>', 'tree': '1', 'text': '++'}}])
        self.assertEqual(edges, [('en', 'father', 'enm', 'fader', 'inherited', None)])

    def test_ety_borrowed_lang_word(self):
        edges = self.extract([{'name': 'ety', 'args': {
            '1': 'pt', '2': ':ubor', '3': 'la:thesaurus', 'text': '+', 'tree': '1'}}],
            word='thesaurus', lang='pt')
        self.assertEqual(edges, [('pt', 'thesaurus', 'la', 'thesaurus', 'borrowed', None)])

    def test_ety_bare_word_same_lang(self):
        edges = self.extract([{'name': 'ety', 'args': {
            '1': 'en', 'id': 'pry', '2': ':bf', '3': 'crowbar'}}],
            word='crow', lang='en')
        self.assertEqual(edges, [('en', 'crow', 'en', 'crowbar', 'back-formation', None)])

    def test_ety_annotated_rel_and_ref(self):
        edges = self.extract([{'name': 'ety', 'args': {
            '1': 'en', '2': ':af<surf>', '3': 'enm:dixionare<id:dictionary>',
            '4': ':afeq', '5': 'diction', '6': '-ary', 'tree': '1'}}],
            word='dictionary')
        # only the first link (args 2+3); deeper tree groups not parsed (v1)
        self.assertEqual(edges, [('en', 'dictionary', 'enm', 'dixionare', 'affix', None)])

    def test_ety_star_word_normalized(self):
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'enm', '2': ':inh', '3': 'ine-pro:*ph₂tḗr'}}],
            word='fader', lang='enm')
        self.assertEqual(edges, [('enm', 'fader', 'ine-pro', 'ph₂tḗr', 'inherited', None)])

    def test_ety_unknown_rel_skipped(self):
        edges = self.extract([{'name': 'ety', 'args': {
            '1': 'en', '2': ':nom', '3': 'enm:foo'}}])
        self.assertEqual(edges, [])

    def test_ety_nl_only_skipped(self):
        edges = self.extract([{'name': 'ety', 'args': {'1': 'pt', 'nl': '1'}}],
            word='livre', lang='pt')
        self.assertEqual(edges, [])

    def test_etymon_bare_arg2_skipped(self):
        # {{etymon|la|decem}} form (no colon rel) is not parsed (v1)
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'la', '2': 'decem<id:ten>'}}], word='December', lang='la')
        self.assertEqual(edges, [])

    def test_ety_missing_ref_skipped(self):
        edges = self.extract([{'name': 'ety', 'args': {'1': 'en', '2': ':inh'}}])
        self.assertEqual(edges, [])

    def test_ety_self_loop_skipped(self):
        edges = self.extract([{'name': 'ety', 'args': {
            '1': 'en', '2': ':inh', '3': 'en:father'}}])
        self.assertEqual(edges, [])

    def test_ety_empty_lang_skipped(self):
        edges = self.extract([{'name': 'ety', 'args': {
            '1': 'en', '2': ':inh', '3': ':father'}}])
        self.assertEqual(edges, [])

    def test_existing_shapes_unaffected(self):
        edges = self.extract([
            {'name': 'inh', 'args': {'1': 'en', '2': 'enm', '3': 'fader'}},
            {'name': 'af', 'args': {'1': 'en', '2': 'non-', '3': 'sense'}},
            {'name': 'cog', 'args': {'1': 'de', '2': 'Schwester'}},
        ], word='nonsense')
        self.assertEqual(edges, [
            ('en', 'nonsense', 'enm', 'fader', 'inherited', None),
            ('en', 'nonsense', 'en', 'non-', 'affix', None),
            ('en', 'nonsense', 'en', 'sense', 'affix', None),
        ])


class ExampleWriteTests(unittest.TestCase):
    """make_lite.write_examples: per-trigger Mermaid files + stale cleanup."""

    def setUp(self):
        self.conn = sqlite3.connect(':memory:')
        self.conn.row_factory = sqlite3.Row
        self.conn.execute('CREATE TABLE langs(code TEXT PRIMARY KEY, name TEXT)')
        self.conn.executemany(
            'INSERT INTO langs VALUES (?, ?)',
            [('enm', 'Middle English'), ('ang', 'Old English')])
        self.conn.execute('CREATE TABLE entries(lang TEXT, word TEXT, pos TEXT)')
        self.conn.executemany(
            'INSERT INTO entries VALUES (?, ?, ?)',
            [('enm', 'moder', 'noun'), ('ang', 'modor', 'noun')])
        self.conn.execute(
            'CREATE TABLE edges(child_lang TEXT, child_word TEXT, '
            'parent_lang TEXT, parent_word TEXT, rel TEXT)')
        self.conn.execute(
            'INSERT INTO edges VALUES (?, ?, ?, ?, ?)',
            ('enm', 'moder', 'ang', 'modor', 'inherited'))

    def tearDown(self):
        self.conn.close()

    def test_write_examples_and_stale_removal(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            stale = os.path.join(d, 'stale_en.mmd')
            with open(stale, 'w', encoding='utf-8') as f:
                f.write('flowchart BT\n')
            written = make_lite.write_examples(
                self.conn, [('moder', 'enm')], d, logging.getLogger('test'))
            self.assertEqual(written, ['moder_enm.mmd'])
            self.assertFalse(os.path.exists(stale))
            with open(os.path.join(d, 'moder_enm.mmd'), encoding='utf-8') as f:
                content = f.read()
            self.assertTrue(content.startswith('flowchart BT'))
            self.assertIn('moder', content)
            self.assertIn('modor', content)

    def test_write_examples_skips_unknown_word(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            written = make_lite.write_examples(
                self.conn, [('nonexistent', 'enm')], d, logging.getLogger('test'))
            self.assertEqual(written, [])
            self.assertEqual(os.listdir(d), [])


if __name__ == '__main__':
    unittest.main()
