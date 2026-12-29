#!/usr/bin/env python3
"""etylearn - derive etymological relationships and word ancestry from a
kaikki.org Wiktionary JSONL dump (default: the pruned input/data.pruned.jsonl;
pipeline: full data.jsonl -> pruned data.pruned.jsonl -> lite data.lite.jsonl).

Subcommands:
  build     Stream the dump once (binary mode, recording each line's byte
            offset) and build a SQLite graph index (input/etym.db). Per entry
            only the source line number + byte offset are stored (entry_source
            table, no JSON text); the entry's dump JSON is fetched from the
            dump file on demand via fetch_dump_line(). Full data.pruned.jsonl
            builds also sync the lite dump, lite DB, and examples
            (disable with --no-sync-lite).
  ancestry  Print ancestry using valid dump entries only, as Mermaid text.
  info      Show what the dump knows about a word (pos, parents, children).

All activity is logged to logs/etylearn.log.
"""
import argparse
import json
import logging
import os
import re
import sqlite3
import sys
import time
import unicodedata
from collections import Counter, deque
from urllib.parse import quote

from logsetup import LOG_PATH, setup_logging

DEFAULT_DUMP = os.path.join('input', 'data.pruned.jsonl')
DEFAULT_DB = os.path.join('input', 'etym.db')

# Dump fields of the optional "trimmed" per-entry view: exactly the fields
# `build` consumes - word, lang, lang_code, pos feed the langs/entries
# tables, etymology_templates feeds the edges table. No JSON text is stored
# in the DB anymore (entries keep only their source line number + byte
# offset); trim_entry() derives this view on demand from a fetched line.
KEEP_FIELDS = ('word', 'lang', 'lang_code', 'pos', 'etymology_templates')


def trim_entry(obj):
    """Return the KEEP_FIELDS trim of one dump entry (derived view).

    Template 'expansion' strings (the rendered text, ~74% of template
    bytes) are dropped per user request; name, args, and any other
    template keys are kept. Apply to a line fetched with fetch_dump_line()
    when the trimmed view is needed; the DB itself stores no JSON text.
    """
    trim = {k: obj[k] for k in KEEP_FIELDS if k in obj}
    templates = trim.get('etymology_templates')
    if templates:
        trim['etymology_templates'] = [
            {k: v for k, v in t.items() if k != 'expansion'}
            if isinstance(t, dict) else t
            for t in templates]
    return trim

# --- Relation templates -------------------------------------------------------
# Shape A-single: {1: child_lang, 2: parent_lang, 3: parent_word}
SHAPE_A_SINGLE = {
    'inh': 'inherited', 'der': 'derived', 'bor': 'borrowed',
    'lbor': 'learned borrowing', 'slbor': 'semi-learned borrowing',
    'abor': 'borrowed', 'obor': 'borrowed', 'nkbor': 'borrowed',
    'pbor': 'borrowed', 'sbor': 'borrowed', 'ubor': 'borrowed',
    'uder': 'derived', 'cal': 'calque', 'pcal': 'partial calque',
}
# Shape A-multi: {1: child_lang, 2: parent_lang, 3..n: parent words}
SHAPE_A_MULTI = {'root': 'root'}
# Shape B: {1: lang of components, 2..n: component words}
SHAPE_B = {
    'af': 'affix', 'aff': 'affix', 'afeq': 'affix',
    'suffix': 'suffix', 'suf': 'suffix',
    'prefix': 'prefix', 'pref': 'prefix',
    'confix': 'confix',
    'surf': 'surface analysis',
    'com': 'compound', 'compound': 'compound',
    'blend': 'blend', 'clipping': 'clipping',
}
# Shape C: etymology-tree templates {ety, etymon}.
#   args: {1: entry lang, 2: ':rel' (colon-prefixed, may carry <..> annotations),
#          3: 'lang:word' or bare 'word' (then same lang as the entry)}.
# A bare arg 2 is itself the first component; Wiktionary treats an etymon
# without an explicit derivation keyword as derived. Components continue
# through consecutive non-colon args, stopping at the next tree group.
# Deeper tree groups are redundant with the parent entries' own template
# lines, which query-time recursion already follows (star-style).
# Not parsed: nl/id-only templates, unknown relation tokens, and malformed
# nested/list tree serializations that leave bracket artifacts after cleaning.
ETY_TEMPLATES = {'ety', 'etymon'}
ETY_DEFAULT_REL = 'derived'
ETY_COMPONENT_ARTIFACT_RE = re.compile(r'[\[\]{}<>]')
ETY_REL_MAP = {
    'inh': 'inherited', 'der': 'derived', 'bor': 'borrowed',
    'lbor': 'learned borrowing', 'slbor': 'semi-learned borrowing',
    'ubor': 'borrowed', 'uder': 'derived',
    'cal': 'calque', 'calque': 'calque', 'pcal': 'partial calque',
    'root': 'root',
    'af': 'affix', 'afeq': 'affix', 'aff': 'affix',
    'suffix': 'suffix', 'suf': 'suffix',
    'prefix': 'prefix', 'pref': 'prefix',
    'confix': 'confix',
    'surf': 'surface analysis',
    'com': 'compound', 'compound': 'compound',
    'blend': 'blend', 'clipping': 'clipping', 'clip': 'clipping',
    'bf': 'back-formation',
    'from': 'derived', 'denominal': 'derived', 'deverbal': 'derived',
    'univ': 'derived',
}

AFFIX_BASE_RELS = {
    'affix': 'affix-base',
    'suffix': 'suffix-base',
    'prefix': 'prefix-base',
    'confix': 'confix-base',
}
AFFIX_TYPE_ROLES = {
    'prefix': 'affix', 'pre': 'affix',
    'suffix': 'affix', 'suf': 'affix',
    'infix': 'affix', 'in': 'affix',
    'interfix': 'affix', 'inter': 'affix',
    'circumfix': 'affix', 'circum': 'affix',
    'non-affix': 'base', 'naf': 'base', 'root': 'base',
}

ANNOT_RE = re.compile(r'<[^>]*>')
ID_RE = re.compile(r'<id:([^>]*)>')
TYPE_RE = re.compile(r'<type:\s*([^>]+?)\s*>', re.IGNORECASE)
SHORTHAND_TYPE_RE = re.compile(
    r'<\s*(prefix|pre|suffix|suf|infix|in|interfix|inter|circumfix|circum|'
    r'non-affix|naf|root)\s*>', re.IGNORECASE)
