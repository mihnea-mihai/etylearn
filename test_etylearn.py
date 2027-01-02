import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock
from urllib.parse import quote

import etylearn
import make_lite
import webapp


class AncestryQueryTests(unittest.TestCase):
    def setUp(self):
        # Chain: 1 (enm:moder) -> 2 (ang:modor) -> 3 (gmw-pro:mōder).
        # Dangling parent refs are skipped at BUILD time in the integer-id
        # schema (see TwoPassBuildTests.test_build_skips_dangling_refs), so
        # a built graph only contains edges between valid entries.
        self.conn = _make_id_db(
            entries=[
                (1, 'enm', 'moder', 'noun', '', ''),
                (2, 'ang', 'modor', 'noun', '', ''),
                (3, 'gmw-pro', 'mōder', 'noun', '', ''),
            ],
            edges=[
                (1, 2, 'inherited'),
                (2, 3, 'inherited'),
            ])
        self.conn.executemany(
            'INSERT INTO langs VALUES (?, ?)',
            [('enm', 'Middle English'), ('ang', 'Old English'),
             ('gmw-pro', 'Proto-West Germanic'), ('ine-pro', 'Proto-Indo-European')])

    def tearDown(self):
        self.conn.close()

    def test_old_english_query_strips_diacritics(self):
        self.assertEqual(etylearn.normalize_query_word('ang', 'mōdor'), 'modor')
        self.assertEqual(etylearn.normalize_query_word('ang', 'mo\u0304dor'), 'modor')

    def test_latin_query_strips_diacritics(self):
        self.assertEqual(etylearn.normalize_query_word('la', 'āēr'), 'aer')
        self.assertEqual(etylearn.normalize_query_word('la', 'a\u0304e\u0304r'), 'aer')

    def test_safe_set_languages_strip_diacritics(self):
        cases = [
            ('he', 'יִצְחָק', 'יצחק'),
            ('arc', '־ָאָה', '־אה'),
            ('aii', '-ܐܝܼܬ', '-ܐܝܬ'),
            ('syc', 'ܐܰܠܳܗܳܐ', 'ܐܠܗܐ'),
            ('goh', '-līh', '-lih'),
            ('odt', 'alsō', 'also'),
            ('osx', '-dōm', '-dom'),
            ('dum', 'Alcmāer', 'Alcmaer'),
            ('gml', 'abbedīe', 'abbedie'),
            ('ofs', 'aldēr', 'alder'),
            ('enm', 'blāk', 'blak'),
            ('ha', 'Audù', 'Audu'),
            ('aa', '-eená', '-eena'),
            ('cu', 'Аарѡ́нъ', 'Аарѡнъ'),
        ]
        for lang, word, expected in cases:
            with self.subTest(lang=lang):
                self.assertEqual(
                    etylearn.normalize_query_word(lang, word), expected)

    def test_cyrillic_stress_marks_stripped_letters_preserved(self):
        # stress acutes removed, but ё/й/ї/ў (base+mark letters) preserved
        cases = [
            ('ru', 'мо́й', 'мой'),
            ('ru', 'ё', 'ё'),
            ('ru', 'й', 'й'),
            ('ru', 'геро́й', 'герой'),
            ('uk', 'ї́', 'ї'),
            ('uk', 'й', 'й'),
            ('be', 'ў', 'ў'),
            ('be', ' Азе́рбайджа́н', ' Азербайджан'),
            ('bg', 'дои́', 'дои'),
        ]
        for lang, word, expected in cases:
            with self.subTest(lang=lang, word=word):
                self.assertEqual(
                    etylearn.normalize_query_word(lang, word), expected)

    def test_greek_keeps_only_tonos(self):
        cases = [
            ('άρῐον', 'άριον'),      # breve dropped, tonos kept
            ('ἀήρ', 'αήρ'),          # smooth breathing dropped
            ('ᾴ', 'ά'),              # iota subscript dropped, tonos kept
            ('ᾳ', 'α'),              # iota subscript dropped
            ('ΐ', 'ί'),              # dialytika dropped, tonos kept
            ('ϊ', 'ι'),              # dialytika dropped
            ('αηρ', 'αηρ'),          # no marks: unchanged
        ]
        for word, expected in cases:
            with self.subTest(word=word):
                self.assertEqual(
                    etylearn.normalize_query_word('grc', word), expected)

    def test_greek_variants_append_breathing_kept_fallback(self):
        # aer case: macron dropped, breathing+tonos kept -> exact entry form
        self.assertEqual(
            etylearn.query_word_variants('grc', 'ᾱ̓ήρ'),
            ('ᾱ̓ήρ', 'αήρ', 'ἀήρ'))
        # tonos-only form still comes first (no reordering of existing tiers)
        self.assertEqual(
            etylearn.query_word_variants('grc', 'ὖ ψῑλόν'),
            ('ὖ ψῑλόν', 'υ ψιλόν', 'ὐ ψιλόν'))

    def test_gmh_keeps_umlaut_strips_other_marks(self):
        # user spec 2026-12-29: strip anything except umlauts (contrastive
        # in Middle High German); macrons/circumflexes are notation
        cases = [
            ('zīt', 'zit'),        # macron dropped (de:Zeit's parent ref)
            ('zît', 'zit'),        # circumflex dropped
            ('tūche', 'tuche'),    # macron dropped
            ('rüche', 'rüche'),    # umlaut kept: contrastive letter
            ('brüche', 'brüche'),  # umlaut kept
            ('bruoch', 'bruoch'),  # no marks: unchanged
        ]
        for word, expected in cases:
            with self.subTest(word=word):
                self.assertEqual(
                    etylearn.normalize_query_word('gmh', word), expected)

    def test_gmh_variants_exact_first_then_umlaut_kept_fallback(self):
        # exact (umlaut-preserving) form first, stripped fallback second
        self.assertEqual(
            etylearn.query_word_variants('gmh', 'zīt'), ('zīt', 'zit'))
        # umlaut-only word normalizes to itself: single variant
        self.assertEqual(
            etylearn.query_word_variants('gmh', 'rüche'), ('rüche',))

    def test_letter_substitutions_extend_query_variants(self):
        # ȥ (U+0225) has no Unicode decomposition; gmh/goh entries use z.
        # Tiers: exact -> mark-normalized -> substitutions on each tier.
        for lang in ('gmh', 'goh'):
            with self.subTest(lang=lang):
                self.assertEqual(
                    etylearn.query_word_variants(lang, 'grōȥ'),
                    ('grōȥ', 'groȥ', 'grōz', 'groz'))

    def test_letter_substitutions_leak_to_no_other_lang(self):
        # de has no mark normalization and no substitutions
        self.assertEqual(etylearn.query_word_variants('de', 'grōȥ'),
                         ('grōȥ',))

    def test_letter_substitutions_extendable_per_lang(self):
        # new language pairs plug in via the dict (mocked here)
        with mock.patch.dict(etylearn.LETTER_SUBSTITUTIONS,
                             {'xx': {'æ': 'ae'}}):
            self.assertEqual(etylearn.query_word_variants('xx', 'æther'),
                             ('æther', 'aether'))
        self.assertEqual(etylearn.query_word_variants('de', 'æther'),
                         ('æther',))

    def test_paren_strip_variants_exact_first_then_unwrap_then_dropgroup(self):
        # user spec 2027-01-02 (gem-pro:stunōną): ref ine-pro:*(s)ten- has
        # no exact entry; unwrap ((s)ten- -> sten-) is tried before
        # drop-group ((s)ten- -> ten-)
        self.assertEqual(
            etylearn.query_word_variants('ine-pro', '(s)ten-'),
            ('(s)ten-', 'sten-', 'ten-'))

    def test_paren_strip_variants_no_parens_unchanged(self):
        self.assertEqual(etylearn.query_word_variants('de', 'Haus'),
                         ('Haus',))
        self.assertEqual(etylearn.query_word_variants('ine-pro', 'sten-'),
                         ('sten-',))
        # existing tiers keep their order for paren-free words
        self.assertEqual(etylearn.query_word_variants('gmh', 'grōȥ'),
                         ('grōȥ', 'groȥ', 'grōz', 'groz'))

    def test_paren_strip_variants_compose_on_earlier_tiers(self):
        # gmh keeps umlauts but drops the macron; paren strips compose on
        # both the exact and the normalized tier
        self.assertEqual(
            etylearn.query_word_variants('gmh', '(zīt)'),
            ('(zīt)', '(zit)', 'zīt', 'zit'))

    def test_paren_strip_variants_collapse_whitespace(self):
        self.assertEqual(
            etylearn.query_word_variants('en', 'foo  (bar)'),
            ('foo  (bar)', 'foo bar', 'foo'))

    def test_paren_strip_variants_degenerate_inputs(self):
        # unbalanced parens: no strip variant
        self.assertEqual(etylearn.query_word_variants('en', 'foo (bar'),
                         ('foo (bar',))
        # empty group: unwrap == drop-group, deduped; empty result skipped
        self.assertEqual(etylearn.query_word_variants('en', 'foo ()'),
                         ('foo ()', 'foo'))
        # word that is only a group: drop-group yields empty, skipped
        self.assertEqual(etylearn.query_word_variants('ine-pro', '(s)'),
                         ('(s)', 's'))

    def test_other_languages_keep_diacritics(self):
        self.assertEqual(etylearn.normalize_query_word('gmw-pro', 'mōder'), 'mōder')
        # unsafe for any stripping (contrastive letters, see scratchpad/scan_diacritic_risk.py)
        for lang, word in [('ar', 'آدَم'), ('sh', 'Azerbàjdžān'),
                           ('lt', '-aĩp'), ('ro', 'Alexăndru'),
                           ('yo', 'Adéjùgbé'), ('sa', '-अय॑ति')]:
            with self.subTest(lang=lang):
                self.assertEqual(etylearn.normalize_query_word(lang, word), word)

    def test_exact_entry_spelling_is_preferred(self):
        self.conn.execute(
            'INSERT INTO entries(source_id, line_no, byte_offset, lang, word, pos) '
            "VALUES (4, 0, 0, 'ang', 'mōdor', 'noun')")
        self.assertEqual(
            etylearn.resolve_entry_word(self.conn, 'ang', 'mōdor'), 'mōdor')

    def test_bfs_shows_only_valid_entries_with_canonical_labels(self):
        order, edges = etylearn.bfs_ancestry(self.conn, 1, 40, 400)
        self.assertEqual(order, [1, 2, 3])
        self.assertEqual(edges, [
            (2, 1, 'inherited'),
            (3, 2, 'inherited'),
        ])
        dot = etylearn.emit_dot(
            1, order, edges, etylearn.load_langs(self.conn), conn=self.conn)
        self.assertIn('<FONT POINT-SIZE="10">Old English · noun</FONT>', dot)
        self.assertIn('<FONT POINT-SIZE="16"><B>modor</B></FONT>', dot)
        self.assertNotIn('mōdor', dot)
        self.assertIn('"moder_enm_noun" [label=', dot)
        self.assertIn('URL="https://en.wiktionary.org/wiki/moder"', dot)
        self.assertIn('"modor_ang_noun" [label=', dot)
        self.assertIn('URL="https://en.wiktionary.org/wiki/modor"', dot)
        self.assertIn(
            'URL="https://en.wiktionary.org/wiki/'
            'Reconstruction:Proto-West_Germanic/m%C5%8Dder"', dot)

    def test_bfs_rejects_root_without_an_entry(self):
        self.assertEqual(
            etylearn.bfs_ancestry(self.conn, 999, 40, 400),
            ([], []))
        self.assertEqual(
            etylearn.find_entry_source_ids(self.conn, 'ang', 'missing'),
            [])

    def test_bfs_uses_canonical_root_entry(self):
        # The macron query form falls back to the stored canonical entry.
        ids = etylearn.find_entry_source_ids(self.conn, 'ang', 'mōdor')
        self.assertEqual(ids, [2])
        order, _ = etylearn.bfs_ancestry(self.conn, ids, 40, 400)
        self.assertEqual(order[0], 2)
        self.assertEqual(
            etylearn.get_entry_info(self.conn, order[0])['word'], 'modor')

    def test_lite_closure_contains_only_valid_canonical_entries(self):
        nodes = make_lite.compute_closure(
            self.conn, [{'word': 'moder', 'lang': 'enm'}],
            40, 400, logging.getLogger('test'))
        self.assertEqual(nodes, {
            ('enm', 'moder'),
            ('ang', 'modor'),
            ('gmw-pro', 'mōder'),
        })

    def test_lite_closure_ignores_render_flag(self):
        # render=false suppresses example generation only; the trigger still
        # contributes its full ascendant closure to the lite dump.
        nodes = make_lite.compute_closure(
            self.conn,
            [{'word': 'moder', 'lang': 'enm', 'render': False}],
            40, 400, logging.getLogger('test'))
        self.assertEqual(nodes, {
            ('enm', 'moder'),
            ('ang', 'modor'),
            ('gmw-pro', 'mōder'),
        })


class LatinDiacriticsFallbackTests(unittest.TestCase):
    """ro:aer has an inh edge to la:āēr, but the Latin entry is under aer.

    In the integer-id schema the ref is resolved to the stored entry at
    BUILD time via the diacritic fallback chain; these tests pin the
    post-build graph plus the query-time lookup fallback.
    """

    def setUp(self):
        self.conn = _make_id_db(
            entries=[
                (1, 'ro', 'aer', 'noun', '', ''),
                (2, 'la', 'aer', 'noun', 'air', ''),
            ],
            edges=[(1, 2, 'inherited')])

    def tearDown(self):
        self.conn.close()

    def test_resolve_entry_word_falls_back_to_stripped(self):
        self.assertEqual(
            etylearn.resolve_entry_word(self.conn, 'la', 'āēr'), 'aer')

    def test_bfs_resolves_inh_link_to_stripped_entry(self):
        # The macron ref resolves to the stripped entry via the fallback chain.
        ids = etylearn.find_entry_source_ids(self.conn, 'la', 'āēr')
        self.assertEqual(ids, [2])
        order, edges = etylearn.bfs_ancestry(self.conn, 1, 40, 400)
        self.assertIn(2, order)
        self.assertIn((2, 1, 'inherited'), edges)
        info = etylearn.get_entry_info(self.conn, 2)
        self.assertEqual((info['lang'], info['word'], info['etym_id']),
                         ('la', 'aer', 'air'))

    def test_exact_spelling_still_preferred(self):
        self.conn.execute(
            'INSERT INTO entries(source_id, line_no, byte_offset, lang, word, pos) '
            "VALUES (3, 0, 0, 'la', 'āēr', 'noun')")
        self.assertEqual(
            etylearn.resolve_entry_word(self.conn, 'la', 'āēr'), 'āēr')


class GreekBreathingFallbackTests(unittest.TestCase):
    """la:aer's borrowed parent ref is grc:ᾱ̓ήρ (macron+breathing+tonos),
    but the entry is stored as ἀήρ (breathing+tonos). The breathing-kept
    fallback variant bridges the two (at build time for edges, at query
    time for lookups)."""

    def setUp(self):
        self.conn = _make_id_db(
            entries=[
                (1, 'la', 'aer', 'noun', 'air', ''),
                (2, 'grc', 'ἀήρ', 'noun', 'mist, air', ''),
            ],
            edges=[(1, 2, 'borrowed')])

    def tearDown(self):
        self.conn.close()

    def test_resolve_entry_word_finds_breathing_entry(self):
        self.assertEqual(
            etylearn.resolve_entry_word(self.conn, 'grc', 'ᾱ̓ήρ'), 'ἀήρ')

    def test_bfs_reaches_greek_entry_via_breathing_fallback(self):
        ids = etylearn.find_entry_source_ids(self.conn, 'grc', 'ᾱ̓ήρ')
        self.assertEqual(ids, [2])
        order, edges = etylearn.bfs_ancestry(self.conn, 1, 40, 400)
        self.assertIn(2, order)
        self.assertIn((2, 1, 'borrowed'), edges)
        info = etylearn.get_entry_info(self.conn, 2)
        self.assertEqual((info['lang'], info['word'], info['etym_id']),
                         ('grc', 'ἀήρ', 'mist, air'))


class GmhKeepUmlautFallbackTests(unittest.TestCase):
    """de:Zeit's inh edge points to gmh:zīt (macron), but the entry is
    stored as gmh:zit. gmh keeps umlauts (contrastive letters) and strips
    other marks, so the fallback bridges zīt -> zit (user spec 2026-12-29).
    Full stripping was rejected: it conflates umlaut pairs (ruche/rüche).
    Edge refs resolve at build time; lookups use the same chain at query
    time."""

    def setUp(self):
        self.conn = _make_id_db(
            entries=[
                (1, 'de', 'Zeit', 'noun', 'time', ''),
                (2, 'gmh', 'zit', 'noun', 'time', ''),
            ],
            edges=[(1, 2, 'inherited')])

    def tearDown(self):
        self.conn.close()

    def test_resolve_entry_word_falls_back_to_umlaut_kept_strip(self):
        self.assertEqual(
            etylearn.resolve_entry_word(self.conn, 'gmh', 'zīt'), 'zit')

    def test_bfs_reaches_gmh_entry_via_keep_umlaut_fallback(self):
        ids = etylearn.find_entry_source_ids(self.conn, 'gmh', 'zīt')
        self.assertEqual(ids, [2])
        order, edges = etylearn.bfs_ancestry(self.conn, 1, 40, 400)
        self.assertIn(2, order)
        self.assertIn((2, 1, 'inherited'), edges)
        info = etylearn.get_entry_info(self.conn, 2)
        self.assertEqual((info['lang'], info['word'], info['etym_id']),
                         ('gmh', 'zit', 'time'))

    def test_exact_macron_spelling_still_preferred(self):
        self.conn.execute(
            'INSERT INTO entries(source_id, line_no, byte_offset, lang, word, '
            "pos, etym_id) VALUES (3, 0, 0, 'gmh', 'zīt', 'noun', 'time')")
        self.assertEqual(
            etylearn.resolve_entry_word(self.conn, 'gmh', 'zīt'), 'zīt')

    def test_umlaut_entry_not_conflated_with_plain_form(self):
        # rüche keeps its umlaut: a plain-form ref must not resolve to it
        self.conn.execute(
            'INSERT INTO entries(source_id, line_no, byte_offset, lang, word, pos) '
            "VALUES (4, 0, 0, 'gmh', 'rüche', 'verb')")
        self.assertIsNone(
            etylearn.resolve_entry_word(self.conn, 'gmh', 'ruche'))
        self.assertEqual(
            etylearn.resolve_entry_word(self.conn, 'gmh', 'rüche'), 'rüche')


class LetterSubstitutionFallbackTests(unittest.TestCase):
    """de:groß's inh edges point to gmh/goh:grōȥ, but the entries are
    stored as groz: ȥ (U+0225) has no Unicode decomposition (NFD/NFKD
    unchanged), so the per-lang LETTER_SUBSTITUTIONS tier bridges
    grōȥ -> groȥ -> groz (user spec 2026-12-29). Edge refs resolve at
    build time; lookups use the same chain at query time."""

    def setUp(self):
        self.conn = _make_id_db(
            entries=[
                (1, 'de', 'groß', 'adj', '', ''),
                (2, 'gmh', 'groz', 'adj', '', ''),
                (3, 'goh', 'groz', 'adj', '', ''),
            ],
            edges=[
                (1, 2, 'inherited'),
                (1, 3, 'inherited'),
            ])

    def tearDown(self):
        self.conn.close()

    def test_resolve_entry_word_falls_back_to_letter_substitution(self):
        self.assertEqual(
            etylearn.resolve_entry_word(self.conn, 'gmh', 'grōȥ'), 'groz')
        self.assertEqual(
            etylearn.resolve_entry_word(self.conn, 'goh', 'grōȥ'), 'groz')

    def test_bfs_reaches_entries_via_letter_substitution(self):
        gmh_ids = etylearn.find_entry_source_ids(self.conn, 'gmh', 'grōȥ')
        goh_ids = etylearn.find_entry_source_ids(self.conn, 'goh', 'grōȥ')
        self.assertEqual(gmh_ids, [2])
        self.assertEqual(goh_ids, [3])
        order, edges = etylearn.bfs_ancestry(self.conn, 1, 40, 400)
        self.assertIn(2, order)
        self.assertIn(3, order)
        self.assertIn((2, 1, 'inherited'), edges)
        self.assertIn((3, 1, 'inherited'), edges)

    def test_exact_spelling_still_preferred(self):
        self.conn.execute(
            'INSERT INTO entries(source_id, line_no, byte_offset, lang, word, pos) '
            "VALUES (4, 0, 0, 'gmh', 'grōȥ', 'adj')")
        self.assertEqual(
            etylearn.resolve_entry_word(self.conn, 'gmh', 'grōȥ'), 'grōȥ')

    def test_substitution_does_not_leak_to_other_langs(self):
        self.assertIsNone(
            etylearn.resolve_entry_word(self.conn, 'de', 'grōȥ'))


class ParenStripFallbackTests(unittest.TestCase):
    """gem-pro:stunōną's der template points to ine-pro:*(s)ten-, but no
    entry exists under that spelling (user spec 2027-01-02): the parent ref
    dangles at build time and the word page shows no parents. The
    paren-strip tiers of query_word_variants let the ref fall back to
    ine-pro:sten- (unwrap) or ine-pro:ten- (drop-group) — last tiers, so
    exact spellings always win."""

    def setUp(self):
        self.conn = _make_id_db(
            entries=[
                (1, 'gem-pro', 'stunōną', 'verb', '', 'to thunder, groan'),
                (2, 'ine-pro', 'sten-', 'root', '', 'to groan'),
                (3, 'ine-pro', 'ten-', 'root', '', 'to stretch, extend'),
            ],
            edges=[])

    def tearDown(self):
        self.conn.close()

    def test_resolve_entry_word_falls_back_to_unwrap(self):
        # unwrap (sten-) is tried before drop-group (ten-)
        self.assertEqual(
            etylearn.resolve_entry_word(self.conn, 'ine-pro', '(s)ten-'),
            'sten-')

    def test_find_entry_source_ids_falls_back_to_unwrap(self):
        self.assertEqual(
            etylearn.find_entry_source_ids(self.conn, 'ine-pro', '(s)ten-'),
            [2])

    def test_dropgroup_used_when_unwrap_has_no_entry(self):
        self.conn.execute(
            'DELETE FROM entries WHERE source_id = 2')
        self.assertEqual(
            etylearn.resolve_entry_word(self.conn, 'ine-pro', '(s)ten-'),
            'ten-')

    def test_exact_spelling_still_preferred(self):
        self.conn.execute(
            'INSERT INTO entries(source_id, line_no, byte_offset, lang, word, pos) '
            "VALUES (4, 0, 0, 'ine-pro', '(s)ten-', 'root')")
        self.assertEqual(
            etylearn.resolve_entry_word(self.conn, 'ine-pro', '(s)ten-'),
            '(s)ten-')
        self.assertEqual(
            etylearn.find_entry_source_ids(self.conn, 'ine-pro', '(s)ten-'),
            [4])

    def test_starred_ref_resolves_like_build_time(self):
        # build-time refs carry the reconstruction star; norm_node_word
        # strips it before the variant chain (webapp queries do the same)
        w, _ = etylearn.norm_node_word(etylearn.clean_term('*(s)ten-'))
        self.assertEqual(w, '(s)ten-')
        self.assertEqual(
            etylearn.resolve_entry_word(self.conn, 'ine-pro', w), 'sten-')

    def test_paren_free_queries_unaffected(self):
        self.assertEqual(
            etylearn.resolve_entry_word(self.conn, 'ine-pro', 'sten-'),
            'sten-')
        self.assertIsNone(
            etylearn.resolve_entry_word(self.conn, 'ine-pro', 'missing'))


def _build_source_aware_lite_db(db_path, tempdir):
    """Build the lite dump plus parents required by source-aware tests.

    Single-root lite closure intentionally omits parents of non-first root
    entries. In particular, en:motherfucker is no longer guaranteed to be
    present even though a non-first en:mother entry names it as a clipping
    parent. Append that synthetic parent to the temporary test dump so these
    tests keep exercising per-source edges instead of depending on the old
    multi-root closure size.
    """
    source = os.path.join(
        os.path.dirname(__file__), 'input', 'data.lite.jsonl')
    dump = os.path.join(tempdir, 'source_aware_lite.jsonl')
    parent = {
        'word': 'motherfucker', 'lang': 'English', 'lang_code': 'en',
        'pos': 'noun',
        'senses': [{'glosses': ['an extremely contemptible person']}],
        'etymology_templates': [],
    }
    with open(source, 'rb') as src, open(dump, 'wb') as dst:
        shutil.copyfileobj(src, dst)
        dst.write((json.dumps(parent, ensure_ascii=False) + '\n').encode('utf-8'))
    etylearn.cmd_build(SimpleNamespace(
        dump=dump, db=db_path, limit=0, sync_lite=False))


class SourceAwareAncestryTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        db = os.path.join(self.tempdir.name, 'etym.db')
        _build_source_aware_lite_db(db, self.tempdir.name)
        self.conn = etylearn.open_db(db)

    def tearDown(self):
        self.conn.close()
        self.tempdir.cleanup()

    def test_same_pos_blank_id_sources_keep_distinct_root_edges(self):
        rows = list(self.conn.execute(
            "SELECT source_id, pos, etym_id FROM entries "
            "WHERE lang = 'en' AND word = 'mother' ORDER BY source_id"))
        self.assertEqual(len(rows), 4)

        def parent_words(sid):
            """(lang, word, rel) of each parent, resolved via display lookup."""
            parents = etylearn.get_parents(self.conn, sid)
            display = etylearn.get_entry_display(
                self.conn, [p[0] for p in parents])
            return [(display[p[0]][0], display[p[0]][1], p[1])
                    for p in parents]

        # Each dump line is its own node: rows sharing (lang, word) with a
        # blank etym_id keep their own distinct parent edges.
        self.assertEqual(parent_words(rows[1]['source_id']),
                         [('enm', 'modren', 'inherited')])
        self.assertEqual(parent_words(rows[2]['source_id']),
                         [('en', 'motherfucker', 'clipping')])
        self.assertEqual(parent_words(rows[3]['source_id']), [])

        root_sid = rows[1]['source_id']
        order, edges = etylearn.bfs_ancestry(self.conn, root_sid, 40, 400)
        self.assertIn(root_sid, order)
        root_edges = [edge for edge in edges if edge[1] == root_sid]
        self.assertEqual(len(root_edges), 1)
        parent_sid, _child, rel = root_edges[0]
        info = etylearn.get_entry_info(self.conn, parent_sid)
        self.assertEqual((info['lang'], info['word'], rel),
                         ('enm', 'modren', 'inherited'))


class WebAppDisambiguationTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tempdir.name, 'etym.db')
        _build_source_aware_lite_db(self.db, self.tempdir.name)
        self.old_db_path = webapp.DB_PATH
        webapp.DB_PATH = self.db

    def tearDown(self):
        webapp.DB_PATH = self.old_db_path
        self.tempdir.cleanup()

    def ambiguous_candidates(self):
        with self.assertRaises(webapp.AmbiguousEntryError) as raised:
            webapp.ancestry_dot('mother', 'en')
        return raised.exception.candidates

    def test_ambiguous_lookup_returns_all_four_labeled_sources(self):
        candidates = self.ambiguous_candidates()
        self.assertEqual(len(candidates), 4)
        self.assertEqual(len({c['source_id'] for c in candidates}), 4)
        self.assertEqual([c['pos'] for c in candidates],
                         ['noun', 'verb', 'noun', 'noun'])
        self.assertEqual(candidates[0]['etym_id'], 'female parent')
        self.assertIn('modren', candidates[1]['label'])
        self.assertIn('motherfucker', candidates[2]['label'])
        self.assertIn('no parsed etymology edges', candidates[3]['label'])

    def test_selected_blank_id_source_uses_only_its_own_edges(self):
        candidates = self.ambiguous_candidates()
        dot, warning = webapp.ancestry_dot(
            'mother', 'en', candidates[1]['source_id'], candidates[1]['etym_id'])
        self.assertIsNone(warning)
        self.assertIn('modren', dot)
        self.assertNotIn('motherfucker', dot)

        dot, warning = webapp.ancestry_dot(
            'mother', 'en', candidates[2]['source_id'], candidates[2]['etym_id'])
        self.assertIsNone(warning)
        self.assertIn('motherfucker', dot)

    def test_selected_source_without_edges_returns_its_warning(self):
        # The webapp renders one combined bidirectional graph, so a source
        # with no ancestry edges of its own can still show descendants
        # (every 'mother' candidate has edges in some direction now). The
        # warning fires only when the selected source has no edges in
        # EITHER direction; pick such an entry from the built DB.
        conn = etylearn.open_db(self.db)
        try:
            row = None
            for r in conn.execute(
                    'SELECT source_id, lang, word, etym_id FROM entries '
                    'ORDER BY source_id'):
                sid = r['source_id']
                if (not etylearn.get_parents(conn, sid)
                        and not etylearn.get_children(conn, sid)):
                    row = r
                    break
            self.assertIsNotNone(row, 'lite dump has no edgeless entry')
            word, lang = row['word'], row['lang']
            sid, etym_id = row['source_id'], row['etym_id']
        finally:
            conn.close()
        dot, warning = webapp.ancestry_dot(word, lang, sid, etym_id)
        self.assertIn('rankdir=TB', dot)
        self.assertIn(word, dot)
        self.assertNotIn(' -> ', dot)
        w, _ = etylearn.norm_node_word(etylearn.clean_term(word) or word)
        self.assertEqual(
            warning, f"no etymology edges found for {w!r} ({lang})")

    def test_invalid_selection_is_rejected(self):
        candidates = self.ambiguous_candidates()
        with self.assertRaisesRegex(ValueError, 'selected entry not found'):
            webapp.ancestry_dot(
                'mother', 'en', candidates[0]['source_id'], 'not an etymology')
        with self.assertRaisesRegex(ValueError, 'source_id must be an integer'):
            webapp.ancestry_dot('mother', 'en', 'invalid', '')

    def test_single_source_lookup_does_not_require_selection(self):
        dot, _warning = webapp.ancestry_dot('modren', 'enm')
        self.assertIn('rankdir=TB', dot)
        self.assertIn('modren', dot)


class WebAppRootGlossTests(unittest.TestCase):
    """Choosing between entries that share (lang, word, etym_id) must show
    the selected entry's own gloss on the root node (the de:Zeit bug: noun
    vs surname, both etym_id 'time', both with identical edges)."""

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tempdir.name, 'etym.db')
        dump = os.path.join(self.tempdir.name, 'zeit_dump.jsonl')
        lines = [
            {'word': 'Zeit', 'lang': 'German', 'lang_code': 'de',
             'pos': 'noun',
             'senses': [{'glosses': ['time (as a concept)']}],
             'etymology_templates': [
                 {'name': 'etymon',
                  'args': {'1': 'de', 'id': 'time', '2': ':inh',
                           '3': 'gmh:zit<id:time>'}}]},
            {'word': 'Zeit', 'lang': 'German', 'lang_code': 'de',
             'pos': 'name',
             'senses': [{'glosses': ['a surname']}],
             'etymology_templates': [
                 {'name': 'etymon',
                  'args': {'1': 'de', 'id': 'time', '2': ':inh',
                           '3': 'gmh:zit<id:time>'}}]},
            {'word': 'zit', 'lang': 'Middle High German', 'lang_code': 'gmh',
             'pos': 'noun',
             'senses': [{'glosses': ['time']}],
             'etymology_templates': []},
        ]
        with open(dump, 'w', encoding='utf-8') as f:
            for obj in lines:
                f.write(json.dumps(obj, ensure_ascii=False) + '\n')
        etylearn.cmd_build(SimpleNamespace(dump=dump, db=self.db, limit=0))
        self.old_db_path = webapp.DB_PATH
        webapp.DB_PATH = self.db

    def tearDown(self):
        webapp.DB_PATH = self.old_db_path
        self.tempdir.cleanup()

    def test_shared_etym_id_choice_shows_selected_rows_gloss(self):
        with self.assertRaises(webapp.AmbiguousEntryError) as raised:
            webapp.ancestry_data('Zeit', 'de')
        candidates = raised.exception.candidates
        self.assertEqual([c['pos'] for c in candidates], ['noun', 'name'])
        self.assertEqual(candidates[0]['etym_id'], candidates[1]['etym_id'])

        noun = webapp.ancestry_data(
            'Zeit', 'de', candidates[0]['source_id'], candidates[0]['etym_id'])
        self.assertIn('time (as a concept)', noun['dot'])
        self.assertNotIn('a surname', noun['dot'])

        name = webapp.ancestry_data(
            'Zeit', 'de', candidates[1]['source_id'], candidates[1]['etym_id'])
        self.assertIn('a surname', name['dot'])
        self.assertNotIn('time (as a concept)', name['dot'])

        # The two choices must produce different graphs.
        self.assertNotEqual(noun['dot'], name['dot'])

    def test_selected_row_without_gloss_shows_no_root_gloss(self):
        # An empty gloss on the selected row must not fall back to another
        # row's gloss for the shared node.
        with self.assertRaises(webapp.AmbiguousEntryError) as raised:
            webapp.ancestry_data('Zeit', 'de')
        candidates = raised.exception.candidates
        conn = etylearn.open_db(self.db)
        try:
            conn.execute(
                "UPDATE entries SET gloss = '' WHERE source_id = ?",
                (candidates[0]['source_id'],))
            conn.commit()
        finally:
            conn.close()
        data = webapp.ancestry_data(
            'Zeit', 'de', candidates[0]['source_id'], candidates[0]['etym_id'])
        root_line = [l for l in data['dot'].split('\n')
                     if l.strip().startswith('"Zeit_')]
        self.assertEqual(len(root_line), 1)
        self.assertNotIn('a surname', root_line[0])
        self.assertNotIn('time (as a concept)', root_line[0])


class WiktionaryUrlTests(unittest.TestCase):
    def setUp(self):
        self.langs = {
            'en': 'English',
            'enm': 'Middle English',
            'ang': 'Old English',
            'gmw-pro': 'Proto-West Germanic',
            'ine-pro': 'Proto-Indo-European',
            'gem-pro': 'Proto-Germanic',
        }

    def test_regular_word(self):
        self.assertEqual(
            etylearn.wiktionary_url('en', 'mother', self.langs),
            'https://en.wiktionary.org/wiki/mother')

    def test_regular_word_with_diacritics(self):
        self.assertEqual(
            etylearn.wiktionary_url('ang', 'mōdor', self.langs),
            'https://en.wiktionary.org/wiki/m%C5%8Ddor')

    def test_reconstructed_word(self):
        self.assertEqual(
            etylearn.wiktionary_url('gem-pro', 'muþraz', self.langs),
            'https://en.wiktionary.org/wiki/'
            'Reconstruction:Proto-Germanic/mu%C3%BEraz')

    def test_reconstructed_word_multi_word_lang_name(self):
        self.assertEqual(
            etylearn.wiktionary_url('gmw-pro', 'mōder', self.langs),
            'https://en.wiktionary.org/wiki/'
            'Reconstruction:Proto-West_Germanic/m%C5%8Dder')

    def test_reconstructed_word_unknown_lang(self):
        self.assertEqual(
            etylearn.wiktionary_url('xyz-pro', 'foo', self.langs),
            'https://en.wiktionary.org/wiki/Reconstruction:xyz-pro/foo')

    def test_word_with_special_chars(self):
        self.assertEqual(
            etylearn.wiktionary_url('ine-pro', 'ph₂tḗr', self.langs),
            'https://en.wiktionary.org/wiki/'
            'Reconstruction:Proto-Indo-European/ph%E2%82%82t%E1%B8%97r')

    def test_word_with_hyphen(self):
        self.assertEqual(
            etylearn.wiktionary_url('enm', '-en', self.langs),
            'https://en.wiktionary.org/wiki/-en')


class EtyExtractionTests(unittest.TestCase):
    """Shape C: ety/etymon etymology-tree templates."""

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
        self.assertEqual(edges, [('en', 'dictionary', 'enm', 'dixionare', 'affix-base', None)])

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

    def test_etymon_bare_arg2_defaults_to_derived(self):
        # {{etymon|la|decem}} has no colon relation; Wiktionary treats the
        # bare etymon as derived and arg 2 as the parent component.
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'la', '2': 'decem<id:ten>'}}], word='December', lang='la')
        self.assertEqual(edges, [
            ('la', 'December', 'la', 'decem', 'derived', None)])

    def test_eh2_bare_arg2_preserves_child_and_parent_ids(self):
        obj = {'word': '-éh₂', 'lang_code': 'ine-pro', 'etymology_templates': [
            {'name': 'ety', 'args': {
                '1': 'ine-pro', 'id': 'collective nouns',
                '2': '*-h₂<id:collective nouns><pos:suffix originally used to form collective nouns>'},
            }]}
        entry_ids, edges = etylearn.extract_entry(obj)
        self.assertEqual(entry_ids, ['collective nouns'])
        self.assertEqual(edges, [
            ('ine-pro', '-éh₂', 'collective nouns',
             'ine-pro', '-h₂', 'collective nouns', 'derived', None)])

    def test_bare_arg2_extracts_consecutive_components(self):
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'en', '2': 'net<id:mesh>', '3': 'work<id:employment>'}}],
            word='network', lang='en')
        self.assertEqual(edges, [
            ('en', 'network', 'en', 'net', 'derived', None),
            ('en', 'network', 'en', 'work', 'derived', None)])

    def test_bare_arg2_stops_at_next_relation_marker(self):
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'en', '2': 'ice', '3': ':pcal', '4': 'nl:ijsberg'}}],
            word='iceberg', lang='en')
        self.assertEqual(edges, [
            ('en', 'iceberg', 'en', 'ice', 'derived', None)])

    def test_bare_arg2_inline_ety_direct_term_recovered(self):
        # Nested inline etymology (Module:etymon tree notation) must not
        # break the component loop: the direct term is recovered (user spec
        # 2027-01-02). Without a resolver no fallback edges are emitted.
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'la', '2': '*anterus<ety:inh<ine-pro:*h₂énteros>>'}}],
            word='anterior', lang='la')
        self.assertEqual(edges, [
            ('la', 'anterior', 'la', 'anterus', 'derived', None)])

    def test_colon_rel_inline_ety_direct_term_recovered(self):
        # Same nested serialization but with colon-prefixed :rel in arg 2.
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'la', '2': ':inh',
            '3': 'itc-pro:*akʷā<ety:inh<ine-pro:*h₂ékʷeh₂<id:water>>>'}}],
            word='aqua', lang='la')
        self.assertEqual(edges, [
            ('la', 'aqua', 'itc-pro', 'akʷā', 'inherited', None)])

    def test_list_serialization_artifact_still_skipped(self):
        # Python-like list serializations remain unreliable word references.
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'la', '2': ':inh', '3': "['anterus', 'anterus']"}}],
            word='anterior', lang='la')
        self.assertEqual(edges, [])

    def test_unbalanced_bracket_artifact_still_skipped(self):
        # Unbalanced brackets leave residual artifacts; the component loop
        # still stops there instead of turning them into graph nodes.
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'la', '2': ':inh', '3': 'la:foo<ety:inh<ine-pro:x'}}],
            word='anterior', lang='la')
        self.assertEqual(edges, [])

    def test_colon_rel_clean_component_still_extracted(self):
        # Well-formed colon-prefixed etymon still produces edges.
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'en', '2': ':inh', '3': 'enm:fader<id:father>'}}],
            word='father', lang='en')
        self.assertEqual(edges, [
            ('en', 'father', 'enm', 'fader', 'inherited', None)])

    def test_ety_missing_arg2_does_not_use_arg3(self):
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'en', '3': 'enm:foo'}}], word='foo', lang='en')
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
            ('en', 'nonsense', 'en', 'sense', 'affix-base', None),
        ])

    def test_shape_a_single_empty_arg3_falls_back_to_arg4(self):
        # Wiktionary editors sometimes leave arg 3 blank and put the
        # parent word in arg 4 (e.g. heteroclitic *sh₂wen- for en:sun)
        edges = self.extract([{'name': 'inh', 'args': {
            '1': 'en', '2': 'ine-pro', '3': '', '4': '*sh₂wen-'}}],
            word='sun', lang='en')
        self.assertEqual(edges, [
            ('en', 'sun', 'ine-pro', 'sh₂wen-', 'inherited', None)])

    def test_shape_a_single_empty_arg3_no_fallback_still_skipped(self):
        # When arg 3 is empty and no higher arg has a word, still no edge
        edges = self.extract([{'name': 'inh', 'args': {
            '1': 'en', '2': 'ine-pro', '3': ''}}],
            word='sun', lang='en')
        self.assertEqual(edges, [])

    def test_shape_a_single_arg3_present_arg4_ignored(self):
        # When arg 3 has a word, arg 4 is NOT used as a fallback
        edges = self.extract([{'name': 'der', 'args': {
            '1': 'en', '2': 'ine-pro', '3': '*sóh₂wl̥', '4': '*sh₂wen-'}}],
            word='sun', lang='en')
        self.assertEqual(edges, [
            ('en', 'sun', 'ine-pro', 'sóh₂wl̥', 'derived', None)])

    def test_ety_af_multi_component_extracts_all(self):
        # {{etymon|ine-pro|:af|*peh₂-|*-tḗr}} — both components are direct parents
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'ine-pro', 'id': 'father', '2': ':af',
            '3': '*peh₂-<id:protect><unc:1>',
            '4': '*-tḗr<id:agent noun>', 'pos': 'word'}}],
            word='ph₂tḗr', lang='ine-pro')
        self.assertEqual(edges, [
            ('ine-pro', 'ph₂tḗr', 'ine-pro', 'peh₂-', 'affix-base', None),
            ('ine-pro', 'ph₂tḗr', 'ine-pro', '-tḗr', 'affix', None),
        ])

    def test_ety_af_stops_at_colon_rel(self):
        # args 4 starts a new ':afeq' tree group — only args 3 is a direct parent
        edges = self.extract([{'name': 'ety', 'args': {
            '1': 'en', '2': ':af<surf>', '3': 'enm:dixionare<id:dictionary>',
            '4': ':afeq', '5': 'diction', '6': '-ary', 'tree': '1'}}],
            word='dictionary')
        self.assertEqual(edges, [
            ('en', 'dictionary', 'enm', 'dixionare', 'affix-base', None)])

    def test_ety_explicit_affix_roles(self):
        edges = self.extract([
            {'name': 'etymon', 'args': {
                '1': 'en', '2': ':suffix', '3': 'do', '4': '-ing'}},
            {'name': 'etymon', 'args': {
                '1': 'en', '2': ':prefix', '3': 'un-', '4': 'do'}},
        ], word='word')
        self.assertEqual(edges, [
            ('en', 'word', 'en', 'do', 'suffix-base', None),
            ('en', 'word', 'en', '-ing', 'suffix', None),
            ('en', 'word', 'en', 'un-', 'prefix', None),
            ('en', 'word', 'en', 'do', 'prefix-base', None),
        ])

    def test_ety_com_multi_component(self):
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'en', 'id': 'compound', '2': ':com',
            '3': 'mother', '4': 'fucker'}}],
            word='motherfucker', lang='en')
        self.assertEqual(edges, [
            ('en', 'motherfucker', 'en', 'mother', 'compound', None),
            ('en', 'motherfucker', 'en', 'fucker', 'compound', None),
        ])

    def test_ety_inh_single_parent_unchanged(self):
        # Single-parent relations still extract only args 3
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'en', 'id': 'male parent', '2': ':inh',
            '3': 'enm:fader<id:father>', 'tree': '1'}}],
            word='father', lang='en')
        self.assertEqual(edges, [
            ('en', 'father', 'enm', 'fader', 'inherited', None)])