# Per-language diacritic normalization for ref/entry lookup.
# STRIP_DIACRITICS_LANGS: remove every combining mark (Mn) — safe where
# marks are notation (vowel points, length macrons), not distinct letters;
# verified near-zero conflation of entry pairs (see scratchpad/scan_diacritic_risk.py).
STRIP_DIACRITICS_LANGS = frozenset({
    'ang', 'la',
    'he', 'arc', 'aii', 'syc',                    # vowel points
    'goh', 'odt', 'osx', 'dum', 'gml', 'ofs', 'enm',  # length macrons
    'ha', 'aa', 'cu',
})
# STRIP_MARK_CODEPOINTS: remove only the listed combining marks and compose
# back (NFC), preserving letters that decompose to base+mark (ru ё/й,
# uk ї, be ў). Cyrillic stress acutes only: measured 0 conflate pairs.
STRESS_MARKS = frozenset({0x0301, 0x0300})  # combining acute + grave
STRIP_MARK_CODEPOINTS = {
    'ru': STRESS_MARKS, 'uk': STRESS_MARKS,
    'be': STRESS_MARKS, 'bg': STRESS_MARKS,
}
# KEEP_MARK_CODEPOINTS: inverse mechanism — drop every Mn mark EXCEPT the
# listed ones (kept because they are contrastive letters, not notation).
# gmh (Middle High German): umlaut is contrastive, macrons/circumflexes are
# notation (user spec 2026-12-29: "strip anything except umlauts, but then
# check exact match with entry (which might have the umlauts)"). Exact match
# is always tried first (query_word_variants), so only previously-dangling
# refs change. Measured on the full DB: 0 conflate pairs, 0 ambiguous refs,
# +176 dangling refs fixed incl. de:Zeit -> gmh:zīt -> entry gmh:zit
# (scratchpad/gmh_strip_analysis.py). Full stripping was rejected: it
# conflates 88 umlaut entry pairs (ruche/rüche ...) and leaves 2 refs
# ambiguous across lexemes (rūchen 'smoke' vs rüchen 'smell').
UMLAUT = 0x0308  # combining diaeresis
KEEP_MARK_CODEPOINTS = {
    'gmh': frozenset({UMLAUT}),
}
# LETTER_SUBSTITUTIONS: per-lang character substitutions for equivalences
# Unicode does NOT encode as decompositions (verified 2026-12-29: U+0225 ȥ
# has an empty decomposition field and NFD/NFKD leave it unchanged, Unicode
# 15.1; normalization stability means this never changes). Applied as the
# LAST query variant tier in query_word_variants, composed on top of every
# earlier variant (exact, mark-normalized, ...), so e.g. the gmh ref grōȥ
# reaches entry groz via groȥ -> groz. First variant with rows still wins,
# so exact/mark tiers are never reordered.
# EXTENDABLE: add a lang key with {src: dst} string pairs (applied in
# dict order via str.replace) as new equivalences are found for other
# languages; measure conflation risk first like the diacritic lists
# (scratchpad/gmh_strip_analysis.py). Measured for ȥ->z / Ȥ->Z on the
# full DB: gmh 0 conflate pairs / 0 ambiguous refs / 218 dangling refs
# fixed; goh 0 / 0 / 544. (user spec 2026-12-29)
LETTER_SUBSTITUTIONS = {
    'gmh': {'ȥ': 'z', 'Ȥ': 'Z'},
    'goh': {'ȥ': 'z', 'Ȥ': 'Z'},
}


def apply_letter_substitutions(word, subs):
    """Apply {src: dst} replacements in dict order (str.replace per pair)."""
    for src, dst in subs.items():
        word = word.replace(src, dst)
    return word
# TONOS_ONLY_LANGS: NFD, keep only the tonos (combining acute U+0301),
# drop every other mark, compose back (NFC) — the primary form under
# which Greek refs fallback-match entries (user spec 2026-12-29).
# query_word_variants appends a second fallback that also keeps the
# breathings, for refs whose entry carries one (e.g. la:aer's parent
# ᾱ̓ήρ -> entry ἀήρ); measured +1,395 ref pairs, zero regressions.
TONOS_ONLY_LANGS = frozenset({'grc'})
TONOS = 0x0301
PSILI = 0x0313   # smooth breathing
DASIA = 0x0314   # rough breathing
BREATHING_MARKS = frozenset({PSILI, DASIA})
# Still unsafe for any stripping (contrastive letters): ar sh lt ro yo sa.


def _drop_marks(word, codepoints):
    """NFD, remove Mn marks (all if codepoints is None, else only those),
    NFC compose back."""
    if word.isascii():
        return word
    kept = []
    for c in unicodedata.normalize('NFD', word):
        if unicodedata.category(c) != 'Mn':
            kept.append(c)
        elif codepoints is not None and ord(c) not in codepoints:
            kept.append(c)
    return unicodedata.normalize('NFC', ''.join(kept))


def _keep_only_marks(word, codepoints):
    """NFD, keep only the given Mn marks, drop all others, NFC back."""
    if word.isascii():
        return word
    kept = [c for c in unicodedata.normalize('NFD', word)
            if unicodedata.category(c) != 'Mn' or ord(c) in codepoints]
    return unicodedata.normalize('NFC', ''.join(kept))


def clean_term(s):
    """Strip template annotations like <t:...><id:...> and whitespace."""
    if not s:
        return None
    s = ANNOT_RE.sub('', str(s)).strip()
    if not s or s in ('?', '-', '--'):
        return None
    return s


def norm_node_word(w):
    """Normalize a node word: strip one leading '*' (reconstruction marker).
    Returns (word, had_star)."""
    had_star = w.startswith('*')
    if had_star:
        w = w[1:]
    return w, had_star


def normalize_query_word(lang, word):
    if lang in TONOS_ONLY_LANGS:
        return _keep_only_marks(word, {TONOS})
    keep = KEEP_MARK_CODEPOINTS.get(lang)
    if keep is not None:
        return _keep_only_marks(word, keep)
    codepoints = STRIP_MARK_CODEPOINTS.get(lang)
    if codepoints is not None:
        return _drop_marks(word, codepoints)
    if lang not in STRIP_DIACRITICS_LANGS:
        return word
    return _drop_marks(word, None)


def query_word_variants(lang, word):
    """Ordered lookup forms: exact word, then per-lang normalized fallbacks,
    then per-lang letter substitutions composed on top of every earlier
    tier. First variant with rows wins, so later tiers never reorder
    earlier ones."""
    variants = [word]
    normalized = normalize_query_word(lang, word)
    if normalized != word:
        variants.append(normalized)
    if lang in TONOS_ONLY_LANGS:
        extra = _keep_only_marks(word, {TONOS} | BREATHING_MARKS)
        if extra not in variants:
            variants.append(extra)
    subs = LETTER_SUBSTITUTIONS.get(lang)
    if subs:
        for base in list(variants):
            substituted = apply_letter_substitutions(base, subs)
            if substituted not in variants:
                variants.append(substituted)
    return tuple(variants)


def clean_id(value):
    return '' if value is None else str(value).strip()