class InlineEtymologyFallbackTests(unittest.TestCase):
    """Inline <ety:...> etymologies on ety/etymon term args (Module:etymon
    tree notation, written in the wikitext): direct-term recovery plus a
    fallback walk when the direct term does not resolve to an entry (user
    spec 2027-01-02, itc-pro:hendō -> ine-pro:gʰed-). Fallback edges carry
    the INLINE keyword's rel; chains through resolvable terms stay with
    that entry's own templates (star-style)."""

    def extract(self, templates, word='hendō', lang='itc-pro', resolve=None):
        obj = {'word': word, 'lang_code': lang,
               'etymology_templates': templates}
        return etylearn.extract_entry(obj, resolve)[1]

    @staticmethod
    def resolver(entries):
        """entries: {(lang, word): [etym_id, ...]} -> resolve callable."""
        lookup = {}
        for (lang, word), ids in entries.items():
            lookup[(lang, word)] = [
                (i + 1, 'noun', '', etym_id, False)
                for i, etym_id in enumerate(ids)]

        def resolve(plang, pword, pid):
            return etylearn._resolve_parent_at_build(lookup, plang, pword, pid)
        return resolve

    HENDO_TEMPLATE = {'name': 'etymon', 'args': {
        '1': 'itc-pro', '2': ':inh',
        '3': 'ine-pro:<alt:*gʰnédti><ety:af<*gʰed-><*-né-><*-ti<id:verb>>>'}}

    def test_hendo_shape_fallback_edges(self):
        # The user-reported case: empty direct term (alt form only), inline
        # af-tree whose cells resolve; <id:verb> disambiguates -ti.
        resolve = self.resolver({
            ('ine-pro', 'gʰed-'): ['find'],
            ('ine-pro', '-né-'): ['nasal infix'],
            ('ine-pro', '-ti'): ['adverb', 'verb'],
        })
        edges = self.extract([self.HENDO_TEMPLATE], resolve=resolve)
        self.assertEqual(edges, [
            ('itc-pro', 'hendō', '', 'ine-pro', 'gʰed-', '', 'affix-base', None),
            ('itc-pro', 'hendō', '', 'ine-pro', '-né-', '', 'affix', None),
            ('itc-pro', 'hendō', '', 'ine-pro', '-ti', 'verb', 'affix', None),
            # direct edge via the alt form (dangles at build: no entry)
            ('itc-pro', 'hendō', '', 'ine-pro', 'gʰnédti', '', 'inherited', None),
        ])

    def test_no_resolver_no_fallback_edges(self):
        # Pure extraction (resolve=None) keeps direct edges only.
        edges = self.extract([self.HENDO_TEMPLATE])
        self.assertEqual(edges, [
            ('itc-pro', 'hendō', '', 'ine-pro', 'gʰnédti', '', 'inherited', None),
        ])

    def test_direct_term_resolves_no_fallback(self):
        # fr:minute shape: direct term resolves -> inline etymology NOT
        # flattened (star-style: the parent's own templates continue).
        resolve = self.resolver({
            ('fro', 'minute'): [''],
            ('la', 'minūtus'): [''],
        })
        edges = self.extract([{'name': 'ety', 'args': {
            '1': 'fr', '2': ':inh',
            '3': 'fro:minute<ety:lbor<la:minūtus<alt:minūta>>>'}}],
            word='minute', lang='fr', resolve=resolve)
        self.assertEqual(edges, [
            ('fr', 'minute', '', 'fro', 'minute', '', 'inherited', None),
        ])

    def test_direct_term_unresolvable_word_present_fallback(self):
        # en:December shape: direct term has a word but no entry -> fallback
        # edge with the inline keyword rel (bor -> borrowed).
        resolve = self.resolver({('fro', 'decembre'): ['']})
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'en', '2': ':inh',
            '3': 'enm:December<ety:bor<fro:decembre>>'}}],
            word='December', lang='en', resolve=resolve)
        self.assertEqual(edges, [
            ('en', 'December', '', 'fro', 'decembre', '', 'borrowed', None),
            ('en', 'December', '', 'enm', 'December', '', 'inherited', None),
        ])

    def test_nested_chain_stops_at_first_resolvable(self):
        # en:January shape: 3-level nested chain; only the deepest term has
        # an entry -> one edge to it, with the innermost keyword's rel.
        resolve = self.resolver({('la', 'Iānuārius'): ['']})
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'en', '2': ':inh',
            '3': 'enm:Januarie<ety:from<Janevere<ety:bor<xno:genever'
                 '<ety:der<la:Iānuārius>>>>>>'}}],
            word='January', lang='en', resolve=resolve)
        self.assertEqual(edges, [
            ('en', 'January', '', 'la', 'Iānuārius', '', 'derived', None),
            ('en', 'January', '', 'enm', 'Januarie', '', 'inherited', None),
        ])

    def test_unmapped_inline_keyword_yields_no_fallback(self):
        resolve = self.resolver({('la', 'bar'): ['']})
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'en', '2': ':inh', '3': 'enm:foo<ety:redup<la:bar>>'}}],
            word='foo', lang='en', resolve=resolve)
        self.assertEqual(edges, [
            ('en', 'foo', '', 'enm', 'foo', '', 'inherited', None),
        ])

    def test_self_reference_cell_skipped(self):
        resolve = self.resolver({('ine-pro', 'x'): ['']})
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'itc-pro', '2': ':inh',
            '3': 'ine-pro:x<ety:inh<itc-pro:hendō>>'}}], resolve=resolve)
        self.assertEqual(edges, [
            ('itc-pro', 'hendō', '', 'ine-pro', 'x', '', 'inherited', None),
        ])

    def test_unresolvable_leaf_without_nested_ety_is_dead_end(self):
        resolve = self.resolver({})
        edges = self.extract([{'name': 'etymon', 'args': {
            '1': 'en', '2': ':inh', '3': 'enm:foo<ety:inh<ang:bar>>'}}],
            word='foo', lang='en', resolve=resolve)
        self.assertEqual(edges, [
            ('en', 'foo', '', 'enm', 'foo', '', 'inherited', None),
        ])


class InlineEtymologyBuildTests(unittest.TestCase):
    """End-to-end: cmd_build wires the pass-2 resolver so inline-etymology
    fallback edges are resolved and stored (user spec 2027-01-02)."""

    def test_hendo_fallback_edges_stored(self):
        lines = [
            {'word': 'gʰed-', 'lang': 'Proto-Indo-European',
             'lang_code': 'ine-pro', 'pos': 'root',
             'senses': [{'glosses': ['to find; to hold']}],
             'etymology_templates': [
                 {'name': 'etymon', 'args': {'1': 'ine-pro', 'id': 'find'}}]},
            {'word': '-né-', 'lang': 'Proto-Indo-European',
             'lang_code': 'ine-pro', 'pos': 'infix',
             'senses': [{'glosses': ['nasal infix']}],
             'etymology_templates': [
                 {'name': 'etymon', 'args': {'1': 'ine-pro',
                                             'id': 'nasal infix'}}]},
            {'word': '-ti', 'lang': 'Proto-Indo-European',
             'lang_code': 'ine-pro', 'pos': 'suffix',
             'senses': [{'glosses': ['adverbial suffix']}],
             'etymology_templates': [
                 {'name': 'etymon', 'args': {'1': 'ine-pro', 'id': 'adverb'}}]},
            {'word': '-ti', 'lang': 'Proto-Indo-European',
             'lang_code': 'ine-pro', 'pos': 'suffix',
             'senses': [{'glosses': ['verb former']}],
             'etymology_templates': [
                 {'name': 'etymon', 'args': {'1': 'ine-pro', 'id': 'verb'}}]},
            {'word': 'hendō', 'lang': 'Proto-Italic', 'lang_code': 'itc-pro',
             'pos': 'verb', 'senses': [{'glosses': ['to hold']}],
             'etymology_templates': [
                 {'name': 'etymon', 'args': {
                     '1': 'itc-pro', '2': ':inh',
                     '3': 'ine-pro:<alt:*gʰnédti><ety:af<*gʰed-><*-né->'
                          '<*-ti<id:verb>>>'}},
                 {'name': 'inh', 'args': {
                     '1': 'itc-pro', '2': 'ine-pro', '3': '',
                     '4': '*gʰ-né-d-ti'}}]},
        ]
        with tempfile.TemporaryDirectory() as directory:
            dump = os.path.join(directory, 'dump.jsonl')
            db = os.path.join(directory, 'etym.db')
            with open(dump, 'w', encoding='utf-8') as f:
                for obj in lines:
                    f.write(json.dumps(obj, ensure_ascii=False) + '\n')
            etylearn.cmd_build(SimpleNamespace(dump=dump, db=db, limit=0))
            conn = etylearn.open_db(db)
            try:
                hid = conn.execute(
                    "SELECT source_id FROM entries WHERE lang='itc-pro' "
                    "AND word='hendō'").fetchone()[0]
                rows = list(conn.execute(
                    'SELECT parent_source_id, rel FROM edges '
                    'WHERE child_source_id=?', (hid,)))
                display = etylearn.get_entry_display(
                    conn, [r[0] for r in rows])
                got = sorted((display[r[0]][1], display[r[0]][3], r[1])
                             for r in rows)
            finally:
                conn.close()
        # (word, etym_id, rel) of each stored parent; the dangling direct
        # refs (gʰnédti alt form, gʰ-né-d-ti inh arg 4) are NOT stored.
        self.assertEqual(got, [
            ('-né-', 'nasal infix', 'affix'),
            ('-ti', 'verb', 'affix'),
            ('gʰed-', 'find', 'affix-base'),
        ])


class ShapeBAffixTests(unittest.TestCase):
    """Shape B affix templates and component roles."""

    def extract(self, templates, word='test', lang='en'):
        obj = {'word': word, 'lang_code': lang, 'etymology_templates': templates}
        return etylearn.extract_edges(obj)

    def test_suffix_two_components(self):
        edges = self.extract([{'name': 'suffix', 'args': {
            '1': 'ine-pro', '2': '*peh₂-',
            '3': '*-tḗr', 't1': 'to protect, shepherd',
            'pos2': 'agentive nominal suffix'}}],
            word='ph₂tḗr', lang='ine-pro')
        # t1 gloss applies to all edges from the template (existing SHAPE_B behavior)
        self.assertEqual(edges, [
            ('ine-pro', 'ph₂tḗr', 'ine-pro', 'peh₂-', 'suffix-base', 'to protect, shepherd'),
            ('ine-pro', 'ph₂tḗr', 'ine-pro', '-tḗr', 'suffix', 'to protect, shepherd'),
        ])

    def test_suffix_empty_base(self):
        # {{suffix|ine-pro||*-trom}} — empty base, only suffix edge
        edges = self.extract([{'name': 'suffix', 'args': {
            '1': 'ine-pro', '2': '', '3': '*-trom'}}],
            word='múHtrom', lang='ine-pro')
        self.assertEqual(edges, [
            ('ine-pro', 'múHtrom', 'ine-pro', '-trom', 'suffix', None),
        ])

    def test_suf_template(self):
        edges = self.extract([{'name': 'suf', 'args': {
            '1': 'ine-pro', '2': '*h₂eh₁-',
            '3': '*-tḗr', 'alt2': '*-tēr'}}],
            word='h₂eh₁ter-', lang='ine-pro')
        self.assertEqual(edges, [
            ('ine-pro', 'h₂eh₁ter-', 'ine-pro', 'h₂eh₁-', 'suffix-base', None),
            ('ine-pro', 'h₂eh₁ter-', 'ine-pro', '-tḗr', 'suffix', None),
        ])

    def test_prefix_template(self):
        edges = self.extract([{'name': 'prefix', 'args': {
            '1': 'en', '2': 'un-', '3': 'happy'}}],
            word='unhappy', lang='en')
        self.assertEqual(edges, [
            ('en', 'unhappy', 'en', 'un-', 'prefix', None),
            ('en', 'unhappy', 'en', 'happy', 'prefix-base', None),
        ])

    def test_pref_template(self):
        edges = self.extract([{'name': 'pref', 'args': {
            '1': 'en', '2': 'un-', '3': 'happy'}}],
            word='unhappy', lang='en')
        self.assertEqual(edges, [
            ('en', 'unhappy', 'en', 'un-', 'prefix', None),
            ('en', 'unhappy', 'en', 'happy', 'prefix-base', None),
        ])

    def test_confix_template(self):
        edges = self.extract([{'name': 'confix', 'args': {
            '1': 'en', '2': 'en-', '3': 'light', '4': '-en'}}],
            word='enlighten', lang='en')
        self.assertEqual(edges, [
            ('en', 'enlighten', 'en', 'en-', 'confix', None),
            ('en', 'enlighten', 'en', 'light', 'confix-base', None),
            ('en', 'enlighten', 'en', '-en', 'confix', None),
        ])

    def test_confix_without_base(self):
        edges = self.extract([{'name': 'confix', 'args': {
            '1': 'en', '2': 'neuro-', '3': '-genic'}}],
            word='neurogenic', lang='en')
        self.assertEqual(edges, [
            ('en', 'neurogenic', 'en', 'neuro-', 'confix', None),
            ('en', 'neurogenic', 'en', '-genic', 'confix', None),
        ])

    def test_generic_affix_type_overrides(self):
        arg_variants = [
            {'1': 'en', '2': 'pre-', '3': 'base-<type:root>', '4': '-ness'},
            {'1': 'en', '2': 'pre-', '3': 'base-', '4': '-ness', 'type2': 'root'},
        ]
        for args in arg_variants:
            with self.subTest(args=args):
                edges = self.extract([{'name': 'af', 'args': args}],
                                     word='prebase-ness', lang='en')
                self.assertEqual(edges, [
                    ('en', 'prebase-ness', 'en', 'pre-', 'affix', None),
                    ('en', 'prebase-ness', 'en', 'base-', 'affix-base', None),
                    ('en', 'prebase-ness', 'en', '-ness', 'affix', None),
                ])

    def test_generic_affix_with_only_an_affix_keeps_affix_role(self):
        edges = self.extract([{'name': 'af', 'args': {
            '1': 'ine-pro', '2': '*-tḗr'}}],
            word='méh₂tēr', lang='ine-pro')
        self.assertEqual(edges, [
            ('ine-pro', 'méh₂tēr', 'ine-pro', '-tḗr', 'affix', None),
        ])

    def test_generic_affix_without_affixes_marks_all_components_as_bases(self):
        edges = self.extract([{'name': 'af', 'args': {
            '1': 'en', '2': 'volley', '3': 'ball'}}],
            word='volleyball', lang='en')
        self.assertEqual(edges, [
            ('en', 'volleyball', 'en', 'volley', 'affix-base', None),
            ('en', 'volleyball', 'en', 'ball', 'affix-base', None),
        ])

    def test_suffix_with_id2(self):
        # id2 parameter identifies the suffix component's etymology
        obj = {'word': 'h₂eh₁ter-', 'lang_code': 'ine-pro', 'etymology_templates': [
            {'name': 'suf', 'args': {
                '1': 'ine-pro', '2': '*h₂eh₁-',
                '3': '*-tḗr', 'id2': 'agent noun'}}]}
        entry_ids, edges = etylearn.extract_entry(obj)
        self.assertEqual(entry_ids, [])
        self.assertEqual(edges, [
            ('ine-pro', 'h₂eh₁ter-', '', 'ine-pro', 'h₂eh₁-', '', 'suffix-base', None),
            ('ine-pro', 'h₂eh₁ter-', '', 'ine-pro', '-tḗr', 'agent noun', 'suffix', None),
        ])


class EtymologyIdTests(unittest.TestCase):
    def test_ety_id_identifies_child_and_inline_id_identifies_parent(self):
        obj = {'word': 'father', 'lang_code': 'en', 'etymology_templates': [
            {'name': 'etymon', 'args': {
                '1': 'en', 'id': 'male parent', '2': ':inh',
                '3': 'enm:fader<id:father>'}}]}
        entry_ids, edges = etylearn.extract_entry(obj)
        self.assertEqual(entry_ids, ['male parent'])
        self.assertEqual(edges, [
            ('en', 'father', 'male parent',
             'enm', 'fader', 'father', 'inherited', None)])

    def test_affix_id2_identifies_second_component(self):
        obj = {'word': 'modren', 'lang_code': 'enm', 'etymology_templates': [
            {'name': 'af', 'args': {
                '1': 'enm', '2': 'moder', '3': '-en', 'id2': 'noun plural'}}]}
        entry_ids, edges = etylearn.extract_entry(obj)
        self.assertEqual(entry_ids, [])
        self.assertEqual(edges, [
            ('enm', 'modren', '', 'enm', 'moder', '', 'affix-base', None),
            ('enm', 'modren', '', 'enm', '-en', 'noun plural', 'affix', None)])

    def test_multiple_ids_collapse_to_first_main_id(self):
        # One dump line -> one entries row; all edges carry the main ID.
        obj = {'word': '-janą', 'lang_code': 'gem-pro', 'etymology_templates': [
            {'name': 'etymon', 'args': {
                '1': 'gem-pro', 'id': 'denominative', '2': ':inh',
                '3': 'ine-pro:*-yéti<id:intransitive verbs>'}},
            {'name': 'etymon', 'args': {
                '1': 'gem-pro', 'id': 'causative', '2': ':inh',
                '3': 'ine-pro:*-éyeti<id:causative suffix>'}},
            {'name': 'inh', 'args': {
                '1': 'gem-pro', '2': 'ine-pro', '3': '*-éyeti'}}]}
        entry_ids, edges = etylearn.extract_entry(obj)
        self.assertEqual(entry_ids, ['denominative'])
        # One dump line -> one entries row; all edges carry the main ID
        # (entry_storage_ids was removed with the integer-id schema; the
        # child_id on every edge is the storage-level behavior now).
        self.assertEqual([edge[2] for edge in edges],
                         ['denominative', 'denominative', 'denominative'])
        self.assertEqual([edge[5] for edge in edges],
                         ['intransitive verbs', 'causative suffix', ''])

    def test_main_id_skips_idless_templates(self):
        obj = {'word': 'x', 'lang_code': 'en', 'etymology_templates': [
            {'name': 'etymon', 'args': {'1': 'en', '2': ':inh', '3': 'enm:y'}},
            {'name': 'ety', 'args': {'1': 'en', 'id': 'second', '2': ':inh',
                                     '3': 'enm:z'}}]}
        entry_ids, edges = etylearn.extract_entry(obj)
        self.assertEqual(entry_ids, ['second'])
        self.assertEqual([edge[2] for edge in edges], ['second', 'second'])

    def test_main_id_none_when_no_template_id(self):
        obj = {'word': 'x', 'lang_code': 'en', 'etymology_templates': [
            {'name': 'etymon', 'args': {'1': 'en', '2': ':inh', '3': 'enm:y'}}]}
        entry_ids, edges = etylearn.extract_entry(obj)
        self.assertEqual(entry_ids, [])
        self.assertEqual([edge[2] for edge in edges], [''])

    def test_main_id_first_template_wins_like_own_section(self):
        # -éh₂ line 1 shape: own-section template first (ety collective nouns),
        # other sections' templates after -> main ID is the own section's.
        obj = {'word': '-éh₂', 'lang_code': 'ine-pro', 'etymology_templates': [
            {'name': 'ety', 'args': {'1': 'ine-pro', 'id': 'collective nouns',
                                     '2': ':inh', '3': 'ine-pro:*-h₂'}},
            {'name': 'etymon', 'args': {'1': 'ine-pro', 'id': 'o-grade',
                                        '2': ':inh', '3': 'ine-pro:*-h₂'}},
            {'name': 'etymon', 'args': {'1': 'ine-pro', 'id': 'zero-grade'}}]}
        entry_ids, edges = etylearn.extract_entry(obj)
        self.assertEqual(entry_ids, ['collective nouns'])
        self.assertEqual(etylearn.main_entry_id(obj), 'collective nouns')

    def test_modren_follows_only_the_referenced_suffix_etymology(self):
        dump = os.path.join(os.path.dirname(__file__), 'input', 'data.lite.jsonl')
        with tempfile.TemporaryDirectory() as directory:
            db = os.path.join(directory, 'etym.db')
            etylearn.cmd_build(SimpleNamespace(dump=dump, db=db, limit=0))
            conn = etylearn.open_db(db)
            try:
                ids = etylearn.find_entry_source_ids(conn, 'enm', 'modren')
                order, edges = etylearn.bfs_ancestry(conn, ids, 40, 400)
                display = etylearn.get_entry_display(conn, order)
            finally:
                conn.close()
        # display: source_id -> (lang, word, pos, etym_id, gloss)
        modren_sid = ids[0]
        en_nodes = [s for s in order if display[s][:2] == ('enm', '-en')]
        an_nodes = [s for s in order if display[s][:2] == ('ang', '-an')]
        # Only the referenced suffix etymologies are reachable, one node each.
        self.assertEqual([display[s][:4] for s in en_nodes],
                         [('enm', '-en', 'suffix', 'noun plural')])
        self.assertEqual([display[s][:4] for s in an_nodes],
                         [('ang', '-an', 'suffix', 'n-stem')])
        en_sid, an_sid = en_nodes[0], an_nodes[0]
        moder_sid = next(s for s in order
                         if display[s][:2] == ('enm', 'moder'))
        self.assertIn((moder_sid, modren_sid, 'affix-base'), edges)
        self.assertIn((en_sid, modren_sid, 'affix'), edges)
        self.assertIn((an_sid, en_sid, 'inherited'), edges)


class FullGlossTests(unittest.TestCase):
    """extract_full_gloss: concatenated senses[].glosses[] with numbering."""

    def test_no_senses_returns_empty(self):
        self.assertEqual(etylearn.extract_full_gloss({}), '')
        self.assertEqual(etylearn.extract_full_gloss({'senses': []}), '')

    def test_senses_without_glosses_returns_empty(self):
        obj = {'senses': [{'form_of': [{'word': 'x'}]}, {}]}
        self.assertEqual(etylearn.extract_full_gloss(obj), '')

    def test_single_gloss_returned_as_is(self):
        obj = {'senses': [{'glosses': ['a male parent']}]}
        self.assertEqual(etylearn.extract_full_gloss(obj), 'a male parent')

    def test_multiple_glosses_in_one_sense_are_numbered(self):
        obj = {'senses': [{'glosses': ['first meaning', 'second meaning']}]}
        self.assertEqual(etylearn.extract_full_gloss(obj),
                         '1. first meaning; 2. second meaning')

    def test_glosses_across_multiple_senses_are_numbered(self):
        obj = {'senses': [
            {'glosses': ['a male parent']},
            {'glosses': ['a father figure', 'a priest']},
            {'glosses': ['to sire']},
        ]}
        self.assertEqual(
            etylearn.extract_full_gloss(obj),
            '1. a male parent; 2. a father figure; 3. a priest; 4. to sire')

    def test_empty_and_whitespace_glosses_skipped(self):
        obj = {'senses': [
            {'glosses': ['', '  ', 'real gloss']},
            {'glosses': [None, 42, 'another']},
        ]}
        self.assertEqual(etylearn.extract_full_gloss(obj),
                         '1. real gloss; 2. another')

    def test_non_dict_senses_skipped(self):
        obj = {'senses': ['not a dict', {'glosses': ['valid']}, None]}
        self.assertEqual(etylearn.extract_full_gloss(obj), 'valid')

    def test_gloss_column_populated_in_built_db(self):
        dump = os.path.join(os.path.dirname(__file__), 'input', 'data.lite.jsonl')
        with tempfile.TemporaryDirectory() as directory:
            db = os.path.join(directory, 'etym.db')
            etylearn.cmd_build(SimpleNamespace(dump=dump, db=db, limit=0))
            conn = etylearn.open_db(db)
            try:
                rows = list(conn.execute(
                    "SELECT word, gloss FROM entries WHERE lang = 'en' "
                    "AND word IN ('sky', 'mother') ORDER BY word, source_id"))
            finally:
                conn.close()
        self.assertTrue(rows)
        for word, gloss in rows:
            self.assertTrue(gloss, f'{word} has empty gloss')
        sky = [g for w, g in rows if w == 'sky']
        self.assertTrue(any(g.startswith('1. ') for g in sky),
                        f'sky should have numbered glosses, got: {sky}')


class GraphvizGlossTests(unittest.TestCase):
    """format_gloss_for_label and emit_dot gloss display."""

    def test_format_empty_gloss(self):
        self.assertEqual(etylearn.format_gloss_for_label(''), '')
        self.assertEqual(etylearn.format_gloss_for_label(None), '')

    def test_format_short_gloss_no_wrap(self):
        self.assertEqual(etylearn.format_gloss_for_label('a male parent'),
                         'a male parent')

    def test_format_long_gloss_truncated_at_50(self):
        gloss = ('The atmosphere above a given point, especially as visible '
                 'from the surface of the Earth as the place where the sun, '
                 'moon, stars, and clouds are seen.')
        result = etylearn.format_gloss_for_label(gloss)
        text = result.replace('\n', ' ')
        self.assertLessEqual(len(text), 51)  # 50 + ellipsis
        self.assertTrue(result.endswith('…') or '…' in result)

    def test_format_wraps_at_25_chars(self):
        gloss = 'one two three four five six seven eight nine ten eleven'
        result = etylearn.format_gloss_for_label(gloss)
        lines = result.split('\n')
        for line in lines:
            self.assertLessEqual(len(line), 25, f'line too long: {line!r}')

    def test_format_wraps_at_word_boundary(self):
        gloss = 'aaa bbb ccc ddd eee fff ggg hhh iii jjj kkk'
        result = etylearn.format_gloss_for_label(gloss)
        lines = result.split('\n')
        # Each line should contain whole words (no partial words)
        for line in lines:
            for word in line.split():
                self.assertIn(word, gloss)

    def test_format_multi_line_output(self):
        gloss = ('1. The atmosphere above a given point; '
                 '2. The sky visible from somewhere')
        result = etylearn.format_gloss_for_label(gloss)
        self.assertIn('\n', result)

    def test_emit_dot_without_conn_no_gloss(self):
        dot = etylearn.emit_dot(1, [1], [], {'en': 'English'})
        self.assertIn('digraph ancestry {', dot)
        self.assertIn('rankdir=TB', dot)
        self.assertNotIn('label=', dot)

    def test_emit_dot_with_conn_shows_gloss(self):
        conn = _make_id_db(
            entries=[(1, 'en', 'sky', 'noun', '',
                      'the atmosphere above the earth')],
            edges=[])
        dot = etylearn.emit_dot(1, [1], [], {'en': 'English'}, conn=conn)
        conn.close()
        self.assertIn('<FONT POINT-SIZE="10">English · noun</FONT>', dot)
        self.assertIn('<FONT POINT-SIZE="16"><B>sky</B></FONT>', dot)
        self.assertIn(
            '<FONT POINT-SIZE="8"><I>the atmosphere above the<BR/>earth</I></FONT>',
            dot)
        svg = etylearn.render_dot_svg(dot)
        self.assertIn('<svg', svg)
        self.assertIn('sky', svg)
        self.assertIn('font-size="16.00"', svg)
        self.assertIn('font-weight="bold"', svg)
        self.assertIn('font-size="8.00"', svg)
        self.assertIn('font-style="italic"', svg)

    def test_emit_dot_gloss_truncated_and_wrapped(self):
        long_gloss = ('The atmosphere above a given point, especially as '
                      'visible from the surface of the Earth')
        conn = _make_id_db(
            entries=[(1, 'en', 'sky', 'noun', '', long_gloss)],
            edges=[])
        dot = etylearn.emit_dot(1, [1], [], {'en': 'English'}, conn=conn)
        conn.close()
        node_line = [l for l in dot.split('\n')
                     if l.strip().startswith('"sky_')]
        self.assertEqual(len(node_line), 1)
        self.assertIn('<FONT POINT-SIZE="8"><I>', node_line[0])
        self.assertIn('<BR/>', node_line[0])
        self.assertIn('…', node_line[0])

    def test_dot_quote_escapes_special_characters(self):
        self.assertEqual(
            etylearn.dot_quote('a"b\\c\nd'), '"a\\"b\\\\c\\nd"')

    def test_emit_dot_escapes_html_label_text(self):
        conn = _make_id_db(
            entries=[(1, 'en', 'a&<b>', 'noun', '', 'x < y & z')], edges=[])
        dot = etylearn.emit_dot(1, [1], [], {'en': 'English'}, conn=conn)
        conn.close()
        self.assertIn('a&amp;&lt;b&gt;', dot)
        self.assertIn('x &lt; y &amp; z', dot)
        self.assertIn('<svg', etylearn.render_dot_svg(dot))

    def test_emit_dot_rejects_invalid_direction(self):
        with self.assertRaisesRegex(ValueError, 'unsupported Graphviz rankdir'):
            etylearn.emit_dot(1, [], [], {}, direction='TD')

    def test_render_dot_svg_rejects_invalid_dot(self):
        with self.assertRaisesRegex(RuntimeError, 'Graphviz dot failed'):
            etylearn.render_dot_svg('digraph { a -> }')

    def test_render_dot_pdf_returns_pdf_bytes(self):
        dot = 'digraph { a -> b; }'
        pdf = etylearn.render_dot_pdf(dot)
        self.assertIsInstance(pdf, bytes)
        self.assertTrue(pdf.startswith(b'%PDF-'),
                        f'expected PDF magic bytes, got {pdf[:20]!r}')

    def test_render_dot_pdf_rejects_invalid_dot(self):
        with self.assertRaisesRegex(RuntimeError, 'Graphviz dot failed'):
            etylearn.render_dot_pdf('digraph { a -> }')

    def test_fetch_glosses_returns_glosses(self):
        conn = _make_id_db(
            entries=[
                (1, 'en', 'sky', 'noun', '', 'the sky above'),
                (2, 'en', 'dog', 'noun', '', ''),
            ],
            edges=[])
        result = etylearn.fetch_glosses(conn, [1, 2, 3])
        conn.close()
        self.assertEqual(result, {1: 'the sky above'})
        # dog has empty gloss -> not included; 3 doesn't exist -> not included


class GraphvizDiscoveryTests(unittest.TestCase):
    """find_dot: PATH first, then well-known install locations (user spec
    2027-01-02 — tests and the webapp PDF endpoint must work even when the
    process was started without Graphviz on PATH)."""

    def setUp(self):
        self._saved = etylearn._dot_exe
        etylearn._dot_exe = None

    def tearDown(self):
        etylearn._dot_exe = self._saved

    def test_find_dot_prefers_path(self):
        with mock.patch('shutil.which', return_value='/usr/bin/dot'):
            self.assertEqual(etylearn.find_dot(), '/usr/bin/dot')

    def test_find_dot_falls_back_to_well_known_paths(self):
        fallback = r'C:\Program Files\Graphviz\bin\dot.exe'
        with mock.patch('shutil.which', return_value=None), \
                mock.patch('os.path.exists',
                           side_effect=lambda p: p == fallback):
            self.assertEqual(etylearn.find_dot(), fallback)

    def test_find_dot_bare_dot_when_nowhere_found(self):
        with mock.patch('shutil.which', return_value=None), \
                mock.patch('os.path.exists', return_value=False):
            self.assertEqual(etylearn.find_dot(), 'dot')

    def test_find_dot_caches(self):
        with mock.patch('shutil.which', return_value='/usr/bin/dot') as which:
            etylearn.find_dot()
            etylearn.find_dot()
            self.assertEqual(which.call_count, 1)

    @unittest.skipUnless(
        os.path.exists(r'C:\Program Files\Graphviz\bin\dot.exe'),
        'Graphviz not installed at the well-known Windows location')
    def test_render_works_without_dot_on_path(self):
        # end-to-end: PATH has no dot, but the fallback location does
        with mock.patch('shutil.which', return_value=None):
            etylearn._dot_exe = None
            svg = etylearn.render_dot_svg('digraph { a -> b; }')
            self.assertIn('<svg', svg)
            pdf = etylearn.render_dot_pdf('digraph { a -> b; }')
            self.assertTrue(pdf.startswith(b'%PDF-'))


class DisambiguationTests(unittest.TestCase):
    """gloss_similarity units + build-time disambiguation end-to-end.

    Query-time disambiguate_parent() was removed in the integer-id schema;
    disambiguation now happens at build time (_disambiguate_at_build, covered
    by BuildTimeDisambiguationTests).
    """

    def test_gloss_similarity_identical(self):
        self.assertEqual(
            etylearn.gloss_similarity('to cut, sever', 'to cut, sever'),
            1.0)

    def test_gloss_similarity_near_identical(self):
        score = etylearn.gloss_similarity(
            'to cut, sever', 'to cut, cut off, sever')
        self.assertGreater(score, 0.5)

    def test_gloss_similarity_no_overlap(self):
        self.assertEqual(
            etylearn.gloss_similarity('brother', 'to draw water, scoop up'),
            0.0)

    def test_gloss_similarity_partial_overlap(self):
        score = etylearn.gloss_similarity(
            'the planet Earth', 'earth')
        self.assertGreater(score, 0.0)

    def test_gloss_similarity_stemming(self):
        # 'forming' -> 'form', 'creates' -> 'creat' vs 'create' -> 'creat'
        score = etylearn.gloss_similarity(
            'Forms agent nouns', 'Forming agent nouns')
        self.assertGreater(score, 0.5)

    def test_gloss_similarity_stopwords_ignored(self):
        score = etylearn.gloss_similarity(
            'the sun', 'sun')
        self.assertEqual(score, 1.0)

    def test_gloss_similarity_empty(self):
        self.assertEqual(etylearn.gloss_similarity('', 'hello'), 0.0)
        self.assertEqual(etylearn.gloss_similarity('hello', ''), 0.0)
        self.assertEqual(etylearn.gloss_similarity('', ''), 0.0)

    def test_disambiguate_gloss_similarity_edge(self):
        # Ported to build-time disambiguation: the edge gloss (not the
        # child gloss) decides between candidates. The other old
        # query-time disambiguate_parent scenarios are covered by
        # BuildTimeDisambiguationTests.
        candidates = [
            (1, 'root', 'to shine, glow light', 'shine'),
            (2, 'root', 'to speak; to say', 'speak'),
        ]
        # Child gloss doesn't help, but edge gloss 'to shine' matches 'shine'
        result = etylearn._disambiguate_at_build(
            candidates, '', 'fireplace; hearth; firepan', 'noun', 'to shine')
        self.assertEqual(result, 1)

    def test_bfs_ancestry_disambiguates(self):
        """End-to-end: build-time disambiguation creates only one edge for
        ambiguous parents."""
        dump = os.path.join(os.path.dirname(__file__), 'input', 'data.lite.jsonl')
        with tempfile.TemporaryDirectory() as directory:
            db = os.path.join(directory, 'etym.db')
            etylearn.cmd_build(SimpleNamespace(dump=dump, db=db, limit=0))
            conn = etylearn.open_db(db)
            try:
                ids = etylearn.find_entry_source_ids(conn, 'ine-pro', 'bʰréh₂tēr')
                order, edges = etylearn.bfs_ancestry(conn, ids, 3, 400)
                display = etylearn.get_entry_display(conn, order)
            finally:
                conn.close()
        # Count edges linking bʰréh₂tēr to -éh₂ variants
        root_sids = set(ids)
        eh2_edges = [e for e in edges
                     if e[1] in root_sids and 'éh₂' in display[e[0]][1]]
        self.assertEqual(len(eh2_edges), 1,
                         f'Expected 1 edge to -éh₂, got {len(eh2_edges)}: {eh2_edges}')