def referenced_id(word, args, key=None):
    match = ID_RE.search(str(word or ''))
    if match:
        return clean_id(match.group(1))
    return clean_id(args.get(key)) if key else ''


def affix_type_role(word, args, position):
    values = [args.get(f'type{position + 1}')]
    raw_word = str(word or '')
    match = TYPE_RE.search(raw_word) or SHORTHAND_TYPE_RE.search(raw_word)
    if match:
        values.append(match.group(1))
    for value in values:
        if value is not None:
            role = AFFIX_TYPE_ROLES.get(str(value).strip().lower())
            if role:
                return role
    return None


def is_affix_component(word, args, position):
    role = affix_type_role(word, args, position)
    if role:
        return role == 'affix'
    cleaned = clean_term(word)
    if not cleaned:
        return False
    if ':' in cleaned:
        cleaned = cleaned.partition(':')[2]
    cleaned, _ = norm_node_word(cleaned)
    return cleaned.startswith('-') or cleaned.endswith('-')


def component_relations(rel, words, args):
    base_rel = AFFIX_BASE_RELS.get(rel)
    if not base_rel:
        return [rel] * len(words)
    if rel == 'affix':
        valid = [i for i, (word, _parent_id, _position) in enumerate(words)
                 if clean_term(word)]
        base = [i for i in valid
                if not is_affix_component(words[i][0], args, words[i][2])]
        if not base and len(valid) > 1:
            base = [valid[0]]
    elif rel == 'suffix':
        base = [i for i, word in enumerate(words) if word[2] == 0]
    elif rel == 'prefix':
        base = [i for i, word in enumerate(words) if word[2] == 1]
    else:
        last_position = max((word[2] for word in words), default=-1)
        base = [i for i, word in enumerate(words)
                if 0 < word[2] < last_position]
    return [base_rel if i in base else rel for i in range(len(words))]


def numeric_arg_items(args, start):
    """Return (key, value) pairs for numeric args >= start, in numeric order."""
    out = []
    for k in sorted((k for k in args if k.isdigit()), key=int):
        if int(k) >= start:
            out.append((k, args[k]))
    return out


def main_entry_id(obj):
    """Return the entry's single main etymology ID.

    The id of the first ety/etymon template with a non-empty 'id' arg; ''
    when the entry declares none. Verified against the full dump
    (2026-12-28, 230 multi-ID lines): identical to the id of the
    x2-duplicated own-section template on all 222 lines where that signal
    exists, and deterministic for the 8 multi-ID lines without one.
    One dump line -> one entries row.
    """
    for t in obj.get('etymology_templates') or []:
        if not isinstance(t, dict):
            continue
        name = (t.get('name') or '').lower().rstrip('+').strip()
        args = t.get('args') or {}
        if name not in ETY_TEMPLATES or not isinstance(args, dict):
            continue
        etym_id = clean_id(args.get('id'))
        if etym_id:
            return etym_id
    return ''


def extract_full_gloss(obj):
    """Concatenate all senses[].glosses[] strings into a single string.

    Single gloss: returned as-is. Multiple glosses: numbered "1. ...; 2. ...".
    Returns '' when the entry has no glosses.
    """
    glosses = []
    for sense in obj.get('senses') or []:
        if not isinstance(sense, dict):
            continue
        for gloss in sense.get('glosses') or []:
            if isinstance(gloss, str) and gloss.strip():
                glosses.append(gloss.strip())
    if not glosses:
        return ''
    if len(glosses) == 1:
        return glosses[0]
    return '; '.join(f'{i}. {g}' for i, g in enumerate(glosses, 1))


def extract_entry(obj):
    """Return (entry IDs, ID-aware edges) for one dump entry.

    entry IDs is [main_id] ([] when the entry declares no etymology ID) and
    every edge carries child_id = main_id, so all of a line's edges are found
    through its single entries row.
    """
    entry_lang = (obj.get('lang_code') or '').strip()
    entry_word = clean_term(obj.get('word') or '')
    if not entry_lang or not entry_word:
        return [], []
    entry_word, _ = norm_node_word(entry_word)
    templates = obj.get('etymology_templates') or []
    main_id = main_entry_id(obj)
    entry_ids = [main_id] if main_id else []
    default_id = main_id
    edges = []
    for t in templates:
        if not isinstance(t, dict):
            continue
        name = (t.get('name') or '').lower().rstrip('+').strip()
        args = t.get('args') or {}
        if not isinstance(args, dict):
            continue
        child_id = default_id
        if name in SHAPE_A_SINGLE:
            plang = args.get('2')
            raw_word = args.get('3')
            if not raw_word or not raw_word.strip():
                for _key, value in numeric_arg_items(args, 4):
                    if value.strip():
                        raw_word = value
                        break
            words = [(raw_word, referenced_id(raw_word, args, 'id'), 0)]
            rel = SHAPE_A_SINGLE[name]
        elif name in SHAPE_A_MULTI:
            plang = args.get('2')
            words = [(value, referenced_id(value, args, f'id{int(key) - 2}'),
                      int(key) - 3)
                     for key, value in numeric_arg_items(args, 3)]
            rel = SHAPE_A_MULTI[name]
        elif name in SHAPE_B:
            plang = args.get('1')
            words = [(value, referenced_id(value, args, f'id{int(key) - 1}'),
                      int(key) - 2)
                     for key, value in numeric_arg_items(args, 2)]
            rel = SHAPE_B[name]
        elif name in ETY_TEMPLATES:
            rel_arg = clean_term(args.get('2'))
            if not rel_arg:
                # Header-only markers have no parent information. Kaikki
                # numbers positional args contiguously, so args 3+ cannot
                # rescue a missing arg 2.
                continue
            bare_component = not rel_arg.startswith(':')
            if bare_component:
                # With no derivation keyword, Wiktionary's etymon template
                # treats the component as derived. Arg 2 is the first parent,
                # not a relation marker.
                rel = ETY_DEFAULT_REL
                component_start = 2
            else:
                rel = ETY_REL_MAP.get(rel_arg[1:].strip().lower())
                if not rel:
                    continue
                component_start = 3
            gloss = args.get('t') or args.get('t1') or None
            # Extract all consecutive non-colon components. A colon-prefixed
            # arg starts a new (deeper) tree group — stop there. In the bare
            # form, start at arg 2 instead of arg 3. Keep origin/main's
            # component-position tracking for affix/base role assignment.
            components = []
            for key, raw_ref in numeric_arg_items(args, component_start):
                ref = clean_term(raw_ref)
                if not ref:
                    continue
                if ref.startswith(':'):
                    break
                if ETY_COMPONENT_ARTIFACT_RE.search(ref):
                    # Nested <ety:...> trees and Python-like list/template
                    # serializations are not reliable word references. Do not
                    # turn their leftover brackets into graph nodes.
                    break
                parent_id = referenced_id(raw_ref, args)
                if ':' in ref:
                    plang, _, word = ref.partition(':')
                else:
                    plang = entry_lang
                    word = ref
                plang = clean_term(plang)
                if not plang:
                    continue
                cw = clean_term(word)
                if not cw:
                    continue
                pw, _star = norm_node_word(cw)
                if not pw:
                    continue
                if plang == entry_lang and pw == entry_word:
                    continue
                components.append((plang, pw, parent_id, raw_ref,
                                   int(key) - component_start))
            relation_words = [(raw_ref, parent_id, position)
                              for _plang, _pw, parent_id, raw_ref, position
                              in components]
            rels = component_relations(rel, relation_words, args)
            for (plang, pw, parent_id, _raw_ref, _position), word_rel in zip(
                    components, rels):
                edges.append((entry_lang, entry_word, child_id,
                              plang, pw, parent_id, word_rel, gloss))
            continue
        else:
            continue
        plang = clean_term(plang)
        if not plang:
            continue
        gloss = args.get('t') or args.get('t1') or None
        rels = component_relations(rel, words, args)
        for (raw_word, parent_id, _position), word_rel in zip(words, rels):
            cw = clean_term(raw_word)
            if not cw:
                continue
            pw, _star = norm_node_word(cw)
            if not pw:
                continue
            if plang == entry_lang and pw == entry_word:
                continue
            edges.append((entry_lang, entry_word, child_id,
                          plang, pw, parent_id, word_rel, gloss))
    return entry_ids, edges