class ExampleWriteTests(unittest.TestCase):
    """make_lite.write_examples: Markdown/Graphviz files + stale cleanup."""

    def setUp(self):
        self.conn = _make_id_db(
            entries=[
                (1, 'enm', 'moder', 'noun', '', ''),
                (2, 'ang', 'modor', 'noun', '', ''),
            ],
            edges=[(1, 2, 'inherited')])
        self.conn.executemany(
            'INSERT INTO langs VALUES (?, ?)',
            [('enm', 'Middle English'), ('ang', 'Old English')])

    def tearDown(self):
        self.conn.close()

    def _add_source_lines(self, lines):
        """Back the in-memory DB with a temp dump of the given (source_id, obj) lines.

        Points entries.line_no/byte_offset at the temp dump and records meta
        dump_path/dump_size; returns the TemporaryDirectory (caller must
        clean up).
        """
        d = tempfile.TemporaryDirectory()
        dump = os.path.join(d.name, 'data.pruned.jsonl')
        with open(dump, 'wb') as f:
            for line_no, (source_id, obj) in enumerate(lines, 1):
                offset = f.tell()
                f.write(json.dumps(obj, ensure_ascii=False).encode('utf-8') + b'\n')
                self.conn.execute(
                    'UPDATE entries SET line_no = ?, byte_offset = ? '
                    'WHERE source_id = ?', (line_no, offset, source_id))
        self.conn.execute('INSERT INTO meta VALUES (?, ?)',
                          ('dump_path', os.path.abspath(dump)))
        self.conn.execute('INSERT INTO meta VALUES (?, ?)',
                          ('dump_size', str(os.path.getsize(dump))))
        self.conn.commit()
        return d

    def test_write_examples_and_stale_removal(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            stale_paths = [os.path.join(d, 'stale_en' + suffix)
                           for suffix in ('.mmd', '.dot', '.svg', '.md')]
            data_dir = os.path.join(d, 'data')
            os.makedirs(data_dir)
            stale_paths.append(os.path.join(data_dir, 'stale_en.svg'))
            for path in stale_paths:
                with open(path, 'w', encoding='utf-8') as f:
                    f.write('stale\n')
            written = make_lite.write_examples(
                self.conn, [{'word': 'moder', 'lang': 'enm'}],
                d, logging.getLogger('test'))
            self.assertEqual(written, ['moder_enm.md'])
            for path in stale_paths:
                self.assertFalse(os.path.exists(path))
            self.assertEqual(sorted(os.listdir(d)), ['data', 'moder_enm.md'])
            self.assertEqual(sorted(os.listdir(data_dir)), ['moder_enm.svg'])
            with open(os.path.join(d, 'moder_enm.md'), encoding='utf-8') as f:
                content = f.read()
            self.assertTrue(content.startswith('# Ancestry: moder (enm)\n\n'))
            self.assertIn('Lite etymology ancestry example for `moder` (`enm`).',
                          content)
            self.assertIn('- Language: Middle English\n', content)
            self.assertIn('- Nodes: 2\n', content)
            self.assertIn('- Edges: 1\n', content)
            self.assertNotIn('<svg', content)
            svg_url = ('https://raw.githubusercontent.com/mihnea-mihai/'
                       'etylearn/main/examples/data/moder_enm.svg')
            self.assertIn(f'![Ancestry graph]({svg_url})', content)
            self.assertIn('```dot\ndigraph ancestry {\n', content)
            self.assertIn('rankdir=TB', content)
            self.assertIn('moder', content)
            self.assertIn('modor', content)
            self.assertIn(
                '<FONT POINT-SIZE="16"><B>moder</B></FONT>', content)
            with open(os.path.join(data_dir, 'moder_enm.svg'),
                      encoding='utf-8') as f:
                svg = f.read()
            self.assertIn('<svg', svg)
            self.assertIn('font-weight="bold"', svg)

    def test_write_examples_skips_unknown_word(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            legacy = os.path.join(d, 'nonexistent_enm.mmd')
            with open(legacy, 'w', encoding='utf-8') as f:
                f.write('stale\n')
            written = make_lite.write_examples(
                self.conn, [{'word': 'nonexistent', 'lang': 'enm'}],
                d, logging.getLogger('test'))
            self.assertEqual(written, [])
            self.assertEqual(os.listdir(d), [])

    def test_write_examples_skips_render_false(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            # A pre-existing example for a now-non-rendered trigger is
            # removed as stale; no new files are written.
            stale = os.path.join(d, 'moder_enm.md')
            with open(stale, 'w', encoding='utf-8') as f:
                f.write('stale\n')
            written = make_lite.write_examples(
                self.conn,
                [{'word': 'moder', 'lang': 'enm', 'render': False}],
                d, logging.getLogger('test'))
            self.assertEqual(written, [])
            self.assertEqual(os.listdir(d), [])

    def test_write_examples_includes_root_dump_json(self):
        import os
        # Two root rows for 'moder' (noun + verb) and one for the parent
        # 'modor'; only the first root by line_no appears in the example,
        # and the parent's line must not appear either.
        self.conn.execute(
            'INSERT INTO entries(source_id, line_no, byte_offset, lang, word, pos) '
            "VALUES (3, 0, 0, 'enm', 'moder', 'verb')")
        objs = {
            1: {'word': 'moder', 'lang_code': 'enm', 'pos': 'noun',
                'senses': [{'glosses': ['man']}]},
            3: {'word': 'moder', 'lang_code': 'enm', 'pos': 'verb',
                'senses': [{'glosses': ['to moderate']}]},
            2: {'word': 'modor', 'lang_code': 'ang', 'pos': 'noun'},
        }
        d = self._add_source_lines(
            [(1, objs[1]), (3, objs[3]), (2, objs[2])])
        try:
            import tempfile
            with tempfile.TemporaryDirectory() as out:
                written = make_lite.write_examples(
                    self.conn, [{'word': 'moder', 'lang': 'enm'}],
                    out, logging.getLogger('test'))
                self.assertEqual(written, ['moder_enm.md'])
                with open(os.path.join(out, 'moder_enm.md'), encoding='utf-8') as f:
                    content = f.read()
            self.assertIn('## Root entry JSON', content)
            m = re.search(r'```json\n(.*?)\n```', content, re.S)
            self.assertIsNotNone(m)
            # Only the first root by line_no (source_id 1, the noun) appears
            # as a bare JSON object; the second root (source_id 3) and the
            # parent 'modor' line (source_id 2) must not appear.
            payload = json.loads(m.group(1))
            self.assertEqual(payload, objs[1])
            self.assertTrue(content.endswith('```\n'))
        finally:
            d.cleanup()

    def test_write_examples_single_root_entry_renders_bare_object(self):
        import os
        obj = {'word': 'moder', 'lang_code': 'enm', 'pos': 'noun',
               'etymology_templates': [{'name': 'inh', 'args': {'1': 'enm'},
                                        'expansion': 'Inherited from modor'}]}
        d = self._add_source_lines(
            [(1, obj), (2, {'word': 'modor', 'lang_code': 'ang'})])
        try:
            import tempfile
            with tempfile.TemporaryDirectory() as out:
                make_lite.write_examples(
                    self.conn, [{'word': 'moder', 'lang': 'enm'}],
                    out, logging.getLogger('test'))
                with open(os.path.join(out, 'moder_enm.md'), encoding='utf-8') as f:
                    content = f.read()
            m = re.search(r'```json\n(.*?)\n```', content, re.S)
            self.assertIsNotNone(m)
            self.assertEqual(json.loads(m.group(1)), obj)
        finally:
            d.cleanup()


class ReconstructionEntryScriptTests(unittest.TestCase):
    """The reconstruction lister's final unterminated-line path."""

    def run_script(self, obj):
        with tempfile.TemporaryDirectory() as directory:
            dump = os.path.join(directory, 'data.jsonl')
            outdir = os.path.join(directory, 'out')
            with open(dump, 'w', encoding='utf-8', newline='') as f:
                f.write(json.dumps(obj, ensure_ascii=False))  # no final newline
            script = os.path.abspath(os.path.join(
                os.path.dirname(__file__), 'list_reconstruction_entries.py'))
            result = subprocess.run([
                sys.executable, '-X', 'utf8', script,
                '--dump', dump, '--lang', 'ine-pro', '--word=-éh₂',
                '--outdir', outdir,
            ], cwd=directory, capture_output=True, text=True,
                encoding='utf-8', timeout=30)
            self.assertEqual(result.returncode, 0,
                             result.stdout + '\n' + result.stderr)
            with open(os.path.join(outdir, 'eh2_page_entries.jsonl'), 'rb') as f:
                raw = f.read()
            with open(os.path.join(outdir, 'eh2_page_entries.txt'),
                      encoding='utf-8') as f:
                summary = f.read()
            return raw, summary

    def test_unterminated_tail_rejects_nested_word_false_positive(self):
        raw, summary = self.run_script({
            'word': 'other', 'lang': 'Proto-Indo-European',
            'lang_code': 'ine-pro', 'pos': 'suffix',
            'derived': [{'word': '-éh₂'}],
        })
        self.assertEqual(raw, b'')
        self.assertIn('# 0 entries found', summary)

    def test_unterminated_tail_accepts_exact_word_and_lang(self):
        raw, summary = self.run_script({
            'word': '-éh₂', 'lang': 'Proto-Indo-European',
            'lang_code': 'ine-pro', 'pos': 'suffix',
        })
        self.assertEqual(len(raw.splitlines()), 1)
        self.assertEqual(json.loads(raw)['word'], '-éh₂')
        self.assertIn('# 1 entries found', summary)


class LiteSyncTests(unittest.TestCase):
    """End-to-end main build -> lite dump/DB/examples synchronization."""

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.old_cwd = os.getcwd()
        self.root = self.tempdir.name
        os.makedirs(os.path.join(self.root, 'input'))
        shutil.copyfile(
            os.path.join(os.path.dirname(__file__), 'input', 'data.lite.jsonl'),
            os.path.join(self.root, 'input', 'data.pruned.jsonl'))
        os.chdir(self.root)

    def tearDown(self):
        os.chdir(self.old_cwd)
        self.tempdir.cleanup()

    def build_main(self, **kwargs):
        args = SimpleNamespace(
            dump=os.path.join('input', 'data.pruned.jsonl'),
            db=os.path.join('input', 'etym.db'), limit=0, **kwargs)
        etylearn.cmd_build(args)

    def graph(self, db_path, word, lang_arg):
        """Same query path as make_lite.write_examples (new integer-id API)."""
        conn = etylearn.open_db(db_path)
        try:
            langs = etylearn.load_langs(conn)
            code = etylearn.resolve_lang(conn, langs, lang_arg)
            word, _ = etylearn.norm_node_word(
                etylearn.clean_term(word) or word.strip())
            entry_word = etylearn.resolve_entry_word(conn, code, word)
            source_id = etylearn.find_first_entry_source_id(
                conn, code, entry_word)
            order, edges = etylearn.bfs_ancestry(
                conn, source_id, make_lite.EXAMPLE_DEPTH,
                make_lite.EXAMPLE_MAX_NODES)
            if edges:
                edges = etylearn.transitive_reduction(order, edges)
            dot = etylearn.emit_dot(
                source_id, order, edges, langs, conn=conn,
                highlight_root=True)
            return dot, code
        finally:
            conn.close()

    def resolvable_triggers(self, db_path):
        """Render-enabled triggers whose lang AND word resolve in the given DB.

        Mirrors the production skip semantics (make_lite skips triggers
        whose language or word is absent from the DB being synced, and
        write_examples skips render=false triggers), so webapp-auto-appended
        triggers outside the fixture dump never break these tests.
        """
        conn = etylearn.open_db(db_path)
        try:
            langs = etylearn.load_langs(conn)
            out = []
            for entry in make_lite.TRIGGERS:
                if not entry.get('render', True):
                    continue
                word, lang_arg = entry['word'], entry['lang']
                try:
                    code = etylearn.resolve_lang(conn, langs, lang_arg)
                except SystemExit:
                    continue
                w, _ = etylearn.norm_node_word(
                    etylearn.clean_term(word) or word.strip())
                if etylearn.resolve_entry_word(conn, code, w) is None:
                    continue
                out.append((word, lang_arg))
            return out
        finally:
            conn.close()

    def test_full_build_publishes_matching_lite_db_and_examples(self):
        self.build_main()
        for path in (os.path.join('input', 'data.lite.jsonl'),
                     os.path.join('input', 'etym.lite.db'), 'examples'):
            self.assertTrue(os.path.exists(path), path)
        triggers = self.resolvable_triggers(os.path.join('input', 'etym.db'))
        markdown_names = [name for name in os.listdir('examples')
                          if name.endswith('.md')]
        svg_names = [name for name in os.listdir('examples/data')
                     if name.endswith('.svg')]
        self.assertEqual(len(markdown_names), len(triggers))
        self.assertEqual(len(svg_names), len(triggers))

        for word, lang in triggers:
            main_dot, code = self.graph(os.path.join('input', 'etym.db'), word, lang)
            lite_dot, _ = self.graph(
                os.path.join('input', 'etym.lite.db'), word, lang)
            self.assertEqual(main_dot, lite_dot, word)
            stem = '%s_%s' % (make_lite.sanitize_filename(word), code)
            with open(os.path.join('examples', stem + '.md'),
                      encoding='utf-8') as f:
                markdown = f.read()
            svg_url = make_lite.EXAMPLE_SVG_BASE_URL + quote(stem + '.svg')
            self.assertIn(f'![Ancestry graph]({svg_url})', markdown)
            self.assertNotIn('<svg', markdown)
            self.assertIn('```dot\n' + main_dot + '\n```', markdown)
            self.assertIn('<summary>Graphviz DOT source</summary>', markdown)
            with open(os.path.join('examples', 'data', stem + '.svg'),
                      encoding='utf-8') as f:
                self.assertIn('<svg', f.read())
            self.assertIn('## Root entry JSON', markdown)
            self.assertIn('```json\n', markdown)

        # lite dump lines are byte-identical copies of source dump lines
        with open(os.path.join('input', 'data.pruned.jsonl'), 'rb') as f:
            source_lines = set(f.read().splitlines())
        with open(os.path.join('input', 'data.lite.jsonl'), 'rb') as f:
            lite_lines = f.read().splitlines()
        self.assertTrue(lite_lines)
        for line in lite_lines:
            self.assertIn(line, source_lines)

        # the published lite DB fetches lines from the published lite dump
        conn = etylearn.open_db(os.path.join('input', 'etym.lite.db'))
        try:
            meta = {r['key']: r['value'] for r in conn.execute(
                'SELECT key, value FROM meta')}
            self.assertEqual(meta['dump_path'],
                             os.path.abspath('input/data.lite.jsonl'))
            row = conn.execute(
                'SELECT source_id FROM entries LIMIT 1').fetchone()
            fetched = etylearn.fetch_dump_line(conn, row['source_id'])
            self.assertNotIn('error', fetched)
            self.assertIn(fetched['text'].encode('utf-8'), lite_lines)
        finally:
            conn.close()

    def test_rebuild_sentinel_covers_the_lite_sync(self):
        sentinel = etylearn.rebuild_sentinel_path(os.path.join('input', 'etym.db'))
        seen = []
        real_sync = make_lite.sync_lite

        def checking_sync(*args, **kwargs):
            seen.append(os.path.exists(sentinel))
            return real_sync(*args, **kwargs)

        with mock.patch.object(make_lite, 'sync_lite', side_effect=checking_sync):
            self.build_main()
        self.assertEqual(seen, [True])
        self.assertFalse(os.path.exists(sentinel))

    def test_no_sync_lite_leaves_derived_artifacts_absent(self):
        self.build_main(sync_lite=False)
        self.assertTrue(os.path.exists(os.path.join('input', 'etym.db')))
        self.assertFalse(os.path.exists(os.path.join('input', 'data.lite.jsonl')))
        self.assertFalse(os.path.exists(os.path.join('input', 'etym.lite.db')))
        self.assertFalse(os.path.exists('examples'))

    def test_limited_sync_is_a_dry_run(self):
        self.build_main(sync_lite=False)
        stats = make_lite.sync_lite(
            db_path=os.path.join('input', 'etym.db'),
            dump_path=os.path.join('input', 'data.pruned.jsonl'),
            limit=1, publish=False, log=logging.getLogger('test'))
        self.assertFalse(stats['published'])
        self.assertFalse(os.path.exists(os.path.join('input', 'data.lite.jsonl')))
        self.assertFalse(os.path.exists(os.path.join('input', 'etym.lite.db')))
        self.assertFalse(os.path.exists('examples'))

    def test_sync_rejects_full_dump_source(self):
        self.build_main(sync_lite=False)
        with self.assertRaises(ValueError):
            make_lite.sync_lite(
                db_path=os.path.join('input', 'etym.db'),
                dump_path=os.path.join('input', 'data.jsonl'),
                log=logging.getLogger('test'))

    def test_build_missing_dump_keeps_existing_db(self):
        # a pre-existing db must survive a build with a bad --dump path
        self.build_main(sync_lite=False)
        with self.assertRaises(SystemExit):
            etylearn.cmd_build(SimpleNamespace(
                dump=os.path.join('input', 'nope.jsonl'),
                db=os.path.join('input', 'etym.db'), limit=0, sync_lite=False))
        self.assertTrue(os.path.exists(os.path.join('input', 'etym.db')))

    def test_sync_guard_excludes_lite_limited_and_opted_out_builds(self):
        full = dict(dump='input/data.pruned.jsonl', db='input/etym.db', limit=0)
        self.assertTrue(etylearn.should_sync_lite(SimpleNamespace(**full)))
        self.assertFalse(etylearn.should_sync_lite(SimpleNamespace(
            **dict(full, dump='input/data.lite.jsonl'))))
        self.assertFalse(etylearn.should_sync_lite(SimpleNamespace(
            **dict(full, dump='input/data.jsonl'))))
        self.assertFalse(etylearn.should_sync_lite(SimpleNamespace(
            **dict(full, db='input/etym.lite.db'))))
        self.assertFalse(etylearn.should_sync_lite(SimpleNamespace(
            **dict(full, limit=1))))
        self.assertFalse(etylearn.should_sync_lite(SimpleNamespace(
            **dict(full, sync_lite=False))))


class RebuildSentinelTests(unittest.TestCase):
    """cmd_build marks the db with a sentinel file while rebuilding."""

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tempdir.name, 'etym.db')
        self.sentinel = etylearn.rebuild_sentinel_path(self.db)
        self.dump = os.path.join(os.path.dirname(__file__), 'input',
                                 'data.lite.jsonl')
        self.args = SimpleNamespace(dump=self.dump, db=self.db, limit=0)

    def tearDown(self):
        self.tempdir.cleanup()

    def test_sentinel_helpers_roundtrip(self):
        self.assertFalse(os.path.exists(self.sentinel))
        etylearn.mark_rebuild_started(self.sentinel)
        self.assertTrue(os.path.exists(self.sentinel))
        with open(self.sentinel, encoding='utf-8') as f:
            content = f.read()
        self.assertIn('pid=', content)
        etylearn.mark_rebuild_finished(self.sentinel)
        self.assertFalse(os.path.exists(self.sentinel))
        etylearn.mark_rebuild_finished(self.sentinel)  # idempotent

    def test_sentinel_present_during_build_removed_after(self):
        seen = []

        def fake_build(args):
            seen.append(os.path.exists(self.sentinel))

        with mock.patch.object(etylearn, '_build_database',
                               side_effect=fake_build):
            etylearn.cmd_build(self.args)
        self.assertEqual(seen, [True])
        self.assertFalse(os.path.exists(self.sentinel))

    def test_sentinel_removed_when_build_fails(self):
        with mock.patch.object(etylearn, '_build_database',
                               side_effect=RuntimeError('boom')):
            with self.assertRaises(RuntimeError):
                etylearn.cmd_build(self.args)
        self.assertFalse(os.path.exists(self.sentinel))

    def test_real_build_leaves_no_sentinel(self):
        etylearn.cmd_build(self.args)
        self.assertTrue(os.path.exists(self.db))
        self.assertFalse(os.path.exists(self.sentinel))


class WebAppRebuildWarningTests(unittest.TestCase):
    """webapp exposes rebuild status via /api/status and ancestry responses."""

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tempdir.name, 'etym.db')
        dump = os.path.join(os.path.dirname(__file__), 'input', 'data.lite.jsonl')
        etylearn.cmd_build(SimpleNamespace(dump=dump, db=self.db, limit=0))
        self.old_db_path = webapp.DB_PATH
        webapp.DB_PATH = self.db
        self.sentinel = etylearn.rebuild_sentinel_path(self.db)

    def tearDown(self):
        webapp.DB_PATH = self.old_db_path
        self.tempdir.cleanup()

    def test_no_sentinel_means_no_rebuild(self):
        self.assertIsNone(webapp.rebuild_status())

    def test_sentinel_contents_are_reported(self):
        etylearn.mark_rebuild_started(self.sentinel)
        status = webapp.rebuild_status()
        self.assertIsNotNone(status)
        self.assertIn('pid=', status['since'])

    def test_page_has_banner_and_status_polling(self):
        self.assertIn('id="rebuild"', webapp.PAGE)
        self.assertIn('/api/status', webapp.PAGE)

    def test_http_endpoints_report_rebuild_state(self):
        import json
        import threading
        import urllib.request

        server = webapp.ThreadingHTTPServer(('127.0.0.1', 0), webapp.Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def get(path):
            url = 'http://127.0.0.1:' + str(port) + path
            with urllib.request.urlopen(url, timeout=10) as res:
                return res.status, json.loads(res.read().decode('utf-8'))

        try:
            status, data = get('/api/status')
            self.assertEqual(status, 200)
            self.assertIsNone(data['rebuilding'])

            etylearn.mark_rebuild_started(self.sentinel)
            _status, data = get('/api/status')
            self.assertIsNotNone(data['rebuilding'])
            self.assertIn('pid=', data['rebuilding']['since'])

            _status, data = get('/api/ancestry?word=modren&lang=enm')
            self.assertIn('dot', data)
            self.assertIsNotNone(data['rebuilding'])

            etylearn.mark_rebuild_finished(self.sentinel)
            _status, data = get('/api/status')
            self.assertIsNone(data['rebuilding'])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=10)


class EntrySourceTests(unittest.TestCase):
    """build stores each entry's source line number + byte offset."""

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tempdir.name, 'etym.db')
        self.dump = os.path.join(
            os.path.dirname(__file__), 'input', 'data.lite.jsonl')
        etylearn.cmd_build(SimpleNamespace(dump=self.dump, db=self.db, limit=0))

    def tearDown(self):
        self.tempdir.cleanup()

    def dump_lines(self):
        """Raw dump lines (without trailing newlines), independently read."""
        with open(self.dump, 'rb') as f:
            return [line.rstrip(b'\r\n') for line in f]

    def test_entry_source_matches_dump_lines(self):
        lines = self.dump_lines()
        conn = etylearn.open_db(self.db)
        try:
            # entry_source was merged into entries (line_no + byte_offset).
            rows = list(conn.execute(
                'SELECT lang, word, pos, etym_id, source_id, line_no '
                'FROM entries'))
            self.assertTrue(rows)
            for row in rows:
                self.assertGreater(row['line_no'], 0)
                fetched = etylearn.fetch_dump_line(conn, row['source_id'])
                self.assertNotIn('error', fetched)
                # fetched text is byte-identical to the dump line at the
                # recorded line number
                self.assertEqual(fetched['line_no'], row['line_no'])
                self.assertEqual(fetched['text'].encode('utf-8'),
                                 lines[fetched['line_no'] - 1])
                obj = json.loads(fetched['text'])
                self.assertEqual(obj.get('lang_code'), row['lang'])
        finally:
            conn.close()

    def test_byte_offsets_are_exact(self):
        """Stored offsets equal independently computed cumulative offsets."""
        offsets = []
        with open(self.dump, 'rb') as f:
            pos = 0
            for line in f:
                offsets.append(pos)
                pos += len(line)
        conn = etylearn.open_db(self.db)
        try:
            rows = list(conn.execute(
                'SELECT line_no, byte_offset FROM entries'))
            self.assertTrue(rows)
            for row in rows:
                self.assertEqual(row['byte_offset'],
                                 offsets[row['line_no'] - 1])
        finally:
            conn.close()

    def test_meta_records_dump_path_and_size(self):
        conn = etylearn.open_db(self.db)
        try:
            meta = {r['key']: r['value'] for r in conn.execute(
                'SELECT key, value FROM meta')}
            self.assertEqual(meta['dump_path'], os.path.abspath(self.dump))
            self.assertEqual(int(meta['dump_size']),
                             os.path.getsize(self.dump))
        finally:
            conn.close()

    def test_trimmed_view_derives_from_fetched_line(self):
        conn = etylearn.open_db(self.db)
        try:
            row = conn.execute(
                'SELECT source_id FROM entries LIMIT 1').fetchone()
            fetched = etylearn.fetch_dump_line(conn, row['source_id'])
            self.assertNotIn('error', fetched)
            trim = etylearn.trim_entry(json.loads(fetched['text']))
            self.assertTrue(set(trim) <= set(etylearn.KEEP_FIELDS))
            self.assertIn('word', trim)
            self.assertIn('lang_code', trim)
            for template in trim.get('etymology_templates') or []:
                if isinstance(template, dict):
                    self.assertNotIn('expansion', template)
        finally:
            conn.close()

    def test_unknown_source_id_returns_error(self):
        conn = etylearn.open_db(self.db)
        try:
            fetched = etylearn.fetch_dump_line(conn, 999999999)
            self.assertIn('error', fetched)
        finally:
            conn.close()

    def test_missing_table_returns_error(self):
        conn = etylearn.open_db(self.db)
        try:
            row = conn.execute(
                'SELECT source_id FROM entries LIMIT 1').fetchone()
            # Simulate a pre-integer-id database: no entries table with
            # line_no/byte_offset for fetch_dump_line to query.
            conn.execute('DROP TABLE entries')
            conn.commit()
            fetched = etylearn.fetch_dump_line(conn, row['source_id'])
            self.assertIn('old schema', fetched['error'])
        finally:
            conn.close()

    def test_missing_dump_file_returns_error(self):
        conn = etylearn.open_db(self.db)
        try:
            conn.execute("UPDATE meta SET value = ? WHERE key = 'dump_path'",
                         (os.path.join(self.tempdir.name, 'nope.jsonl'),))
            conn.commit()
            row = conn.execute('SELECT source_id FROM entries LIMIT 1').fetchone()
            fetched = etylearn.fetch_dump_line(conn, row['source_id'])
            self.assertIn('not found', fetched['error'])
        finally:
            conn.close()

    def test_changed_dump_size_returns_error(self):
        conn = etylearn.open_db(self.db)
        try:
            conn.execute("UPDATE meta SET value = '1' WHERE key = 'dump_size'")
            conn.commit()
            row = conn.execute('SELECT source_id FROM entries LIMIT 1').fetchone()
            fetched = etylearn.fetch_dump_line(conn, row['source_id'])
            self.assertIn('changed', fetched['error'])
        finally:
            conn.close()