def entry_storage_ids(entry_ids, edges):
    """Return the single storage ID for one dump line ('' when none).

    A dump line never creates more than one entries row. `edges` is unused;
    kept for call-signature compatibility.
    """
    ids = list(entry_ids)
    return [ids[0]] if ids else ['']


def extract_edges(obj):
    """Extract parent edges as (child lang, word, parent lang, word, rel, gloss)."""
    _entry_ids, edges = extract_entry(obj)
    return [(child_lang, child_word, parent_lang, parent_word, rel, gloss)
            for child_lang, child_word, _child_id, parent_lang, parent_word,
            _parent_id, rel, gloss in edges]


# --- build --------------------------------------------------------------------

def should_sync_lite(args):
    """Return whether a build should refresh the derived lite artifacts.

    Full ``data.pruned.jsonl`` builds opt in by default (the lite dump is
    scanned from the pruned dump so its lines stay pruned-shaped; building
    from the full ``data.jsonl`` does not auto-sync). Lite dumps/DBs,
    limited runs, and an explicit ``sync_lite=False`` opt out. Output paths
    are relative to the current working directory, so run the build from
    the project root.
    """
    if not getattr(args, 'sync_lite', True) or getattr(args, 'limit', 0):
        return False
    dump_name = os.path.basename(
        os.path.normpath(os.fspath(args.dump))).lower()
    db_name = os.path.basename(
        os.path.normpath(os.fspath(args.db))).lower()
    return (dump_name == 'data.pruned.jsonl'
            and db_name not in (':memory:', 'etym.lite.db'))


def rebuild_sentinel_path(db_path):
    """Return the sentinel file path marking an in-progress build of db_path.

    The webapp checks for this file to warn that graphs may be incomplete
    while a rebuild is running.
    """
    return str(db_path) + '.building'


def mark_rebuild_started(sentinel):
    """Create the rebuild sentinel (content: start time + pid)."""
    with open(sentinel, 'w', encoding='utf-8') as f:
        print(time.strftime('%Y-%m-%d %H:%M:%S'),
              'pid=' + str(os.getpid()), file=f)


def mark_rebuild_finished(sentinel):
    """Remove the rebuild sentinel; an already-missing file is not an error."""
    try:
        os.remove(sentinel)
    except FileNotFoundError:
        pass


def cmd_build(args):
    """Build the db, with a sentinel file marking the rebuild while running.

    The sentinel (<db>.building) is created before the old db is touched and
    removed when the build finishes or fails, so the webapp can warn that
    graphs may be incomplete in the meantime.
    """
    log = logging.getLogger('build')
    sentinel = rebuild_sentinel_path(args.db)
    mark_rebuild_started(sentinel)
    log.info('rebuild started: sentinel %s', sentinel)
    try:
        _build_database(args)
    finally:
        mark_rebuild_finished(sentinel)
        log.info('rebuild finished: removed sentinel %s', sentinel)