class WebAppAncestryPageTests(unittest.TestCase):
    """GET /ancestry renders graph + collapsible dump JSON; GET / a GET form."""

    def setUp(self):
        import threading
        self.tempdir = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tempdir.name, 'etym.db')
        self.dump = os.path.join(
            os.path.dirname(__file__), 'input', 'data.lite.jsonl')
        etylearn.cmd_build(SimpleNamespace(dump=self.dump, db=self.db, limit=0))
        self.old_db_path = webapp.DB_PATH
        webapp.DB_PATH = self.db
        self.server = webapp.ThreadingHTTPServer(('127.0.0.1', 0), webapp.Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=10)
        webapp.DB_PATH = self.old_db_path
        self.tempdir.cleanup()

    def get(self, path):
        import urllib.error
        import urllib.request
        url = 'http://127.0.0.1:' + str(self.port) + path
        try:
            with urllib.request.urlopen(url, timeout=10) as res:
                return res.status, res.read().decode('utf-8')
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode('utf-8')

    def test_form_page_submits_get_to_ancestry(self):
        status, body = self.get('/')
        self.assertEqual(status, 200)
        self.assertIn('action="/ancestry"', body)
        self.assertIn('method="get"', body)
        self.assertIn('name="word"', body)
        self.assertIn('name="lang"', body)

    def test_ancestry_page_renders_graph_and_dump_json(self):
        import html as html_module
        status, body = self.get('/ancestry?word=modren&lang=enm')
        self.assertEqual(status, 200)
        self.assertIn('modren', body)
        self.assertIn('id="graph"', body)
        # server-rendered inline SVG graph (Graphviz is on PATH in the
        # test environment; the Viz.js fallback is tested separately)
        self.assertIn('<svg', body)
        self.assertIn('<details id="entry-json">', body)
        self.assertIn('etymology_templates', body)
        self.assertIn('Graphviz DOT source', body)
        data = webapp.ancestry_data('modren', 'enm')
        self.assertIsNotNone(data['entry'])
        self.assertIsInstance(data['entry_line_no'], int)
        pretty = json.dumps(data['entry'], ensure_ascii=False, indent=2)
        self.assertIn(html_module.escape(pretty), body)
        # the full pruned dump JSON is shown; nothing is truncated
        self.assertNotIn('truncated', body)

    def test_ancestry_page_shows_dump_line_no(self):
        status, body = self.get('/ancestry?word=modren&lang=enm')
        self.assertEqual(status, 200)
        data = webapp.ancestry_data('modren', 'enm')
        self.assertIn('dump line ' + str(data['entry_line_no']), body)

    def test_ancestry_page_has_wiktionary_link(self):
        status, body = self.get('/ancestry?word=modren&lang=enm')
        self.assertEqual(status, 200)
        data = webapp.ancestry_data('modren', 'enm')
        self.assertEqual(data['wiktionary_url'],
                         'https://en.wiktionary.org/wiki/modren')
        self.assertIn('View on Wiktionary', body)
        self.assertIn('https://en.wiktionary.org/wiki/modren', body)

    def test_ancestry_graph_nodes_link_to_webapp_not_wiktionary(self):
        dot, warning = webapp.ancestry_dot('modren', 'enm')
        self.assertIsNone(warning)
        self.assertIn('URL="/ancestry?word=', dot)
        self.assertIn('lang=enm', dot)
        self.assertIn('source_id=', dot)
        self.assertNotIn('en.wiktionary.org', dot)
        # graph node links survive into the server-rendered SVG
        status, body = self.get('/ancestry?word=modren&lang=enm')
        self.assertEqual(status, 200)
        self.assertIn('/ancestry?word=', body)

    def test_ancestry_page_falls_back_to_vizjs_without_graphviz(self):
        import unittest.mock as mock
        with mock.patch.object(etylearn, 'render_dot_svg',
                               side_effect=RuntimeError('no dot')):
            status, body = self.get('/ancestry?word=modren&lang=enm')
        self.assertEqual(status, 200)
        self.assertIn('@viz-js/viz', body)
        self.assertIn('viz.renderSVGElement(dotSource)', body)
        self.assertIn('id="graph"', body)

    def test_ancestry_entry_matches_dump_line(self):
        data = webapp.ancestry_data('modren', 'enm')
        with open(self.dump, encoding='utf-8') as f:
            lines = [json.loads(line) for line in f]
        self.assertIn(data['entry'], lines)
        templates = data['entry'].get('etymology_templates') or []
        # the dump line is shown untrimmed: template expansions are present
        self.assertTrue(any(isinstance(t, dict) and 'expansion' in t
                            for t in templates))

    def test_ancestry_page_ambiguous_shows_choice_links(self):
        status, body = self.get('/ancestry?word=mother&lang=en')
        self.assertEqual(status, 200)
        self.assertIn('Several entries match', body)
        with self.assertRaises(webapp.AmbiguousEntryError) as raised:
            webapp.ancestry_data('mother', 'en')
        candidates = raised.exception.candidates
        self.assertTrue(candidates)
        for candidate in candidates:
            self.assertIn('source_id=' + str(candidate['source_id']), body)

    def test_ancestry_page_selected_entry_renders(self):
        import urllib.parse
        with self.assertRaises(webapp.AmbiguousEntryError) as raised:
            webapp.ancestry_data('mother', 'en')
        candidate = raised.exception.candidates[0]
        query = urllib.parse.urlencode({
            'word': 'mother', 'lang': 'en',
            'source_id': candidate['source_id'],
            'etym_id': candidate['etym_id']})
        status, body = self.get('/ancestry?' + query)
        self.assertEqual(status, 200)
        self.assertIn('id="graph"', body)
        self.assertIn('id="entry-json"', body)

    def test_ancestry_page_unknown_word_returns_400(self):
        status, body = self.get('/ancestry?word=qqqzzz&lang=en')
        self.assertEqual(status, 400)
        self.assertIn('not found', body)

    def test_ancestry_page_missing_params_returns_400(self):
        status, body = self.get('/ancestry')
        self.assertEqual(status, 400)
        self.assertIn('required', body)

    def get_bytes(self, path):
        import urllib.error
        import urllib.request
        url = 'http://127.0.0.1:' + str(self.port) + path
        try:
            with urllib.request.urlopen(url, timeout=10) as res:
                return res.status, res.read(), dict(res.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)

    def test_ancestry_page_has_pdf_download_link(self):
        status, body = self.get('/ancestry?word=modren&lang=enm')
        self.assertEqual(status, 200)
        self.assertIn('/api/ancestry/pdf?', body)
        self.assertIn('Download PDF', body)

    def test_ancestry_pdf_returns_pdf_bytes(self):
        status, body, headers = self.get_bytes(
            '/api/ancestry/pdf?word=modren&lang=enm')
        self.assertEqual(status, 200)
        self.assertEqual(headers.get('Content-Type'), 'application/pdf')
        self.assertTrue(body.startswith(b'%PDF-'),
                        f'expected PDF magic bytes, got {body[:20]!r}')
        self.assertIn('attachment', headers.get('Content-Disposition', ''))
        self.assertIn('.pdf', headers.get('Content-Disposition', ''))

    def test_ancestry_pdf_unknown_word_returns_400(self):
        status, body, _ = self.get_bytes(
            '/api/ancestry/pdf?word=qqqzzz&lang=en')
        self.assertEqual(status, 400)
        self.assertIn(b'not found', body)

    def test_ancestry_pdf_missing_params_returns_400(self):
        status, body, _ = self.get_bytes('/api/ancestry/pdf')
        self.assertEqual(status, 400)
        self.assertIn(b'required', body)

    def test_ancestry_pdf_ambiguous_returns_400(self):
        status, body, _ = self.get_bytes(
            '/api/ancestry/pdf?word=mother&lang=en')
        self.assertEqual(status, 400)
        self.assertIn(b'ambiguous', body)


# === Integer source_id schema tests (new) ===

def _make_id_db(entries, edges):
    """Build an in-memory DB with the new integer source_id schema.

    entries: list of (source_id, lang, word, pos, etym_id, gloss)
    edges: list of (child_source_id, parent_source_id, rel)
    """
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    conn.execute('CREATE TABLE langs(code TEXT PRIMARY KEY, name TEXT)')
    conn.execute('''CREATE TABLE entries(
        source_id INTEGER PRIMARY KEY, line_no INTEGER NOT NULL,
        byte_offset INTEGER NOT NULL, lang TEXT NOT NULL, word TEXT NOT NULL,
        pos TEXT NOT NULL DEFAULT '', etym_id TEXT NOT NULL DEFAULT '',
        gloss TEXT NOT NULL DEFAULT '')''')
    conn.execute('''CREATE TABLE edges(
        child_source_id INTEGER NOT NULL, parent_source_id INTEGER NOT NULL,
        rel TEXT NOT NULL, gloss TEXT,
        PRIMARY KEY(child_source_id, parent_source_id, rel)) WITHOUT ROWID''')
    conn.execute('CREATE INDEX idx_edges_parent ON edges(parent_source_id)')
    conn.execute('CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)')
    for e in entries:
        sid, lang, word, pos, etym_id, gloss = e
        conn.execute(
            'INSERT INTO entries(source_id, line_no, byte_offset, lang, word, '
            'pos, etym_id, gloss) VALUES (?, 0, 0, ?, ?, ?, ?, ?)',
            (sid, lang, word, pos, etym_id, gloss))
    for c, p, r in edges:
        conn.execute(
            'INSERT OR IGNORE INTO edges(child_source_id, parent_source_id, rel) '
            'VALUES (?, ?, ?)', (c, p, r))
    conn.commit()
    return conn


class IntegerIdSchemaTests(unittest.TestCase):
    """Tests for the new integer source_id-based schema."""

    def setUp(self):
        # Chain: 1 (en:mother) -> 2 (enm:moder) -> 3 (ang:modor)
        #        1 -> 4 (gem-pro:*mōdēr)
        #        5 (en:motherfucker) -> 1
        self.conn = _make_id_db(
            entries=[
                (1, 'en', 'mother', 'noun', 'female parent', 'A female parent'),
                (2, 'enm', 'moder', 'noun', 'mother', 'A mother'),
                (3, 'ang', 'modor', 'noun', 'mother', 'mother'),
                (4, 'gem-pro', 'mōdēr', 'noun', 'mother', 'mother'),
                (5, 'en', 'motherfucker', 'noun', '', 'A motherfucker'),
            ],
            edges=[
                (1, 2, 'inherited'),
                (2, 3, 'inherited'),
                (1, 4, 'inherited'),
                (5, 1, 'compound'),
            ])

    def tearDown(self):
        self.conn.close()

    def test_get_parents(self):
        parents = etylearn.get_parents(self.conn, 1)
        self.assertEqual(len(parents), 2)
        parent_ids = {p[0] for p in parents}
        self.assertEqual(parent_ids, {2, 4})

    def test_get_children(self):
        children = etylearn.get_children(self.conn, 1)
        self.assertEqual(len(children), 1)
        self.assertEqual(children[0][0], 5)
        self.assertEqual(children[0][1], 'compound')

    def test_get_parents_empty(self):
        parents = etylearn.get_parents(self.conn, 3)
        self.assertEqual(parents, [])

    def test_bfs_ancestry_single_root(self):
        order, edges = etylearn.bfs_ancestry(self.conn, 1, 40, 400)
        self.assertEqual(set(order), {1, 2, 3, 4})
        self.assertEqual(len(edges), 3)

    def test_bfs_ancestry_multiple_roots(self):
        order, edges = etylearn.bfs_ancestry(self.conn, [1, 5], 40, 400)
        self.assertEqual(set(order), {1, 2, 3, 4, 5})

    def test_bfs_descendants(self):
        order, edges = etylearn.bfs_descendants(self.conn, 3, 40, 400)
        # From ang:modor (3), descendants via allowed rels are: 2
        # (enm:moder) and 1 (en:mother), both via 'inherited'. Node 5
        # (en:motherfucker) hangs off 1 via 'compound', which
        # DOWNWARD_ALLOWED_RELS excludes going down — not reached.
        # Node 4 (gem-pro) is a parent of 1, not a child.
        self.assertIn(3, order)
        self.assertIn(2, order)
        self.assertIn(1, order)
        self.assertNotIn(5, order)
        self.assertNotIn(4, order)

    def test_bfs_descendants_empty(self):
        order, edges = etylearn.bfs_descendants(self.conn, 5, 40, 400)
        self.assertEqual(order, [5])
        self.assertEqual(edges, [])

    def test_find_entry_source_ids(self):
        ids = etylearn.find_entry_source_ids(self.conn, 'en', 'mother')
        self.assertEqual(ids, [1])

    def test_find_entry_source_ids_not_found(self):
        ids = etylearn.find_entry_source_ids(self.conn, 'en', 'nonexistent')
        self.assertEqual(ids, [])

    def test_get_entry_info(self):
        info = etylearn.get_entry_info(self.conn, 1)
        self.assertIsNotNone(info)
        self.assertEqual(info['lang'], 'en')
        self.assertEqual(info['word'], 'mother')
        self.assertEqual(info['pos'], 'noun')
        self.assertEqual(info['etym_id'], 'female parent')

    def test_get_entry_info_not_found(self):
        info = etylearn.get_entry_info(self.conn, 999)
        self.assertIsNone(info)

    def test_get_entry_display(self):
        display = etylearn.get_entry_display(self.conn, [1, 2, 3])
        self.assertEqual(len(display), 3)
        self.assertEqual(display[1][0], 'en')
        self.assertEqual(display[1][1], 'mother')

    def test_fetch_glosses(self):
        glosses = etylearn.fetch_glosses(self.conn, [1, 2, 3])
        self.assertEqual(glosses[1], 'A female parent')
        self.assertEqual(glosses[2], 'A mother')

    def test_emit_dot_with_conn(self):
        order, edges = etylearn.bfs_ancestry(self.conn, 1, 40, 400)
        dot = etylearn.emit_dot(1, order, edges, {}, conn=self.conn)
        self.assertIn('rankdir=TB', dot)
        self.assertIn('mother', dot)
        self.assertIn('moder', dot)

    def test_transitive_reduction_with_ids(self):
        # Add a shortcut edge: 1 -> 3 (direct), in addition to 1 -> 2 -> 3
        self.conn.execute(
            'INSERT OR IGNORE INTO edges(child_source_id, parent_source_id, rel) '
            'VALUES (1, 3, \'inherited\')')
        self.conn.commit()
        order, edges = etylearn.bfs_ancestry(self.conn, 1, 40, 400)
        reduced = etylearn.transitive_reduction(order, edges)
        # The direct 3->1 edge should be pruned (reachable via 3->2->1)
        edge_pairs = {(u, v) for u, v, _ in reduced}
        self.assertNotIn((3, 1), edge_pairs)
        self.assertIn((2, 1), edge_pairs)
        self.assertIn((3, 2), edge_pairs)

    def test_bfs_bidirectional(self):
        # Chain: 3 (ang:modor) -> 2 (enm:moder) -> 1 (en:mother)
        # Also: 4 (gem-pro:mōdēr) -> 1; 5 (en:motherfucker) -compound-> 1
        order, edges = etylearn.bfs_bidirectional(self.conn, 1, 40, 400)
        # Ancestors (2, 3, 4) are included. Node 5 is connected to 1 via
        # 'compound', which the downward allowlist excludes, so it is
        # NOT reached going down (upward from 5 it would still be kept).
        self.assertEqual(set(order), {1, 2, 3, 4})
        # Root should be first
        self.assertEqual(order[0], 1)
        # All edges should be oriented parent→child
        for u, v, _rel in edges:
            # u is the parent (closer to past), v is the child (closer to present)
            self.assertIsInstance(u, int)
            self.assertIsInstance(v, int)
        # Check specific edge directions: ancestors point TOWARD root
        edge_pairs = {(u, v) for u, v, _ in edges}
        # 2 (moder) -> 1 (mother): parent→child ✓
        self.assertIn((2, 1), edge_pairs)
        # 3 (modor) -> 2 (moder): parent→child ✓
        self.assertIn((3, 2), edge_pairs)
        # 4 (mōdēr) -> 1 (mother): parent→child ✓
        self.assertIn((4, 1), edge_pairs)
        # 1 -> 5 via 'compound' is excluded going down (allowlist)
        self.assertNotIn((1, 5), edge_pairs)

    def test_bfs_bidirectional_leaf(self):
        # Node 5 (motherfucker) has no descendants
        order, edges = etylearn.bfs_bidirectional(self.conn, 5, 40, 400)
        # Should include 5 and its ancestors (1, 2, 3, 4)
        self.assertIn(5, order)
        self.assertIn(1, order)
        # Root first
        self.assertEqual(order[0], 5)

    def test_emit_dot_highlight_root(self):
        order, edges = etylearn.bfs_bidirectional(self.conn, 1, 40, 400)
        dot = etylearn.emit_dot(1, order, edges, {}, conn=self.conn,
                                direction='TB', highlight_root=True)
        self.assertIn('rankdir=TB', dot)
        # default nodes are bare text: no border, no background
        self.assertIn('node [shape=plaintext', dot)
        # the root (trigger) node keeps a border + yellow background
        self.assertIn('penwidth=3', dot)
        self.assertIn('color="#333333"', dot)
        self.assertIn('fillcolor="#fff3cd"', dot)
        self.assertIn('shape=box', dot)
        # reconstructed nodes are plain text too, marked only by '*'
        self.assertNotIn('dashed', dot)
        self.assertIn('*mōdēr', dot)

    def test_emit_dot_no_highlight(self):
        order, edges = etylearn.bfs_ancestry(self.conn, 1, 40, 400)
        dot = etylearn.emit_dot(1, order, edges, {}, conn=self.conn,
                                direction='BT', highlight_root=False)
        self.assertIn('node [shape=plaintext', dot)
        self.assertNotIn('penwidth=3', dot)
        self.assertNotIn('fillcolor="#fff3cd"', dot)
        self.assertNotIn('shape=box', dot)

    def test_emit_dot_node_url_func_overrides_wiktionary(self):
        order, edges = etylearn.bfs_ancestry(self.conn, 1, 40, 400)

        def fake_url(source_id, lang, word, pos, etym_id):
            return f'/ancestry?word={word}&lang={lang}&source_id={source_id}'

        dot = etylearn.emit_dot(1, order, edges, {}, conn=self.conn,
                                node_url_func=fake_url)
        self.assertIn('URL="/ancestry?word=mother&lang=en&source_id=1"', dot)
        self.assertNotIn('en.wiktionary.org', dot)
        # default (no node_url_func) keeps Wiktionary URLs
        dot_default = etylearn.emit_dot(1, order, edges, {}, conn=self.conn)
        self.assertIn('URL="https://en.wiktionary.org/wiki/mother"',
                      dot_default)


class BuildTimeDisambiguationTests(unittest.TestCase):
    """Tests for _disambiguate_at_build and _resolve_parent_at_build."""

    def test_resolve_parent_exact_match(self):
        lookup = {
            ('enm', 'moder'): [(1, 'noun', 'A mother', 'mother')],
        }
        result = etylearn._resolve_parent_at_build(lookup, 'enm', 'moder', '')
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][0], 1)

    def test_resolve_parent_with_etym_id(self):
        lookup = {
            ('enm', 'moder'): [
                (1, 'noun', 'A mother', 'mother'),
                (2, 'noun', 'Another', 'other'),
            ],
        }
        result = etylearn._resolve_parent_at_build(lookup, 'enm', 'moder', 'mother')
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][0], 1)

    def test_resolve_parent_dangling(self):
        lookup = {}
        result = etylearn._resolve_parent_at_build(lookup, 'enm', 'moder', '')
        self.assertEqual(result, [])

    def test_resolve_parent_diacritic_fallback(self):
        # Entry stored as 'modor' (stripped), ref is 'mōdor' (with macron)
        lookup = {
            ('ang', 'modor'): [(1, 'noun', 'mother', '')],
        }
        result = etylearn._resolve_parent_at_build(lookup, 'ang', 'mōdor', '')
        self.assertEqual(len(result), 1)

    def test_resolve_parent_paren_unwrap_fallback(self):
        # stunōną case (user spec 2027-01-02): ref ine-pro:*(s)ten- has no
        # exact entry; the unwrap tier reaches the ine-pro:sten- entry
        lookup = {
            ('ine-pro', 'sten-'): [(1, 'root', 'to groan', '')],
        }
        result = etylearn._resolve_parent_at_build(
            lookup, 'ine-pro', '*(s)ten-', '')
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][0], 1)

    def test_resolve_parent_paren_exact_preferred(self):
        lookup = {
            ('ine-pro', '(s)ten-'): [(1, 'root', 'to thunder', '')],
            ('ine-pro', 'sten-'): [(2, 'root', 'to groan', '')],
            ('ine-pro', 'ten-'): [(3, 'root', 'to stretch', '')],
        }
        result = etylearn._resolve_parent_at_build(
            lookup, 'ine-pro', '*(s)ten-', '')
        self.assertEqual([c[0] for c in result], [1])

    def test_resolve_parent_paren_dropgroup_fallback(self):
        # no unwrap entry: the drop-group tier reaches ine-pro:ten-
        lookup = {
            ('ine-pro', 'ten-'): [(1, 'root', 'to stretch', '')],
        }
        result = etylearn._resolve_parent_at_build(
            lookup, 'ine-pro', '*(s)ten-', '')
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][0], 1)

    def test_disambiguate_single_candidate(self):
        candidates = [(1, 'noun', 'A mother', 'mother')]
        result = etylearn._disambiguate_at_build(
            candidates, 'child_id', 'child gloss', 'noun', 'edge gloss')
        self.assertEqual(result, 1)

    def test_disambiguate_etym_id_match(self):
        candidates = [
            (1, 'noun', 'Gloss A', 'id_a'),
            (2, 'noun', 'Gloss B', 'id_b'),
        ]
        result = etylearn._disambiguate_at_build(
            candidates, 'id_b', 'child gloss', 'noun', '')
        self.assertEqual(result, 2)

    def test_disambiguate_gloss_similarity(self):
        candidates = [
            (1, 'noun', 'A female parent', ''),
            (2, 'noun', 'Something completely different', ''),
        ]
        result = etylearn._disambiguate_at_build(
            candidates, '', 'A female parent who gives birth', 'noun', '')
        self.assertEqual(result, 1)

    def test_disambiguate_pos_match(self):
        candidates = [
            (1, 'verb', 'Same gloss', ''),
            (2, 'noun', 'Same gloss', ''),
        ]
        result = etylearn._disambiguate_at_build(
            candidates, '', 'Same gloss', 'noun', '')
        self.assertEqual(result, 2)

    def test_disambiguate_prefer_noun(self):
        candidates = [
            (1, 'verb', 'Gloss', ''),
            (2, 'noun', 'Gloss', ''),
        ]
        result = etylearn._disambiguate_at_build(
            candidates, '', 'Different gloss', 'adj', '')
        self.assertEqual(result, 2)

    def test_disambiguate_deterministic_fallback(self):
        candidates = [
            (3, 'adv', 'Gloss', ''),
            (1, 'adv', 'Gloss', ''),
            (2, 'adv', 'Gloss', ''),
        ]
        result = etylearn._disambiguate_at_build(
            candidates, '', 'Different', 'noun', '')
        self.assertEqual(result, 1)