def _build_database(args):
    log = logging.getLogger('build')
    t0 = time.time()
    if not os.path.exists(args.dump):
        raise SystemExit(
            f'dump {args.dump} not found; run make_pruned.py first to produce '
            'input/data.pruned.jsonl, or pass --dump explicitly (cloud '
            'sessions: --dump input/data.lite.jsonl)')
    if os.path.exists(args.db):
        log.info('removing existing db %s', args.db)
        os.remove(args.db)
    conn = sqlite3.connect(args.db)
    cur = conn.cursor()
    # Build-time bulk-load pragmas (per-connection; query paths unaffected).
    # Measured on the full dump (logs/full_bench_results.json, 2026-12-28):
    # batch 500K + these pragmas cut a full build 907.5s -> 309.0s (-66%).
    # Tradeoff: a crash mid-build can corrupt the DB, but build deletes and
    # recreates it from the dump anyway.
    for pragma in ('journal_mode=MEMORY', 'synchronous=OFF',
                   'cache_size=-200000'):
        cur.execute('PRAGMA ' + pragma)
        cur.fetchall()
    cur.executescript('''
        CREATE TABLE langs(code TEXT PRIMARY KEY, name TEXT);
        CREATE TABLE entries(lang TEXT NOT NULL, word TEXT NOT NULL,
                             pos TEXT NOT NULL DEFAULT '',
                             etym_id TEXT NOT NULL DEFAULT '',
                             source_id INTEGER NOT NULL,
                             gloss TEXT NOT NULL DEFAULT '',
                             PRIMARY KEY(lang, word, pos, etym_id, source_id)) WITHOUT ROWID;
        CREATE TABLE edges(child_lang TEXT NOT NULL, child_word TEXT NOT NULL,
                           child_id TEXT NOT NULL DEFAULT '',
                           child_source INTEGER NOT NULL,
                           parent_lang TEXT NOT NULL, parent_word TEXT NOT NULL,
                           parent_id TEXT NOT NULL DEFAULT '',
                           rel TEXT NOT NULL, gloss TEXT,
                           PRIMARY KEY(child_lang, child_word, child_id, child_source,
                                       parent_lang, parent_word, parent_id, rel)) WITHOUT ROWID;
        CREATE INDEX idx_edges_parent ON edges(parent_lang, parent_word, parent_id);
        CREATE TABLE entry_source(source_id INTEGER PRIMARY KEY,
                                  line_no INTEGER NOT NULL,
                                  byte_offset INTEGER NOT NULL);
        CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
    ''')
    conn.commit()

    n_lines = n_entries = n_edges = 0
    langs_batch = {}
    entries_batch = []
    edges_batch = []
    entry_source_batch = []
    BATCH = 500000  # bulk-load batch; measured optimum with the build pragmas above

    def flush():
        if langs_batch:
            cur.executemany('INSERT OR IGNORE INTO langs(code, name) VALUES (?, ?)',
                            list(langs_batch.items()))
            langs_batch.clear()
        if entries_batch:
            cur.executemany(
                'INSERT OR IGNORE INTO entries(lang, word, pos, etym_id, source_id, gloss) '
                'VALUES (?, ?, ?, ?, ?, ?)', entries_batch)
            entries_batch.clear()
        if edges_batch:
            cur.executemany(
                'INSERT OR IGNORE INTO edges(child_lang, child_word, child_id, '
                'child_source, parent_lang, parent_word, parent_id, rel, gloss) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)', edges_batch)
            edges_batch.clear()
        if entry_source_batch:
            cur.executemany(
                'INSERT OR REPLACE INTO entry_source(source_id, line_no, '
                'byte_offset) VALUES (?, ?, ?)', entry_source_batch)
            entry_source_batch.clear()
        conn.commit()

    dump_path = os.path.abspath(args.dump)
    dump_size = os.path.getsize(dump_path)
    log.info('scanning dump %s -> %s', args.dump, args.db)
    # Binary mode: the recorded byte offsets must be exact for
    # fetch_dump_line() seeks; text-mode newline translation would corrupt
    # them on Windows.
    with open(dump_path, 'rb') as f:
        while True:
            offset = f.tell()
            line = f.readline()
            if not line:
                break
            n_lines += 1
            if args.limit and n_lines > args.limit:
                break
            if n_lines % 500000 == 0:
                dt = time.time() - t0
                log.info('... %d lines, %d entries, %d edges, %.1fs (%.0f lines/s)',
                         n_lines, n_entries, n_edges, dt, n_lines / dt)
            # cheap pre-filter: word/lang_code always present; parse everything
            # because we index all entries, but skip json work when the line
            # cannot contain etymology templates AND we only needed entries.
            try:
                obj = json.loads(line)
            except Exception:
                continue
            lc = obj.get('lang_code')
            w = obj.get('word')
            if not lc or not w:
                continue
            w_clean = clean_term(w)
            if not w_clean:
                continue
            w_clean, _ = norm_node_word(w_clean)
            lang_name = obj.get('lang') or ''
            if lc not in langs_batch:
                langs_batch[lc] = lang_name
            pos = obj.get('pos') or ''
            entry_gloss = extract_full_gloss(obj)
            entry_ids, extracted = (extract_entry(obj)
                                    if obj.get('etymology_templates') else ([], []))
            n_entries += 1
            entry_source_batch.append((n_entries, n_lines, offset))
            for etym_id in entry_storage_ids(entry_ids, extracted):
                entries_batch.append((lc, w_clean, pos, etym_id, n_entries, entry_gloss))
            edges_batch.extend(
                (child_lang, child_word, child_id, n_entries,
                 parent_lang, parent_word, parent_id, rel, gloss)
                for child_lang, child_word, child_id, parent_lang, parent_word,
                parent_id, rel, gloss in extracted)
            n_edges += len(extracted)
            if len(entries_batch) >= BATCH:
                flush()
    flush()
    cur.execute('INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)',
                ('built_at', time.strftime('%Y-%m-%d %H:%M:%S')))
    cur.execute('INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)',
                ('lines', str(n_lines)))
    cur.execute('INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)',
                ('dump_path', dump_path))
    cur.execute('INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)',
                ('dump_size', str(dump_size)))
    conn.commit()
    # stats
    for table in ('langs', 'entries', 'edges'):
        c = cur.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
        log.info('table %s: %d rows', table, c)
    conn.close()
    log.info('build done: %d lines in %.1fs -> %s', n_lines, time.time() - t0, args.db)
    if should_sync_lite(args):
        log.info('main build complete; synchronizing lite dump, lite DB, and examples')
        from make_lite import sync_lite
        try:
            stats = sync_lite(db_path=args.db, dump_path=args.dump, log=log)
        except Exception:
            log.exception('lite sync failed after main build %s', args.db)
            raise
        log.info('lite sync complete: published=%s nodes=%d examples=%d',
                 stats.get('published'), stats.get('nodes', 0),
                 stats.get('examples', 0))


# --- query helpers ------------------------------------------------------------

def open_db(path):
    if not os.path.exists(path):
        raise SystemExit(f'database {path} not found; run "build" first')
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def fetch_dump_line(conn, source_id):
    """Fetch the entry's source dump line on demand.

    Returns a dict with keys line_no, text (the raw line without its
    trailing newline) and dump (source file basename) on success, or a
    dict with a single 'error' key explaining why the line is unavailable
    (old database, unknown source_id, dump file missing or changed since
    the build). The byte offset recorded at build time makes this a single
    seek + read, independent of the dump's size.
    """
    try:
        row = conn.execute(
            'SELECT line_no, byte_offset FROM entry_source '
            'WHERE source_id = ?', (source_id,)).fetchone()
    except sqlite3.OperationalError:
        return {'error': 'the database predates the entry_source table; '
                         'rebuild with "python etylearn.py build"'}
    if row is None:
        return {'error': 'no source line recorded for this entry'}
    try:
        meta = {r['key']: r['value'] for r in conn.execute(
            'SELECT key, value FROM meta')}
    except sqlite3.OperationalError:
        return {'error': 'the database has no meta table; rebuild with '
                         '"python etylearn.py build"'}
    dump_path = meta.get('dump_path')
    if not dump_path:
        return {'error': 'the database records no source dump path; rebuild '
                         'with "python etylearn.py build"'}
    if not os.path.isabs(dump_path):
        dump_path = os.path.abspath(dump_path)
    try:
        size = os.path.getsize(dump_path)
    except OSError:
        return {'error': 'source dump not found: %s' % dump_path}
    recorded = meta.get('dump_size')
    if recorded is not None and int(recorded) != size:
        return {'error': 'source dump changed since the build (%s -> %d '
                         'bytes); rebuild with "python etylearn.py build"'
                         % (recorded, size)}
    try:
        with open(dump_path, 'rb') as f:
            f.seek(row['byte_offset'])
            raw = f.readline()
    except OSError as exc:
        return {'error': 'cannot read source dump %s: %s' % (dump_path, exc)}
    text = raw.decode('utf-8')
    if text.endswith('\n'):
        text = text[:-1]
    if text.endswith('\r'):
        text = text[:-1]
    return {'line_no': row['line_no'], 'text': text,
            'dump': os.path.basename(dump_path)}