class FormOfLemmaDisambiguationTests(unittest.TestCase):
    """form_of edges prefer lemma (non-form_of) candidates at build time.

    User report 2026-12-30: la:carnem's form_of ref 'carō' normalized to
    'caro' and matched 3 entries; gloss similarity picked the wrong one
    (the 'dative/ablative singular of caros' form) because inflection
    glosses resemble each other, instead of the 'flesh, meat' lemma.
    Scope locked to form_of edges (user decision 2026-12-30).
    """

    # (source_id, pos, gloss, etym_id, is_form) — the real la:caro trio
    CARO_CANDIDATES = [
        (1, 'noun', '1. flesh, meat of an animal; 2. flesh of the human body',
         '', False),
        (2, 'noun', 'dative/ablative singular of caros', '', True),
        (3, 'adj', 'dative/ablative masculine/neuter singular of cārus',
         '', True),
    ]
    CARNEM_GLOSS = 'accusative singular of carō'

    def test_form_of_prefers_lemma_despite_gloss_similarity(self):
        result = etylearn._disambiguate_at_build(
            self.CARO_CANDIDATES, '', self.CARNEM_GLOSS, 'noun',
            self.CARNEM_GLOSS, 'form_of')
        self.assertEqual(result, 1)

    def test_old_path_still_picks_form_without_the_tier(self):
        # Documents the bug being fixed: with rel='' (or any non-form_of
        # rel) the same candidates resolve via gloss similarity to the
        # inflected form, not the lemma.
        result = etylearn._disambiguate_at_build(
            self.CARO_CANDIDATES, '', self.CARNEM_GLOSS, 'noun',
            self.CARNEM_GLOSS, '')
        self.assertEqual(result, 2)
        result = etylearn._disambiguate_at_build(
            self.CARO_CANDIDATES, '', self.CARNEM_GLOSS, 'noun',
            self.CARNEM_GLOSS, 'inherited')
        self.assertEqual(result, 2)

    def test_form_of_all_candidates_forms_falls_through(self):
        candidates = [
            (1, 'noun', 'dative/ablative singular of caros', '', True),
            (2, 'noun', 'flesh, meat', '', True),
        ]
        # No non-form candidate: tier falls through, gloss similarity
        # decides as before.
        result = etylearn._disambiguate_at_build(
            candidates, '', self.CARNEM_GLOSS, 'noun',
            self.CARNEM_GLOSS, 'form_of')
        self.assertEqual(result, 1)

    def test_form_of_multiple_non_forms_continue_to_gloss_similarity(self):
        candidates = [
            (1, 'noun', 'flesh, meat of an animal', '', False),
            (2, 'noun', self.CARNEM_GLOSS, '', False),
            (3, 'noun', 'dative/ablative singular of caros', '', True),
        ]
        # Tier restricts to the two non-forms, then gloss similarity picks
        # the exact-gloss match among them.
        result = etylearn._disambiguate_at_build(
            candidates, '', self.CARNEM_GLOSS, 'noun',
            self.CARNEM_GLOSS, 'form_of')
        self.assertEqual(result, 2)

    def test_build_end_to_end_carnem_scenario(self):
        """Full two-pass build: carnem's form_of edge lands on the lemma."""
        import json
        with tempfile.TemporaryDirectory() as td:
            dump = os.path.join(td, 'test.jsonl')
            db = os.path.join(td, 'test.db')
            entries = [
                # the lemma (no form_of of its own)
                {'word': 'caro', 'lang': 'Latin', 'lang_code': 'la',
                 'pos': 'noun',
                 'senses': [{'glosses': ['flesh, meat of an animal']}]},
                # homograph: dative/ablative form of caros
                {'word': 'caro', 'lang': 'Latin', 'lang_code': 'la',
                 'pos': 'noun',
                 'senses': [{'glosses': ['dative/ablative singular of caros'],
                             'form_of': [{'word': 'caros'}]}]},
                # homograph: dat/abl form of cārus
                {'word': 'caro', 'lang': 'Latin', 'lang_code': 'la',
                 'pos': 'adj',
                 'senses': [{'glosses': ['dative/ablative masculine/neuter '
                                         'singular of cārus'],
                             'form_of': [{'word': 'cārus'}]}]},
                # the inflected form, ref carries a macron
                {'word': 'carnem', 'lang': 'Latin', 'lang_code': 'la',
                 'pos': 'noun',
                 'senses': [{'glosses': ['accusative singular of carō'],
                             'form_of': [{'word': 'carō'}]}]},
            ]
            with open(dump, 'w', encoding='utf-8') as f:
                for e in entries:
                    f.write(json.dumps(e, ensure_ascii=False) + '\n')
            etylearn.cmd_build(SimpleNamespace(
                dump=dump, db=db, limit=0, sync_lite=False))
            conn = etylearn.open_db(db)
            try:
                child = conn.execute(
                    "SELECT source_id FROM entries WHERE word='carnem'"
                ).fetchone()['source_id']
                lemma = conn.execute(
                    "SELECT source_id FROM entries WHERE word='caro' "
                    "AND gloss LIKE 'flesh%'"
                ).fetchone()['source_id']
                edges = conn.execute(
                    'SELECT parent_source_id, rel FROM edges '
                    'WHERE child_source_id=?', (child,)).fetchall()
                self.assertEqual(len(edges), 1)
                self.assertEqual(edges[0]['rel'], 'form_of')
                self.assertEqual(edges[0]['parent_source_id'], lemma)
            finally:
                conn.close()


class TwoPassBuildTests(unittest.TestCase):
    """End-to-end tests for the two-pass build with integer IDs."""

    def _write_dump(self, path, entries):
        import json
        with open(path, 'w', encoding='utf-8') as f:
            for e in entries:
                f.write(json.dumps(e, ensure_ascii=False) + '\n')

    def test_build_creates_integer_schema(self):
        with tempfile.TemporaryDirectory() as td:
            dump = os.path.join(td, 'test.jsonl')
            db = os.path.join(td, 'test.db')
            self._write_dump(dump, [
                {'word': 'mother', 'lang': 'English', 'lang_code': 'en',
                 'pos': 'noun',
                 'etymology_templates': [
                     {'name': 'inh', 'args': {'1': 'en', '2': 'enm', '3': 'moder'}},
                 ]},
                {'word': 'moder', 'lang': 'Middle English', 'lang_code': 'enm',
                 'pos': 'noun', 'etymology_templates': []},
            ])
            etylearn.cmd_build(SimpleNamespace(
                dump=dump, db=db, limit=0, sync_lite=False))
            conn = etylearn.open_db(db)
            # Check schema
            cols = {r['name'] for r in conn.execute('PRAGMA table_info(entries)')}
            self.assertIn('source_id', cols)
            self.assertIn('line_no', cols)
            self.assertIn('byte_offset', cols)
            edge_cols = {r['name'] for r in conn.execute('PRAGMA table_info(edges)')}
            self.assertIn('child_source_id', edge_cols)
            self.assertIn('parent_source_id', edge_cols)
            self.assertNotIn('child_lang', edge_cols)
            # Check data
            n_entries = conn.execute('SELECT COUNT(*) FROM entries').fetchone()[0]
            self.assertEqual(n_entries, 2)
            n_edges = conn.execute('SELECT COUNT(*) FROM edges').fetchone()[0]
            self.assertEqual(n_edges, 1)
            conn.close()

    def test_build_skips_dangling_refs(self):
        with tempfile.TemporaryDirectory() as td:
            dump = os.path.join(td, 'test.jsonl')
            db = os.path.join(td, 'test.db')
            self._write_dump(dump, [
                {'word': 'child', 'lang': 'English', 'lang_code': 'en',
                 'pos': 'noun',
                 'etymology_templates': [
                     {'name': 'inh', 'args': {'1': 'en', '2': 'enm', '3': 'nonexistent'}},
                 ]},
            ])
            etylearn.cmd_build(SimpleNamespace(
                dump=dump, db=db, limit=0, sync_lite=False))
            conn = etylearn.open_db(db)
            n_edges = conn.execute('SELECT COUNT(*) FROM edges').fetchone()[0]
            self.assertEqual(n_edges, 0)
            conn.close()

    def test_build_resolves_edges_to_source_ids(self):
        with tempfile.TemporaryDirectory() as td:
            dump = os.path.join(td, 'test.jsonl')
            db = os.path.join(td, 'test.db')
            self._write_dump(dump, [
                {'word': 'mother', 'lang': 'English', 'lang_code': 'en',
                 'pos': 'noun',
                 'etymology_templates': [
                     {'name': 'inh', 'args': {'1': 'en', '2': 'enm', '3': 'moder'}},
                 ]},
                {'word': 'moder', 'lang': 'Middle English', 'lang_code': 'enm',
                 'pos': 'noun', 'etymology_templates': []},
            ])
            etylearn.cmd_build(SimpleNamespace(
                dump=dump, db=db, limit=0, sync_lite=False))
            conn = etylearn.open_db(db)
            row = conn.execute(
                'SELECT child_source_id, parent_source_id, rel FROM edges'
            ).fetchone()
            self.assertIsNotNone(row)
            child_info = etylearn.get_entry_info(conn, row['child_source_id'])
            parent_info = etylearn.get_entry_info(conn, row['parent_source_id'])
            self.assertEqual(child_info['word'], 'mother')
            self.assertEqual(parent_info['word'], 'moder')
            self.assertEqual(row['rel'], 'inherited')
            conn.close()


class SecondaryAffixSuppressionTests(unittest.TestCase):
    """Build skips later affix-family templates after a primary one.

    Once an entry's first affix-family template (af/suffix/prefix/confix,
    including ety :af and friends) stores an edge, edges from its later
    affix-family templates are dropped. All edges of the primary template
    itself are kept; non-affix templates (inh/der/root/com/...) and
    dangling-first-template fallback are unaffected.
    """

    def _write_dump(self, path, entries):
        import json
        with open(path, 'w', encoding='utf-8') as f:
            for e in entries:
                f.write(json.dumps(e, ensure_ascii=False) + '\n')

    def _build(self, td, entries):
        dump = os.path.join(td, 'test.jsonl')
        db = os.path.join(td, 'test.db')
        self._write_dump(dump, entries)
        etylearn.cmd_build(SimpleNamespace(
            dump=dump, db=db, limit=0, sync_lite=False))
        # Return the db PATH, not an open connection: on Windows an open
        # SQLite connection locks the file, and TemporaryDirectory.cleanup
        # runs when the test's with-block exits — BEFORE unittest
        # addCleanup callbacks — so a conn registered via addCleanup would
        # still be open and rmtree would fail with WinError 32. (The cloud
        # session's Linux runs never hit this; fixed locally during the
        # 2026-12-30 evening merge.) _parent_rels opens/closes per call.
        return db

    def _parent_rels(self, db_path, word):
        """Set of (parent_word, rel) for the entry named word."""
        conn = etylearn.open_db(db_path)
        try:
            row = conn.execute(
                'SELECT source_id FROM entries WHERE word = ?', (word,)).fetchone()
            self.assertIsNotNone(row)
            out = set()
            for pid, rel, _gloss in etylearn.get_parents(conn, row['source_id']):
                info = etylearn.get_entry_info(conn, pid)
                out.add((info['word'], rel))
            return out
        finally:
            conn.close()

    def _affix_entry(self, word, templates):
        return {'word': word, 'lang': 'English', 'lang_code': 'en',
                'pos': 'noun', 'etymology_templates': templates}

    def _parent_entries(self, *words):
        return [{'word': w, 'lang': 'English', 'lang_code': 'en',
                 'pos': 'noun', 'etymology_templates': []} for w in words]

    def test_secondary_affix_template_suppressed(self):
        entries = [self._affix_entry('child', [
            {'name': 'af', 'args': {'1': 'en', '2': 'base', '3': '-suf'}},
            {'name': 'af', 'args': {'1': 'en', '2': 'base', '3': '-altsuf'}},
        ])] + self._parent_entries('base', '-suf', '-altsuf')
        with tempfile.TemporaryDirectory() as td:
            conn = self._build(td, entries)
            self.assertEqual(self._parent_rels(conn, 'child'),
                             {('base', 'affix-base'), ('-suf', 'affix')})

    def test_same_template_multi_edge_all_primary(self):
        entries = [self._affix_entry('child', [
            {'name': 'af', 'args': {'1': 'en', '2': 'base', '3': '-suf'}},
        ])] + self._parent_entries('base', '-suf')
        with tempfile.TemporaryDirectory() as td:
            conn = self._build(td, entries)
            self.assertEqual(self._parent_rels(conn, 'child'),
                             {('base', 'affix-base'), ('-suf', 'affix')})

    def test_dangling_first_affix_template_does_not_trigger(self):
        entries = [self._affix_entry('child', [
            {'name': 'af', 'args': {'1': 'en', '2': 'ghost', '3': '-ghostsuf'}},
            {'name': 'af', 'args': {'1': 'en', '2': 'base', '3': '-suf'}},
            {'name': 'af', 'args': {'1': 'en', '2': 'base', '3': '-altsuf'}},
        ])] + self._parent_entries('base', '-suf', '-altsuf')
        with tempfile.TemporaryDirectory() as td:
            conn = self._build(td, entries)
            # First template dangles -> second becomes primary, third dropped.
            self.assertEqual(self._parent_rels(conn, 'child'),
                             {('base', 'affix-base'), ('-suf', 'affix')})

    def test_cross_type_within_family_suppressed(self):
        entries = [self._affix_entry('child', [
            {'name': 'af', 'args': {'1': 'en', '2': 'base', '3': '-suf'}},
            {'name': 'suffix', 'args': {'1': 'en', '2': 'base', '3': '-altsuf'}},
            {'name': 'prefix', 'args': {'1': 'en', '2': 'pre-', '3': 'base'}},
        ])] + self._parent_entries('base', '-suf', '-altsuf', 'pre-')
        with tempfile.TemporaryDirectory() as td:
            conn = self._build(td, entries)
            self.assertEqual(self._parent_rels(conn, 'child'),
                             {('base', 'affix-base'), ('-suf', 'affix')})

    def test_ety_affix_relation_counts_as_family(self):
        entries = [self._affix_entry('child', [
            {'name': 'ety', 'args': {'1': 'en', '2': ':af',
                                     '3': 'base', '4': '-suf'}},
            {'name': 'af', 'args': {'1': 'en', '2': 'base', '3': '-altsuf'}},
        ])] + self._parent_entries('base', '-suf', '-altsuf')
        with tempfile.TemporaryDirectory() as td:
            conn = self._build(td, entries)
            self.assertEqual(self._parent_rels(conn, 'child'),
                             {('base', 'affix-base'), ('-suf', 'affix')})

    def test_non_affix_templates_unaffected(self):
        entries = [
            self._affix_entry('child', [
                {'name': 'af', 'args': {'1': 'en', '2': 'base', '3': '-suf'}},
                {'name': 'inh', 'args': {'1': 'en', '2': 'enm', '3': 'ancestor'}},
                {'name': 'root', 'args': {'1': 'en', '2': 'ine-pro',
                                          '3': 'r1', '4': 'r2'}},
                {'name': 'com', 'args': {'1': 'en', '2': 'c1', '3': 'c2'}},
                {'name': 'af', 'args': {'1': 'en', '2': 'base', '3': '-altsuf'}},
            ]),
            self._affix_entry('suppletive', [
                {'name': 'inh', 'args': {'1': 'en', '2': 'enm', '3': 'ancestor'}},
                {'name': 'inh', 'args': {'1': 'en', '2': 'enm', '3': 'otheranc'}},
            ]),
        ] + self._parent_entries('base', '-suf', '-altsuf', 'c1', 'c2')
        entries += [
            {'word': 'ancestor', 'lang': 'Middle English', 'lang_code': 'enm',
             'pos': 'noun', 'etymology_templates': []},
            {'word': 'otheranc', 'lang': 'Middle English', 'lang_code': 'enm',
             'pos': 'noun', 'etymology_templates': []},
            {'word': 'r1', 'lang': 'PIE', 'lang_code': 'ine-pro',
             'pos': 'noun', 'etymology_templates': []},
            {'word': 'r2', 'lang': 'PIE', 'lang_code': 'ine-pro',
             'pos': 'noun', 'etymology_templates': []},
        ]
        with tempfile.TemporaryDirectory() as td:
            conn = self._build(td, entries)
            self.assertEqual(self._parent_rels(conn, 'child'), {
                ('base', 'affix-base'), ('-suf', 'affix'),
                ('ancestor', 'inherited'),
                ('r1', 'root'), ('r2', 'root'),
                ('c1', 'compound'), ('c2', 'compound'),
            })
            # es:ir-style multiple inh origins all kept.
            self.assertEqual(self._parent_rels(conn, 'suppletive'),
                             {('ancestor', 'inherited'),
                              ('otheranc', 'inherited')})

    def test_ety_inh_does_not_trigger_suppression(self):
        entries = [
            self._affix_entry('child', [
                {'name': 'ety', 'args': {'1': 'en', '2': ':inh',
                                         '3': 'enm:ancestor'}},
                {'name': 'af', 'args': {'1': 'en', '2': 'base', '3': '-suf'}},
                {'name': 'af', 'args': {'1': 'en', '2': 'base', '3': '-altsuf'}},
            ]),
        ] + self._parent_entries('base', '-suf', '-altsuf') + [
            {'word': 'ancestor', 'lang': 'Middle English', 'lang_code': 'enm',
             'pos': 'noun', 'etymology_templates': []},
        ]
        with tempfile.TemporaryDirectory() as td:
            conn = self._build(td, entries)
            self.assertEqual(self._parent_rels(conn, 'child'), {
                ('ancestor', 'inherited'),
                ('base', 'affix-base'), ('-suf', 'affix'),
            })

    def test_extract_entry_tagged_aligns_with_extract_entry(self):
        obj = self._affix_entry('child', [
            {'name': 'inh', 'args': {'1': 'en', '2': 'enm', '3': 'ancestor'}},
            {'name': 'af', 'args': {'1': 'en', '2': 'base', '3': '-suf'}},
            {'name': 'ety', 'args': {'1': 'en', '2': ':af',
                                     '3': 'base2', '4': '-suf2'}},
            {'name': 'com', 'args': {'1': 'en', '2': 'c1', '3': 'c2'}},
        ])
        entry_ids, edges = etylearn.extract_entry(obj)
        entry_ids2, edges2, tags = etylearn.extract_entry_tagged(obj)
        self.assertEqual(entry_ids, entry_ids2)
        self.assertEqual(edges, edges2)
        self.assertEqual(len(edges), len(tags))
        # inh -> not affix; af -> affix (both edges, same template index);
        # ety :af -> affix; com -> not affix.
        self.assertEqual([t[1] for t in tags],
                         [False, True, True, True, True, False, False])
        self.assertEqual([t[0] for t in tags], [0, 1, 1, 2, 2, 3, 3])


class TriggerFileTests(unittest.TestCase):
    """triggers.json loading: object shape, field defaults, file consistency."""

    def test_load_triggers_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'triggers.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump([{'word': 'mother', 'lang': 'en'},
                           {'word': 'Zeit', 'lang': 'de', 'render': False,
                            'reason': 'core word'}], f)
            entries = make_lite.load_triggers(path)
        self.assertEqual(entries, [
            {'word': 'mother', 'lang': 'en', 'render': True, 'reason': ''},
            {'word': 'Zeit', 'lang': 'de', 'render': False,
             'reason': 'core word'},
        ])

    def test_committed_file_matches_module_list(self):
        # The module-level TRIGGERS is loaded from the committed file at
        # import time; reloading must give the same entries.
        self.assertEqual(make_lite.TRIGGERS,
                         make_lite.load_triggers(make_lite.TRIGGERS_PATH))
        self.assertTrue(make_lite.TRIGGERS)
        for entry in make_lite.TRIGGERS:
            self.assertEqual(set(entry), {'word', 'lang', 'render', 'reason'})


class FormOfEdgeTests(unittest.TestCase):
    """form_of linkage (sense-level + word-level) captured as rel 'form_of'.

    User spec 2026-12-30: capture ALL form_of edges under their own rel so
    they can be excluded at query time. Motivating case: ine-pro wédōr ->
    wódr̥/wédr̥ 'collective of', which exists only as sense-level form_of
    (the entry has no etymology templates at all).
    """

    def test_sense_level_collective_no_templates(self):
        obj = {'word': 'wédōr', 'lang_code': 'ine-pro', 'pos': 'noun',
               'senses': [{'glosses': ['collective of *wódr̥ or *wédr̥'],
                           'form_of': [{'word': 'wódr̥'}, {'word': 'wédr̥'}]}]}
        entry_ids, edges = etylearn.extract_entry(obj)
        self.assertEqual(entry_ids, [])
        self.assertEqual(edges, [
            ('ine-pro', 'wédōr', '', 'ine-pro', 'wódr̥', '', 'form_of',
             'collective of *wódr̥ or *wédr̥'),
            ('ine-pro', 'wédōr', '', 'ine-pro', 'wédr̥', '', 'form_of',
             'collective of *wódr̥ or *wédr̥'),
        ])

    def test_word_level_form_of_uses_entry_gloss(self):
        obj = {'word': 'om', 'lang_code': 'ro', 'pos': 'verb',
               'senses': [{'glosses': ['might']}],
               'form_of': [{'word': 'vrea'}]}
        _ids, edges = etylearn.extract_entry(obj)
        self.assertEqual(edges, [
            ('ro', 'om', '', 'ro', 'vrea', '', 'form_of', 'might')])

    def test_templates_and_form_of_coexist(self):
        obj = {'word': 'x', 'lang_code': 'en', 'etymology_templates': [
                   {'name': 'inh', 'args': {'1': 'en', '2': 'enm', '3': 'y'}}],
               'senses': [{'glosses': ['plural of y'],
                           'form_of': [{'word': 'y'}]}]}
        _ids, edges = etylearn.extract_entry(obj)
        self.assertEqual(sorted(e[6] for e in edges), ['form_of', 'inherited'])

    def test_self_reference_skipped(self):
        obj = {'word': 'mice', 'lang_code': 'en',
               'senses': [{'glosses': ['plural of mice'],
                           'form_of': [{'word': 'mice'}]}]}
        _ids, edges = etylearn.extract_entry(obj)
        self.assertEqual(edges, [])

    def test_duplicate_targets_deduped_first_gloss_wins(self):
        obj = {'word': 'x', 'lang_code': 'en',
               'senses': [{'glosses': ['first'], 'form_of': [{'word': 'y'}]},
                          {'glosses': ['second'], 'form_of': [{'word': 'y'}]}]}
        _ids, edges = etylearn.extract_entry(obj)
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0][7], 'first')

    def test_star_and_annotation_cleaned(self):
        obj = {'word': 'batizô', 'lang_code': 'gem-pro',
               'senses': [{'glosses': ['comparative degree of *gōdaz'],
                           'form_of': [{'word': '*gōdaz<id:x>'}]}]}
        _ids, edges = etylearn.extract_entry(obj)
        self.assertEqual(edges, [
            ('gem-pro', 'batizô', '', 'gem-pro', 'gōdaz', '', 'form_of',
             'comparative degree of *gōdaz')])

    def test_plain_string_items_tolerated(self):
        obj = {'word': 'x', 'lang_code': 'en',
               'senses': [{'glosses': ['g'], 'form_of': ['y', 42, None]}]}
        _ids, edges = etylearn.extract_entry(obj)
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0][4], 'y')

    def test_child_id_carries_main_etym_id(self):
        obj = {'word': 'x', 'lang_code': 'en', 'etymology_templates': [
                   {'name': 'etymon', 'args': {'1': 'en', 'id': 'eid',
                                               '2': ':inh', '3': 'enm:y'}}],
               'senses': [{'glosses': ['g'], 'form_of': [{'word': 'z'}]}]}
        entry_ids, edges = etylearn.extract_entry(obj)
        self.assertEqual(entry_ids, ['eid'])
        fo = [e for e in edges if e[6] == 'form_of']
        self.assertEqual(len(fo), 1)
        self.assertEqual(fo[0][2], 'eid')

    def test_has_form_of(self):
        self.assertTrue(etylearn.has_form_of(
            {'word': 'x', 'lang_code': 'en', 'form_of': [{'word': 'y'}]}))
        self.assertTrue(etylearn.has_form_of(
            {'word': 'x', 'lang_code': 'en',
             'senses': [{'form_of': [{'word': 'y'}]}]}))
        self.assertFalse(etylearn.has_form_of(
            {'word': 'x', 'lang_code': 'en', 'senses': [{'glosses': ['g']}]}))
        self.assertFalse(etylearn.has_form_of({'word': 'x', 'lang_code': 'en'}))


class FormOfBuildTests(unittest.TestCase):
    """Two-pass build picks up form_of edges on template-less lines, and
    query-time exclusion (exclude_rels) removes them from BFS + webapp."""

    def _write_dump(self, path, entries):
        import json
        with open(path, 'w', encoding='utf-8') as f:
            for e in entries:
                f.write(json.dumps(e, ensure_ascii=False) + '\n')

    def _build(self, td, entries):
        dump = os.path.join(td, 'test.jsonl')
        db = os.path.join(td, 'test.db')
        self._write_dump(dump, entries)
        etylearn.cmd_build(SimpleNamespace(
            dump=dump, db=db, limit=0, sync_lite=False))
        return dump, db

    def test_build_captures_form_of_without_templates(self):
        with tempfile.TemporaryDirectory() as td:
            _dump, db = self._build(td, [
                {'word': 'wédōr', 'lang': 'Proto-Indo-European',
                 'lang_code': 'ine-pro', 'pos': 'noun',
                 'senses': [{'glosses': ['collective of *wódr̥'],
                             'form_of': [{'word': 'wódr̥'}]}]},
                {'word': 'wódr̥', 'lang': 'Proto-Indo-European',
                 'lang_code': 'ine-pro', 'pos': 'noun',
                 'senses': [{'glosses': ['water']}]},
            ])
            conn = etylearn.open_db(db)
            rows = list(conn.execute(
                'SELECT child_source_id, parent_source_id, rel, gloss '
                'FROM edges'))
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertEqual(row['rel'], 'form_of')
            self.assertEqual(row['gloss'], 'collective of *wódr̥')
            child = etylearn.get_entry_info(conn, row['child_source_id'])
            parent = etylearn.get_entry_info(conn, row['parent_source_id'])
            self.assertEqual(child['word'], 'wédōr')
            self.assertEqual(parent['word'], 'wódr̥')
            # BFS includes the edge by default...
            _order, bfs_edges = etylearn.bfs_ancestry(
                conn, row['child_source_id'], 40, 400)
            self.assertEqual(len(bfs_edges), 1)
            # ...and exclude_rels removes it at query time
            _order, bfs_edges = etylearn.bfs_ancestry(
                conn, row['child_source_id'], 40, 400,
                exclude_rels=frozenset({'form_of'}))
            self.assertEqual(bfs_edges, [])
            conn.close()

    def test_build_skips_dangling_form_of(self):
        with tempfile.TemporaryDirectory() as td:
            _dump, db = self._build(td, [
                {'word': 'wédōr', 'lang': 'Proto-Indo-European',
                 'lang_code': 'ine-pro', 'pos': 'noun',
                 'senses': [{'glosses': ['collective of *wódr̥'],
                             'form_of': [{'word': 'nonexistent'}]}]},
            ])
            conn = etylearn.open_db(db)
            n_edges = conn.execute('SELECT COUNT(*) FROM edges').fetchone()[0]
            self.assertEqual(n_edges, 0)
            conn.close()

    def test_webapp_exclude_rels_param(self):
        with tempfile.TemporaryDirectory() as td:
            _dump, db = self._build(td, [
                {'word': 'wédōr', 'lang': 'Proto-Indo-European',
                 'lang_code': 'ine-pro', 'pos': 'noun',
                 'senses': [{'glosses': ['collective of *wódr̥'],
                             'form_of': [{'word': 'wódr̥'}]}]},
                {'word': 'wódr̥', 'lang': 'Proto-Indo-European',
                 'lang_code': 'ine-pro', 'pos': 'noun',
                 'senses': [{'glosses': ['water']}]},
            ])
            old_db_path = webapp.DB_PATH
            webapp.DB_PATH = db
            try:
                data = webapp.ancestry_data('wédōr', 'ine-pro')
                self.assertIn('form_of', data['dot'])
                data = webapp.ancestry_data(
                    'wédōr', 'ine-pro',
                    exclude_rels=frozenset({'form_of'}))
                self.assertNotIn('form_of', data['dot'])
            finally:
                webapp.DB_PATH = old_db_path


class FormOfDirectionTests(unittest.TestCase):
    """form_of is upward-only (user spec 2026-12-30): kept in bfs_ancestry,
    skipped in bfs_descendants and the down half of bfs_bidirectional —
    otherwise lemma pages drown in inflected forms. Since the
    DOWNWARD_ALLOWED_RELS allowlist (same spec session) the skip is
    subsumed: form_of is simply not an allowed downward rel."""

    def setUp(self):
        # 2 (mice) --form_of--> 1 (mouse); 2 --inherited--> 3 (mous);
        # 4 (mousehole) --derived--> 1 (mouse)
        self.conn = _make_id_db(
            entries=[
                (1, 'en', 'mouse', 'noun', '', 'A mouse'),
                (2, 'en', 'mice', 'noun', '', 'Plural of mouse'),
                (3, 'enm', 'mous', 'noun', '', 'A mouse'),
                (4, 'en', 'mousehole', 'noun', '', 'A mouse hole'),
            ],
            edges=[
                (2, 1, 'form_of'),
                (2, 3, 'inherited'),
                (4, 1, 'derived'),
            ])

    def tearDown(self):
        self.conn.close()

    def test_ancestry_keeps_form_of(self):
        order, edges = etylearn.bfs_ancestry(self.conn, 2, 40, 400)
        self.assertEqual(set(order), {1, 2, 3})
        self.assertIn((1, 2, 'form_of'), edges)
        self.assertIn((3, 2, 'inherited'), edges)

    def test_descendants_skip_form_of(self):
        order, edges = etylearn.bfs_descendants(self.conn, 1, 40, 400)
        # mouse's inflected form (mice, via form_of) is NOT a descendant;
        # the derived word (mousehole) still is.
        self.assertEqual(set(order), {1, 4})
        self.assertEqual(edges, [(1, 4, 'derived')])

    def test_descendants_keep_other_rels(self):
        order, edges = etylearn.bfs_descendants(self.conn, 3, 40, 400)
        self.assertEqual(set(order), {2, 3})
        self.assertEqual(edges, [(3, 2, 'inherited')])

    def test_descendants_explicit_exclude_still_works(self):
        order, edges = etylearn.bfs_descendants(
            self.conn, 1, 40, 400, exclude_rels=frozenset({'derived'}))
        self.assertEqual(order, [1])
        self.assertEqual(edges, [])

    def test_bidirectional_form_of_only_upward(self):
        # From the lemma: the inflected form is not reached going down.
        order, edges = etylearn.bfs_bidirectional(self.conn, 1, 40, 400)
        self.assertEqual(set(order), {1, 4})
        self.assertNotIn(2, order)
        self.assertFalse(any(r == 'form_of' for _u, _v, r in edges))
        # From the inflected form: the lemma IS reached going up.
        order, edges = etylearn.bfs_bidirectional(self.conn, 2, 40, 400)
        self.assertEqual(set(order), {1, 2, 3})
        self.assertIn((1, 2, 'form_of'), edges)


class DownwardAllowlistTests(unittest.TestCase):
    """Downward traversal follows ONLY DOWNWARD_ALLOWED_RELS (user spec
    2026-12-30: 'downwards edges should only be inh/bor/der and similar,
    and ety/etymon — no affix family, no compound, etc'). Upward keeps
    all rels; exclude_rels applies on top of the allowlist. Bare
    ety/etymon edges are stored as 'derived', so they are covered."""

    ALLOWED = ['inherited', 'derived', 'borrowed', 'learned borrowing',
               'semi-learned borrowing', 'root', 'back-formation',
               'calque', 'partial calque']
    EXCLUDED = ['form_of', 'affix', 'affix-base', 'suffix', 'suffix-base',
                'prefix', 'prefix-base', 'confix', 'confix-base',
                'compound', 'surface analysis', 'blend', 'clipping']

    def setUp(self):
        # Node 1 (en:base) is the hub; node 2 (enm:oldbase) its parent
        # via 'inherited'. Nodes 10.. are children of 1 via each allowed
        # rel, nodes 20.. via each excluded rel (edges are child->parent).
        entries = [(1, 'en', 'base', 'noun', '', 'base'),
                   (2, 'enm', 'oldbase', 'noun', '', 'old base')]
        edges = [(1, 2, 'inherited')]
        for i, rel in enumerate(self.ALLOWED):
            entries.append((10 + i, 'en', f'allowed{i}', 'noun', '', rel))
            edges.append((10 + i, 1, rel))
        for i, rel in enumerate(self.EXCLUDED):
            entries.append((20 + i, 'en', f'excluded{i}', 'noun', '', rel))
            edges.append((20 + i, 1, rel))
        self.conn = _make_id_db(entries=entries, edges=edges)
        self.allowed_ids = {10 + i for i in range(len(self.ALLOWED))}
        self.excluded_ids = {20 + i for i in range(len(self.EXCLUDED))}

    def tearDown(self):
        self.conn.close()

    def test_descendants_follow_only_allowed_rels(self):
        order, edges = etylearn.bfs_descendants(self.conn, 1, 40, 400)
        self.assertEqual(set(order), {1} | self.allowed_ids)
        self.assertEqual({r for _u, _v, r in edges}, set(self.ALLOWED))
        self.assertFalse(self.excluded_ids & set(order))

    def test_ancestry_keeps_excluded_rels(self):
        # Upward is unfiltered: every excluded rel still reaches the hub.
        for i, rel in enumerate(self.EXCLUDED):
            sid = 20 + i
            order, edges = etylearn.bfs_ancestry(self.conn, sid, 40, 400)
            self.assertIn(1, order, rel)
            self.assertIn((1, sid, rel), edges, rel)

    def test_exclude_rels_applies_on_top_of_allowlist(self):
        order, edges = etylearn.bfs_descendants(
            self.conn, 1, 40, 400, exclude_rels=frozenset({'derived'}))
        self.assertNotIn(11, order)  # node 11 = ALLOWED[1] 'derived' child
        self.assertIn(10, order)
        self.assertEqual({r for _u, _v, r in edges},
                         set(self.ALLOWED) - {'derived'})

    def test_bidirectional_down_filtered_up_kept(self):
        # From the hub: parent (node 2) plus only allowed-rel children.
        order, edges = etylearn.bfs_bidirectional(self.conn, 1, 40, 400)
        self.assertEqual(set(order), {1, 2} | self.allowed_ids)
        # From an excluded-rel child (compound): the hub IS reached going
        # up (compound kept upward), oriented parent->child in the output.
        cid = 20 + self.EXCLUDED.index('compound')
        order, edges = etylearn.bfs_bidirectional(self.conn, cid, 40, 400)
        self.assertIn(1, order)
        self.assertIn((1, cid, 'compound'), edges)


class FormOfWebappDirectionTests(unittest.TestCase):
    """Webapp bidirectional graph: form_of visible above the root only."""

    def _write_dump(self, path, entries):
        import json
        with open(path, 'w', encoding='utf-8') as f:
            for e in entries:
                f.write(json.dumps(e, ensure_ascii=False) + '\n')

    def test_form_of_upward_only_in_webapp_graph(self):
        with tempfile.TemporaryDirectory() as td:
            dump = os.path.join(td, 'test.jsonl')
            db = os.path.join(td, 'test.db')
            self._write_dump(dump, [
                {'word': 'wédōr', 'lang': 'Proto-Indo-European',
                 'lang_code': 'ine-pro', 'pos': 'noun',
                 'senses': [{'glosses': ['collective of *wódr̥'],
                             'form_of': [{'word': 'wódr̥'}]}]},
                {'word': 'wódr̥', 'lang': 'Proto-Indo-European',
                 'lang_code': 'ine-pro', 'pos': 'noun',
                 'senses': [{'glosses': ['water']}]},
            ])
            etylearn.cmd_build(SimpleNamespace(
                dump=dump, db=db, limit=0, sync_lite=False))
            old_db_path = webapp.DB_PATH
            webapp.DB_PATH = db
            try:
                # From the collective: the lemma is an ancestor (up) — kept.
                data = webapp.ancestry_data('wédōr', 'ine-pro')
                self.assertIn('form_of', data['dot'])
                self.assertIn('wódr̥', data['dot'])
                # From the lemma: the collective would be a descendant
                # (down) via form_of — excluded.
                data = webapp.ancestry_data('wódr̥', 'ine-pro')
                self.assertNotIn('form_of', data['dot'])
                self.assertNotIn('wédōr', data['dot'])
            finally:
                webapp.DB_PATH = old_db_path


class DownwardAllowlistWebappTests(unittest.TestCase):
    """Webapp bidirectional graph: compound edges visible above the root
    only, never below (DOWNWARD_ALLOWED_RELS, user spec 2026-12-30)."""

    def _write_dump(self, path, entries):
        import json
        with open(path, 'w', encoding='utf-8') as f:
            for e in entries:
                f.write(json.dumps(e, ensure_ascii=False) + '\n')

    def test_compound_down_excluded_up_kept_in_webapp_graph(self):
        with tempfile.TemporaryDirectory() as td:
            dump = os.path.join(td, 'test.jsonl')
            db = os.path.join(td, 'test.db')
            self._write_dump(dump, [
                {'word': 'motherfucker', 'lang': 'English', 'lang_code': 'en',
                 'pos': 'noun', 'etymology_templates': [
                     {'name': 'com', 'args': {'1': 'en', '2': 'mother',
                                              '3': 'fucker'}}]},
                {'word': 'mother', 'lang': 'English', 'lang_code': 'en',
                 'pos': 'noun', 'etymology_templates': []},
                {'word': 'fucker', 'lang': 'English', 'lang_code': 'en',
                 'pos': 'noun', 'etymology_templates': []},
            ])
            etylearn.cmd_build(SimpleNamespace(
                dump=dump, db=db, limit=0, sync_lite=False))
            old_db_path = webapp.DB_PATH
            webapp.DB_PATH = db
            try:
                # From the component: the compound word would be a
                # descendant via 'compound' — excluded going down.
                data = webapp.ancestry_data('mother', 'en')
                self.assertNotIn('compound', data['dot'])
                self.assertNotIn('motherfucker', data['dot'])
                # From the compound word itself: the component IS an
                # ancestor via 'compound' — kept going up.
                data = webapp.ancestry_data('motherfucker', 'en')
                self.assertIn('compound', data['dot'])
                self.assertIn('mother', data['dot'])
            finally:
                webapp.DB_PATH = old_db_path


class UnknownLangTriggerTests(unittest.TestCase):
    """Sync skips triggers whose lang is absent from the DB (warns, no
    crash) — a trigger with an unknown lang must never break the sync or
    the tests."""

    def _write_dump(self, path, entries):
        import json
        with open(path, 'w', encoding='utf-8') as f:
            for e in entries:
                f.write(json.dumps(e, ensure_ascii=False) + '\n')

    def test_closure_and_examples_skip_unknown_lang(self):
        with tempfile.TemporaryDirectory() as td:
            dump = os.path.join(td, 'test.jsonl')
            db = os.path.join(td, 'test.db')
            self._write_dump(dump, [
                {'word': 'mother', 'lang': 'English', 'lang_code': 'en',
                 'pos': 'noun', 'etymology_templates': [
                     {'name': 'inh', 'args': {'1': 'en', '2': 'enm',
                                              '3': 'moder'}}]},
                {'word': 'moder', 'lang': 'Middle English',
                 'lang_code': 'enm', 'pos': 'noun',
                 'etymology_templates': []},
            ])
            etylearn.cmd_build(SimpleNamespace(
                dump=dump, db=db, limit=0, sync_lite=False))
            conn = etylearn.open_db(db)
            try:
                log = logging.getLogger('test')
                triggers = [{'word': 'mother', 'lang': 'en'},
                            {'word': 'vind', 'lang': 'zz-nope'}]
                with self.assertLogs('test', level='WARNING') as captured:
                    nodes = make_lite.compute_closure(
                        conn, triggers, 100, 100000, log)
                self.assertIn(('en', 'mother'), nodes)
                self.assertIn(('enm', 'moder'), nodes)
                self.assertTrue(any('zz-nope' in line
                                    for line in captured.output))
                out_dir = os.path.join(td, 'examples')
                with self.assertLogs('test', level='WARNING'):
                    written = make_lite.write_examples(
                        conn, triggers, out_dir, log)
                self.assertEqual(written, ['mother_en.md'])
                self.assertEqual(
                    sorted(os.listdir(out_dir)), ['data', 'mother_en.md'])
                self.assertEqual(
                    sorted(os.listdir(os.path.join(out_dir, 'data'))),
                    ['mother_en.svg'])
            finally:
                conn.close()


if __name__ == '__main__':
    unittest.main()