def load_langs(conn):
    return {r['code']: r['name'] for r in conn.execute('SELECT code, name FROM langs')}


def resolve_lang(conn, langs, lang_arg):
    lang_arg = lang_arg.strip()
    if lang_arg in langs:
        return lang_arg
    low = lang_arg.lower()
    for code, name in langs.items():
        if name and name.lower() == low:
            return code
    # prefix match as fallback
    cands = [(c, n) for c, n in langs.items() if n and n.lower().startswith(low)]
    if len(cands) == 1:
        return cands[0][0]
    raise SystemExit(f'language {lang_arg!r} not recognized; '
                     f'{len(cands)} prefix matches: {cands[:10]}')


def resolve_entry_word(conn, lang, word):
    for query_word in query_word_variants(lang, word):
        row = conn.execute(
            'SELECT word FROM entries WHERE lang = ? AND word = ? LIMIT 1',
            (lang, query_word)).fetchone()
        if row:
            return row['word']
    return None


def resolve_entry_nodes(conn, lang, word, etym_id=None, source_id=None):
    """Resolve canonical (lang, word, etymology ID) nodes for a reference."""
    for query_word in query_word_variants(lang, word):
        sql = ('SELECT DISTINCT word, etym_id FROM entries '
               'WHERE lang = ? AND word = ?')
        params = [lang, query_word]
        if etym_id is not None:
            sql += ' AND etym_id = ?'
            params.append(etym_id)
        if source_id is not None:
            sql += ' AND source_id = ?'
            params.append(source_id)
        sql += ' ORDER BY etym_id'
        rows = list(conn.execute(sql, params))
        if rows:
            return [(lang, row['word'], row['etym_id']) for row in rows]
    return []


# --- disambiguation -----------------------------------------------------------

GLOSS_STOPWORDS = frozenset({
    'a', 'an', 'the', 'of', 'to', 'in', 'on', 'at', 'by', 'for', 'with',
    'from', 'as', 'is', 'are', 'was', 'were', 'be', 'been', 'being',
    'and', 'or', 'but', 'if', 'then', 'than', 'so', 'such',
    'it', 'its', 'this', 'that', 'these', 'those',
    'one', 'two', 'also', 'usually', 'often', 'especially',
    'forming', 'forms', 'form', 'used', 'using', 'use',
    'derives', 'derive', 'creates', 'create', 'denoting', 'denote',
    'corresponding', 'correspond', 'refer', 'refers', 'referring',
})

GLOSS_SUFFIXES = ('ingly', 'edly', 'ing', 'ed', 'es', 'ly', 'er', 'est', 's')


def _gloss_tokens(gloss):
    """Tokenize a gloss into stemmed lowercase content words."""
    if not gloss:
        return set()
    tokens = set()
    for word in re.findall(r"[a-zA-ZÀ-ÿ]+", gloss.lower()):
        if word in GLOSS_STOPWORDS or len(word) <= 2:
            continue
        for suffix in GLOSS_SUFFIXES:
            if word.endswith(suffix) and len(word) > len(suffix) + 2:
                word = word[:-len(suffix)]
                break
        if word and word not in GLOSS_STOPWORDS:
            tokens.add(word)
    return tokens


def gloss_similarity(gloss1, gloss2):
    """Jaccard similarity between two glosses based on stemmed word overlap."""
    tokens1 = _gloss_tokens(gloss1)
    tokens2 = _gloss_tokens(gloss2)
    if not tokens1 or not tokens2:
        return 0.0
    intersection = tokens1 & tokens2
    union = tokens1 | tokens2
    return len(intersection) / len(union) if union else 0.0


def _fetch_entry_gloss_pos(conn, lang, word, etym_id):
    """Fetch (gloss, pos) for one entry. Returns ('', '') when not found."""
    row = conn.execute(
        'SELECT gloss, pos FROM entries WHERE lang = ? AND word = ? '
        'AND etym_id = ? LIMIT 1', (lang, word, etym_id)).fetchone()
    if row is None:
        return '', ''
    if isinstance(row, sqlite3.Row):
        return row['gloss'] or '', row['pos'] or ''
    return row[0] or '', row[1] or ''


def disambiguate_parent(conn, child_node, edge_gloss, candidates):
    """Pick the single best parent candidate from multiple matches.

    Strategy (in order):
    1. Etym_id match: candidate whose etym_id equals the child's etym_id.
    2. Gloss similarity: max of child gloss and edge gloss vs candidate gloss.
    3. POS match: candidate whose POS equals the child's POS.
    4. Prefer POS=noun.
    5. First candidate by etym_id (deterministic fallback).

    Returns a list with one (lang, word, etym_id) tuple.
    """
    if len(candidates) <= 1:
        return candidates

    child_lang, child_word, child_id = child_node
    child_gloss, child_pos = _fetch_entry_gloss_pos(
        conn, child_lang, child_word, child_id)

    # Step 1: exact etym_id match between child and candidate
    if child_id:
        id_matches = [c for c in candidates if c[2] == child_id]
        if len(id_matches) == 1:
            return id_matches
        if id_matches:
            candidates = id_matches

    # Step 2: gloss similarity (child gloss + edge gloss vs candidate gloss)
    best_score = 0.0
    best_candidates = []
    for cand in candidates:
        cand_gloss, cand_pos = _fetch_entry_gloss_pos(conn, *cand)
        score = max(
            gloss_similarity(child_gloss, cand_gloss),
            gloss_similarity(edge_gloss, cand_gloss),
        )
        if score > best_score:
            best_score = score
            best_candidates = [cand]
        elif score == best_score and score > 0:
            best_candidates.append(cand)
    if best_score > 0 and len(best_candidates) == 1:
        return best_candidates
    if best_candidates:
        candidates = best_candidates

    # Step 3: POS match with child
    if child_pos and len(candidates) > 1:
        pos_matches = []
        for cand in candidates:
            _gloss, cand_pos = _fetch_entry_gloss_pos(conn, *cand)
            if cand_pos == child_pos:
                pos_matches.append(cand)
        if len(pos_matches) == 1:
            return pos_matches
        if pos_matches:
            candidates = pos_matches

    # Step 4: prefer noun
    if len(candidates) > 1:
        noun_matches = []
        for cand in candidates:
            _gloss, cand_pos = _fetch_entry_gloss_pos(conn, *cand)
            if cand_pos == 'noun':
                noun_matches.append(cand)
        if len(noun_matches) == 1:
            return noun_matches
        if noun_matches:
            candidates = noun_matches

    # Step 5: deterministic fallback — first by etym_id
    candidates.sort(key=lambda c: c[2])
    return [candidates[0]]


def get_parents(conn, lang, word, etym_id=None, source_id=None):
    for query_word in query_word_variants(lang, word):
        params = [lang, query_word]
        sql = ('SELECT DISTINCT parent_lang, parent_word, parent_id, rel, gloss '
               'FROM edges WHERE child_lang = ? AND child_word = ?')
        if etym_id is not None:
            sql += ' AND child_id = ?'
            params.append(etym_id)
        if source_id is not None:
            sql += ' AND child_source = ?'
            params.append(source_id)
        sql += ' ORDER BY parent_lang, parent_word, parent_id, rel'
        rows = list(conn.execute(sql, params))
        if rows:
            return [(r['parent_lang'], r['parent_word'], r['parent_id'], r['rel'],
                     r['gloss']) for r in rows]
    return []


def bfs_ancestry(conn, root, max_depth, max_nodes, exclude_rels=frozenset()):
    """Collect valid (lang, word, etymology ID) nodes and their edges."""
    source_id = root[3] if len(root) > 3 else None
    roots = resolve_entry_nodes(conn, root[0], root[1],
                                root[2] if len(root) > 2 else None, source_id)
    if not roots:
        return [], []
    visited = set(roots)
    order = list(roots)
    queue = deque((node, 0, source_id) for node in roots)
    edges = []
    seen_edges = set()
    while queue:
        node, depth, child_source = queue.popleft()
        if depth >= max_depth:
            continue
        parents_to_visit = get_parents(
            conn, node[0], node[1], node[2], child_source)
        for pl, pw, parent_id, rel, edge_gloss in parents_to_visit:
            if rel in exclude_rels:
                continue
            parents = resolve_entry_nodes(conn, pl, pw, parent_id or None)
            if len(parents) > 1 and not parent_id:
                parents = disambiguate_parent(
                    conn, node, edge_gloss, parents)
            for parent in parents:
                if parent == node:
                    continue
                edge = (node, parent, rel)
                if edge not in seen_edges:
                    edges.append(edge)
                    seen_edges.add(edge)
                if parent not in visited:
                    visited.add(parent)
                    order.append(parent)
                    queue.append((parent, depth + 1, None))
                    if len(visited) > max_nodes:
                        logging.getLogger('ancestry').warning(
                            'node limit %d reached; graph truncated', max_nodes)
                        return order, edges
    return order, edges


def transitive_reduction(order, edges):
    """Remove edge (u,v) when v is reachable from u via another path.
    Cycle members are kept. Returns new edge list with merged rel labels."""
    adj = {n: set() for n in order}
    rels = {}
    for u, v, rel in edges:
        if u == v or v not in adj:
            continue
        adj[u].add(v)
        rels.setdefault((u, v), [])
        if rel not in rels[(u, v)]:
            rels[(u, v)].append(rel)

    def reaches(start, target, exclude=None):
        seen = {start}
        dq = deque([start])
        while dq:
            x = dq.popleft()
            for y in adj.get(x, ()):
                if exclude and (x, y) == exclude:
                    continue
                if y == target:
                    return True
                if y not in seen:
                    seen.add(y)
                    dq.append(y)
        return False

    kept = []
    pruned = 0
    for (u, v), rl in rels.items():
        if reaches(v, u):  # cycle member: keep
            kept.append((u, v, '/'.join(rl)))
            continue
        if reaches(u, v, exclude=(u, v)):
            pruned += 1
            continue
        kept.append((u, v, '/'.join(rl)))
    logging.getLogger('ancestry').info(
        'transitive reduction: %d edges in, %d pruned, %d kept',
        len(rels), pruned, len(kept))
    return kept


def is_recon(lang):
    return lang.endswith('-pro')


def wiktionary_url(lang, word, langs):
    """Return the English Wiktionary URL for a (lang, word) node.

    Reconstructed terms (lang code ends '-pro') live under the
    Reconstruction: namespace; all other words are direct entry pages.
    """
    encoded = quote(word, safe='')
    if is_recon(lang):
        lname = (langs.get(lang) or lang).replace(' ', '_')
        return (f'https://en.wiktionary.org/wiki/'
                f'Reconstruction:{lname}/{encoded}')
    return f'https://en.wiktionary.org/wiki/{encoded}'


def sanitize_id(s):
    """Sanitize a string for use in a Mermaid node ID.

    Keeps only alphanumerics and underscores, collapses runs of
    underscores, and strips leading/trailing underscores.
    """
    s = re.sub(r'[^a-zA-Z0-9_]', '_', str(s))
    s = re.sub(r'_+', '_', s).strip('_')
    return s or 'node'


def format_gloss_for_label(gloss, max_total=50, max_line=25):
    """Format a gloss for a Mermaid node label.

    Truncates to max_total chars (at a word boundary, with ellipsis when
    truncated), then word-wraps into lines of at most max_line chars.
    Returns the text with <br/> line breaks, or '' when gloss is empty.
    """
    if not gloss:
        return ''
    text = gloss
    if len(text) > max_total:
        text = text[:max_total]
        last_space = text.rfind(' ')
        if last_space > max_total // 2:
            text = text[:last_space]
        text = text.rstrip() + '…'
    lines = []
    current = ''
    for word in text.split():
        candidate = f'{current} {word}' if current else word
        if current and len(candidate) > max_line:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return '<br/>'.join(lines)


def fetch_glosses(conn, order, overrides=None):
    """Return {(lang, word, etym_id): gloss} for nodes in order.

    overrides: optional {node: gloss} map for nodes whose exact source row
    is known (e.g. the webapp's selected entry). Several entries rows can
    share one node's (lang, word, etym_id) — de:Zeit noun vs surname, both
    etym_id 'time' — and the plain LIMIT 1 lookup then picks an arbitrary
    row. An override wins instead; an empty override suppresses the gloss
    rather than falling back to another row's.
    """
    overrides = overrides or {}
    glosses = {}
    for lang, word, etym_id in order:
        node = (lang, word, etym_id)
        if node in overrides:
            gloss = overrides[node]
        else:
            row = conn.execute(
                'SELECT gloss FROM entries WHERE lang = ? AND word = ? '
                'AND etym_id = ? LIMIT 1', (lang, word, etym_id)).fetchone()
            if row is None:
                continue
            gloss = row['gloss'] if isinstance(row, sqlite3.Row) else row[0]
        if gloss:
            glosses[node] = gloss
    return glosses


def emit_mermaid(root, order, edges, langs, conn=None, gloss_overrides=None):
    """Render the ancestry graph as Mermaid text.

    gloss_overrides: optional {node: gloss} map passed through to
    fetch_glosses (requires conn); use it when a node's exact source row is
    known but several rows share its (lang, word, etym_id).
    """
    idx = {}
    used_ids = set()
    for node in order:
        lang, word, etym_id = node
        parts = [sanitize_id(word), sanitize_id(lang)]
        if etym_id:
            parts.append(sanitize_id(etym_id))
        base = '_'.join(parts)
        node_id = base
        counter = 1
        while node_id in used_ids:
            node_id = f'{base}_{counter}'
            counter += 1
        used_ids.add(node_id)
        idx[node] = node_id
    word_counts = Counter((node[0], node[1]) for node in order)
    glosses = (fetch_glosses(conn, order, gloss_overrides)
               if conn is not None else {})
    lines = ['flowchart BT']
    recon_ids = []
    for node in order:
        lang, word, etym_id = node
        disp = ('*' if is_recon(lang) else '') + word
        lname = langs.get(lang) or lang
        label = f'{disp}<br/>{lname}'
        if word_counts[(lang, word)] > 1:
            label += f'<br/>id: {etym_id or "(none)"}'
        gloss = glosses.get(node)
        if gloss:
            label += f'<br/>{format_gloss_for_label(gloss)}'
        label = label.replace('"', "'").replace('\n', ' ')
        lines.append(f'    {idx[node]}["{label}"]')
        if is_recon(lang):
            recon_ids.append(idx[node])
    for u, v, rel in edges:
        if u not in idx or v not in idx:
            continue
        lbl = rel.replace('|', '/').replace('"', "'")
        lines.append(f'    {idx[u]} -->|{lbl}| {idx[v]}')
    for node in order:
        lang, word, _etym_id = node
        url = wiktionary_url(lang, word, langs)
        lines.append(f'    click {idx[node]} "{url}"')
    if recon_ids:
        lines.append('    classDef recon stroke-dasharray:4 3;')
        lines.append('    class ' + ','.join(recon_ids) + ' recon;')
    return '\n'.join(lines)


def cmd_ancestry(args):
    log = logging.getLogger('ancestry')
    conn = open_db(args.db)
    langs = load_langs(conn)
    lang = resolve_lang(conn, langs, args.lang)
    word, _ = norm_node_word(clean_term(args.word) or args.word.strip())
    entry_word = resolve_entry_word(conn, lang, word)
    if entry_word is None:
        raise SystemExit(f'word {word!r} ({lang}) not found in entries table')
    word = entry_word
    root = (lang, word)
    t0 = time.time()

    poss = [r['pos'] for r in conn.execute(
        'SELECT DISTINCT pos FROM entries WHERE lang = ? AND word = ?',
        (lang, word))]
    log.info('word %r (%s) pos: %s', word, langs.get(lang, lang), ', '.join(poss))

    exclude = frozenset(r.strip() for r in args.exclude_rels.split(',') if r.strip())
    if exclude:
        log.info('excluding relation types: %s', sorted(exclude))
    order, edges = bfs_ancestry(conn, root, args.depth, args.max_nodes,
                                exclude)
    log.info('BFS: %d nodes, %d raw edges (%.2fs)', len(order), len(edges),
             time.time() - t0)
    if not edges:
        log.warning('no etymology edges found for %r (%s)', word, lang)
    if not args.no_reduce and edges:
        edges = transitive_reduction(order, edges)
    mmd = emit_mermaid(root, order, edges, langs, conn=conn)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            f.write(mmd + '\n')
        log.info('wrote %s', args.out)
    print(mmd)
    conn.close()


def cmd_info(args):
    conn = open_db(args.db)
    langs = load_langs(conn)
    lang = resolve_lang(conn, langs, args.lang)
    word, _ = norm_node_word(clean_term(args.word) or args.word.strip())
    query_word = resolve_entry_word(conn, lang, word) or word
    print(f'== {word} ({langs.get(lang, lang)} / {lang}) ==')
    poss = [r['pos'] for r in conn.execute(
        'SELECT DISTINCT pos FROM entries WHERE lang = ? AND word = ?',
        (lang, query_word))]
    print('pos:', ', '.join(poss) if poss else '(not in entries table)')
    parents = get_parents(conn, lang, word)
    print(f'direct parents ({len(parents)}):')
    for pl, pw, parent_id, rel, _gloss in parents:
        disp = ('*' if is_recon(pl) else '') + pw
        if parent_id:
            disp += f' [id: {parent_id}]'
        print(f'  - {rel}: {disp} ({langs.get(pl, pl)} / {pl})')
    children = list(conn.execute(
        'SELECT child_lang, child_word, rel FROM edges '
        'WHERE parent_lang = ? AND parent_word = ? LIMIT 50', (lang, word)))
    n_children = conn.execute(
        'SELECT COUNT(DISTINCT child_lang || char(0) || child_word) FROM edges '
        'WHERE parent_lang = ? AND parent_word = ?', (lang, word)).fetchone()[0]
    print(f'direct children ({n_children}, showing up to 50):')
    for r in children:
        disp = ('*' if is_recon(r['child_lang']) else '') + r['child_word']
        print(f'  - {r["rel"]}: {disp} ({langs.get(r["child_lang"], r["child_lang"])})')
    conn.close()


def main():
    if sys.stdout.encoding and sys.stdout.encoding.lower().replace('-', '') != 'utf8':
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass
    setup_logging()
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)

    pb = sub.add_parser('build', help='build the SQLite graph index from the dump')
    pb.add_argument('--dump', default=DEFAULT_DUMP)
    pb.add_argument('--db', default=DEFAULT_DB)
    pb.add_argument('--limit', type=int, default=0,
                    help='stop after N lines (for testing; disables lite sync)')
    pb.add_argument('--no-sync-lite', dest='sync_lite', action='store_false',
                    default=True,
                    help='do not regenerate the lite dump, lite DB, and examples '
                         'after a full data.pruned.jsonl build')
    pb.set_defaults(func=cmd_build)

    pa = sub.add_parser(
        'ancestry', help='print Mermaid ancestry using valid entries only')
    pa.add_argument('word')
    pa.add_argument('--lang', required=True, help='language code or name')
    pa.add_argument('--db', default=DEFAULT_DB)
    pa.add_argument('--depth', type=int, default=40)
    pa.add_argument('--max-nodes', type=int, default=400)
    pa.add_argument('--no-reduce', action='store_true',
                    help='disable transitive reduction of short-circuit edges')
    pa.add_argument('--exclude-rels', default='',
                    help='comma-separated relation types to exclude '
                         '(e.g. "affix,surface analysis,clipping,blend")')
    pa.add_argument('--out', help='also write Mermaid text to this file')
    pa.set_defaults(func=cmd_ancestry)

    pi = sub.add_parser('info', help='show dump knowledge about a word')
    pi.add_argument('word')
    pi.add_argument('--lang', required=True)
    pi.add_argument('--db', default=DEFAULT_DB)
    pi.set_defaults(func=cmd_info)

    args = p.parse_args()
    args.func(args)


if __name__ == '__main__':
    main()
