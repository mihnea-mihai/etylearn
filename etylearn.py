#!/usr/bin/env python3
"""etylearn - derive etymological relationships and word ancestry from a
kaikki.org Wiktionary JSONL dump (default: the pruned input/data.pruned.jsonl;
pipeline: full data.jsonl -> pruned data.pruned.jsonl -> lite data.lite.jsonl).

Subcommands:
  build     Two-pass build of a SQLite graph index (input/etym.db).
            Pass 1 streams the dump (binary mode, recording each line's byte
            offset) and builds the entries table keyed by integer source_id,
            plus an in-memory lookup for parent resolution. Pass 2 streams
            the dump again, extracts etymology edges, resolves each parent
            reference to a source_id (using the same diacritic/letter-
            substitution fallback chain as query time), disambiguates
            multi-match references at build time, and skips dangling refs.
            Edges are stored as (child_source_id, parent_source_id, rel).
            Full data.pruned.jsonl builds also sync the lite dump, lite DB,
            and examples (disable with --no-sync-lite).
  ancestry  Print ancestry using valid dump entries only, as Graphviz DOT.
  info      Show what the dump knows about a word (pos, parents, children).

All activity is logged to logs/etylearn.log.
"""
import argparse
import json
import logging
import os
import re
import sqlite3
import subprocess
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
# offset as integer source_id PK); trim_entry() derives this view on demand
# from a fetched line.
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

# form_of linkage (senses[].form_of and word-level form_of) is captured as
# its own relation so it can be excluded at query time (CLI
# --exclude-rels form_of; webapp ?exclude=form_of): form_of is mostly
# inflection, not ancestry. User spec 2026-12-30: capture ALL form_of edges
# (e.g. ine-pro wédōr -> wódr̥/wédr̥ "collective of", which exists only as
# sense-level form_of, no etymology templates).
FORM_OF_REL = 'form_of'

# Downward (descendants) traversal ALLOWLIST (user spec 2026-12-30:
# "downwards edges should only be inh/bor/der and similar, and ety/etymon;
# no affix family, no compound, etc"). bfs_descendants (and the down half
# of bfs_bidirectional) follows ONLY these rels: the inh/bor/der family
# incl. learned/semi-learned borrowing, plus root, back-formation and
# calque/partial calque. Bare ety/etymon edges are stored as rel 'derived'
# (ETY_DEFAULT_REL), so they are covered; ety:af / ety:com edges carry
# affix/compound rels and are excluded like all other affix/compound
# edges (user chose the rel allowlist over tracking source templates).
# Everything else — form_of, the affix family incl. -base variants,
# compound, surface analysis, blend, clipping — is NOT followed going
# down. Upward (bfs_ancestry) keeps ALL rels. Query-time only, no rebuild.
DOWNWARD_ALLOWED_RELS = frozenset({
    'inherited', 'derived', 'borrowed',
    'learned borrowing', 'semi-learned borrowing',
    'root', 'back-formation', 'calque', 'partial calque',
})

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


# --- Language code aliases ----------------------------------------------------
# Wiktionary "special" language codes (e.g. la-lat "Late Latin", en-US
# "American English") are varieties of a parent language. When a parent ref
# points to a special code but the dump only has entries under the parent
# code, lookup should fall back: la-lat:sēra -> la:sēra.
#
# Source: https://en.wiktionary.org/wiki/Wiktionary:List_of_languages/special
# CSV: input/lang_code_aliases.csv (code, parent_code), generated from the
# page's special-languages table. Only resolved parent codes are included.
#
# The fallback chain is transitive (la-eme -> la-med -> la) and used at both
# build time (_resolve_parent_at_build) and query time (resolve_entry_word,
# find_entry_source_ids, find_first_entry_source_id). The original lang code
# is always tried first; fallbacks only kick in when the primary lookup
# returns no rows, so existing resolutions are never reordered.

def _load_lang_aliases():
    """Load {code: parent_code} from input/lang_code_aliases.csv."""
    import csv
    path = os.path.join('input', 'lang_code_aliases.csv')
    aliases = {}
    if not os.path.exists(path):
        return aliases
    with open(path, 'r', encoding='utf-8', newline='') as f:
        reader = csv.DictReader(f)
        for row in reader:
            code = (row.get('code') or '').strip()
            parent = (row.get('parent_code') or '').strip()
            if code and parent and code != parent:
                aliases[code] = parent
    return aliases

LANG_ALIASES = _load_lang_aliases()


def lang_fallback_chain(lang):
    """Return [lang, parent, grandparent, ...] following LANG_ALIASES.

    Cycle-safe: stops if a code repeats. The input lang is always first.
    """
    chain = [lang]
    seen = {lang}
    current = lang
    while current in LANG_ALIASES:
        current = LANG_ALIASES[current]
        if current in seen:
            break
        chain.append(current)
        seen.add(current)
    return chain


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


# PAREN-STRIP fallback tiers (user spec 2027-01-02, gem-pro:stunōną case):
# parent refs and user queries sometimes carry Wiktionary's optional-letter
# notation — ine-pro:*(s)ten- — while no entry exists under that exact
# spelling (the entries are ine-pro:sten- 'to groan', ine-pro:ten- 'to
# stretch', ine-pro:(s)tenh₂- 'to thunder'), so the ref dangles and no
# parent edge is built. query_word_variants appends two LAST tiers,
# composed on every earlier variant: unwrap the parens ((s)ten- -> sten-)
# then drop the parenthesized groups ((s)ten- -> ten-). First variant with
# rows still wins, so exact/normalized/substitution matches are never
# reordered and only previously-dangling refs and queries change.
# Measured on the full dump 2027-01-02 (scratchpad/scan_paren_refs.py):
# 8,952 distinct paren refs / 22,514 edge occurrences; 547 distinct already
# resolve exactly (untouched). Of the dangling occurrences: drop-group
# fixes 6,359, unwrap 337, both forms exist for 282 (152 distinct refs —
# tier order decides those; unwrap first because it risks landing on
# alt-form entries that form_of-chain to the right lemma, while
# drop-group-first risks unrelated lexemes, e.g. (s)ten- -> ten- 'stretch'
# instead of sten- 'groan'; examples in scratchpad/scan_paren_both_report.txt),
# and 8,447 still dangle (neither form exists). Reverse direction (entry
# carries the parens, ref does not — e.g. poz-pro ref aku vs entry
# (i-)aku): 519 occurrences query-side stripping cannot fix; that would
# need entry-side aliasing at build time.
# Build-verified on the full dump 2027-01-02 (base 046977d vs this change,
# scratchpad/diff_base_new.py): +7,151 edges added, -1 removed. The single
# removal is the documented secondary-affix suppression kicking in now that
# a previously-dangling first affix template resolves: es:estoconazo lost
# its secondary 'af es -azo' edge but gained affix-base -> es:estocada (the
# semantically right base). gem-pro:stunōną gains parent ine-pro:sten-
# 'to groan' (base: 0 parents).
PAREN_UNWRAP_RE = re.compile(r'\(([^()]*)\)')
PAREN_DROP_RE = re.compile(r'\([^()]*\)')


def paren_strip_variants(word):
    """Fallback forms of a paren-containing word: unwrap the parentheses
    (keep the content) and drop the parenthesized groups entirely.
    Whitespace-collapsed, non-empty, deduped; the original is excluded."""
    out = []
    for v in (PAREN_UNWRAP_RE.sub(r'\1', word), PAREN_DROP_RE.sub('', word)):
        v = re.sub(r'\s+', ' ', v).strip()
        if v and v != word and v not in out:
            out.append(v)
    return out


def query_word_variants(lang, word):
    """Ordered lookup forms: exact word, then per-lang normalized fallbacks,
    then per-lang letter substitutions composed on top of every earlier
    tier, then paren-strip fallbacks (unwrap, drop-group) composed on every
    earlier tier. First variant with rows wins, so later tiers never
    reorder earlier ones."""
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
    if any('(' in v for v in variants):
        for base in list(variants):
            for stripped in paren_strip_variants(base):
                if stripped not in variants:
                    variants.append(stripped)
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


def has_form_of(obj):
    """True when the entry carries any form_of linkage (word or sense level)."""
    if obj.get('form_of'):
        return True
    for sense in obj.get('senses') or []:
        if isinstance(sense, dict) and sense.get('form_of'):
            return True
    return False


def iter_form_of_targets(obj):
    """Yield (word, gloss) for every form_of linkage in the entry.

    Sense-level form_of carries that sense's glosses as the edge gloss;
    word-level form_of (rare) carries the entry's full gloss. Linkage items
    are dicts trimmed to {'word': ...} in the pruned dump; plain strings are
    tolerated. The parent lang is always the entry's own lang and items
    carry no etym_id, so parents resolve by (lang, word) alone.
    """
    for sense in obj.get('senses') or []:
        if not isinstance(sense, dict):
            continue
        targets = sense.get('form_of')
        if not targets:
            continue
        gloss = '; '.join(g.strip() for g in sense.get('glosses') or []
                          if isinstance(g, str) and g.strip())
        for item in targets:
            word = item.get('word') if isinstance(item, dict) else item
            if isinstance(word, str) and word.strip():
                yield word, gloss
    targets = obj.get('form_of')
    if targets:
        gloss = extract_full_gloss(obj)
        for item in targets:
            word = item.get('word') if isinstance(item, dict) else item
            if isinstance(word, str) and word.strip():
                yield word, gloss


# Inline etymologies (Module:etymon `<ety:kw<term>...>` modifiers on
# ety/etymon term args): a term whose page carries no etymon template of its
# own gets its etymology inlined on the linking page, written right in the
# wikitext, e.g. itc-pro:hendō's
# `ine-pro:<alt:*gʰnédti><ety:af<*gʰed-><*-né-><*-ti<id:verb>>>`.
# split_term_mods parses such term args nested-aware instead of breaking on
# the bracket artifacts flat ANNOT_RE stripping leaves behind, and when the
# direct term does not resolve to an entry, _inline_fallback_edges walks the
# inline tree, emitting an edge to the first resolvable term of each branch
# (stop-at-resolvable) with the INLINE keyword's relation. User spec
# 2027-01-02 (hendō -> ine-pro:gʰed-): scope is direct-edge recovery plus
# fallback ONLY when the direct term is unresolvable; chains through
# resolvable terms stay with that entry's own templates (star-style).
# Fallback edges are tagged (tidx, False): the etymon template is not an
# affix-family template, so secondary-affix suppression neither skips these
# edges nor triggers on them.
INLINE_ETY_MAX_DEPTH = 12


def split_term_mods(text):
    """Split a term ref into (term_text, mods).

    mods is a list of (name, value) from the top-level <...> groups, parsed
    nested-aware: a mod value may itself contain balanced <...> groups
    (inline etymologies, HTML inside <pos:...>). An unbalanced group leaves
    the rest of the string in term_text, where the caller's artifact check
    catches the residual brackets.
    """
    mods = []
    out = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] == '<':
            depth = 1
            j = i + 1
            while j < n and depth:
                if text[j] == '<':
                    depth += 1
                elif text[j] == '>':
                    depth -= 1
                j += 1
            if depth:
                out.append(text[i:])
                break
            inner = text[i + 1:j - 1]
            name, sep, value = inner.partition(':')
            mods.append((name.strip(), value.strip() if sep else ''))
            i = j
        else:
            out.append(text[i])
            i += 1
    return ''.join(out), mods


def parse_inline_ety_group(ety_value):
    """Parse the value of an inline `<ety:...>` modifier.

    Returns (keyword, raw_cells) for the FIRST keyword group: the keyword is
    the text before the first '<' (colon-separated runs take the first
    name), and raw_cells are the insides of the following balanced <...>
    term cells. A bare ':kw' run starts a further keyword group — parsing
    stops there (same policy as the call-level component loop: deeper groups
    are not followed). '<<...>>' double-bracket groups (keyword modifiers,
    unknown terms) are skipped. Returns (None, []) when no keyword is present.
    """
    lt = ety_value.find('<')
    if lt == -1:
        kw_run, rest = ety_value, ''
    else:
        kw_run, rest = ety_value[:lt], ety_value[lt:]
    names = [p.strip() for p in kw_run.split(':') if p.strip()]
    if not names:
        return None, []
    cells = []
    i = 0
    n = len(rest)
    while i < n:
        if rest.startswith('<<', i):
            j = rest.find('>>', i + 2)
            if j == -1:
                break
            i = j + 2
            continue
        if rest[i] == '<':
            depth = 1
            j = i + 1
            while j < n and depth:
                if rest[j] == '<':
                    depth += 1
                elif rest[j] == '>':
                    depth -= 1
                j += 1
            if depth:
                break
            inner = rest[i + 1:j - 1]
            if inner.strip():
                cells.append(inner)
            i = j
            continue
        j = rest.find('<', i)
        if j == -1:
            j = n
        if rest[i:j].strip():
            # bare text: a further keyword group (or malformed text) — stop
            break
        i = j
    return names[0], cells


def _parse_inline_cell(raw_cell, context_lang, entry_lang, entry_word):
    """Parse one inline-etymology term cell into a dict, or None when the
    cell is not a usable term (keyword marker, bracket artifact, empty,
    self-reference). The dict carries lang, word ('' when the cell has no
    written form of its own), id, ety (nested inline etymology value) and
    the raw cell for affix/base role assignment."""
    if raw_cell.startswith(':') or raw_cell.startswith('+'):
        return None
    text, mods = split_term_mods(raw_cell)
    ref = clean_term(text)
    if not ref or ETY_COMPONENT_ARTIFACT_RE.search(ref):
        return None
    alt = id_ = ety = ''
    for name, value in mods:
        if name == 'alt':
            alt = value
        elif name == 'id':
            id_ = value
        elif name == 'ety':
            ety = value
    if ':' in ref:
        plang, _, word = ref.partition(':')
    else:
        plang, word = context_lang, ref
    plang = clean_term(plang)
    if not plang:
        return None
    cw = clean_term(word)
    if not cw and not word.strip():
        # empty term text: the alt form is the only written form
        cw = clean_term(alt)
    if not cw:
        return {'lang': plang, 'word': '', 'id': clean_id(id_), 'ety': ety,
                'raw': raw_cell}
    pw, _star = norm_node_word(cw)
    if not pw or (plang == entry_lang and pw == entry_word):
        return None
    return {'lang': plang, 'word': pw, 'id': clean_id(id_), 'ety': ety,
            'raw': raw_cell}


def _inline_fallback_edges(entry_lang, entry_word, child_id, gloss, ety_value,
                           context_lang, args, resolve, tidx, edges, tags,
                           depth=0):
    """Walk one inline etymology tree, emitting fallback edges.

    Emits an edge from the entry to the first resolvable term of each branch
    (stop-at-resolvable) and recurses through unresolvable terms that carry
    their own nested inline etymology. Edge rels come from the inline keyword
    via ETY_REL_MAP, with affix/base roles assigned across sibling cells via
    component_relations. Unmapped keywords yield no edges (same policy as
    unknown relation tokens at call level).
    """
    if depth > INLINE_ETY_MAX_DEPTH:
        return
    keyword, raw_cells = parse_inline_ety_group(ety_value)
    if not keyword:
        return
    rel = ETY_REL_MAP.get(keyword.strip().lower())
    if rel is None:
        return
    cells = []
    for position, raw_cell in enumerate(raw_cells):
        cell = _parse_inline_cell(raw_cell, context_lang, entry_lang,
                                  entry_word)
        if cell is None:
            continue
        cell['position'] = position
        cells.append(cell)
    if not cells:
        return
    relation_words = [(c['raw'], c['id'], c['position']) for c in cells]
    rels = component_relations(rel, relation_words, args)
    for cell, word_rel in zip(cells, rels):
        pw = cell['word']
        if pw and resolve(cell['lang'], pw, cell['id']):
            edges.append((entry_lang, entry_word, child_id, cell['lang'], pw,
                          cell['id'], word_rel, gloss))
            tags.append((tidx, False))
            continue
        if cell['ety']:
            _inline_fallback_edges(entry_lang, entry_word, child_id, gloss,
                                   cell['ety'], cell['lang'], args, resolve,
                                   tidx, edges, tags, depth + 1)


def _extract_entry_impl(obj, resolve=None):
    """Return (entry IDs, ID-aware edges, edge tags) for one dump entry.

    entry IDs is [main_id] ([] when the entry declares no etymology ID) and
    every edge carries child_id = main_id, so all of a line's edges are found
    through its single entries row. tags[i] = (template_index, is_affix) for
    edges[i]; is_affix marks templates whose base relation belongs to the
    affix family (affix/suffix/prefix/confix). The build uses the tags to
    keep only the first affix-family template that stores an edge: edges
    from later affix-family templates of the same entry are skipped, while
    all edges of the primary template itself and all non-affix templates
    are kept. form_of edges carry no template: they get the sentinel tag
    (-1, False) and are never suppressed.

    resolve (optional) is a callable (parent_lang, parent_word, parent_id)
    -> candidates used ONLY for inline-etymology fallback decisions (build
    pass 2 passes _resolve_parent_at_build bound to the lookup). When None,
    extraction is pure: direct edges only, no fallback edges.
    """
    entry_lang = (obj.get('lang_code') or '').strip()
    entry_word = clean_term(obj.get('word') or '')
    if not entry_lang or not entry_word:
        return [], [], []
    entry_word, _ = norm_node_word(entry_word)
    templates = obj.get('etymology_templates') or []
    main_id = main_entry_id(obj)
    entry_ids = [main_id] if main_id else []
    default_id = main_id
    edges = []
    tags = []
    for tidx, t in enumerate(templates):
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
            # Nested-aware mod stripping for the relation marker too
            # (':af<surf>', ':bor<<unc>>'); flat ANNOT_RE mangles nested mods.
            rel_arg = clean_term(split_term_mods(str(args.get('2') or ''))[0])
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
                # Nested-aware modifier stripping: term args may carry
                # <alt:...>/<id:...>/<t:...> mods and inline etymologies
                # <ety:kw<term>...> (Module:etymon tree notation). Flat
                # ANNOT_RE stripping left orphan brackets on nested mods and
                # broke the whole component loop on such refs.
                text, mods = split_term_mods(raw_ref)
                ref = clean_term(text)
                if not ref:
                    continue
                if ref.startswith(':'):
                    break
                if ETY_COMPONENT_ARTIFACT_RE.search(ref):
                    # Python-like list/template serializations and unbalanced
                    # bracket artifacts are not reliable word references. Do
                    # not turn their leftover brackets into graph nodes.
                    break
                alt = ety_value = ''
                parent_id = ''
                for name, value in mods:
                    if name == 'id':
                        parent_id = clean_id(value)
                    elif name == 'alt':
                        alt = value
                    elif name == 'ety':
                        ety_value = value
                if ':' in ref:
                    plang, _, word = ref.partition(':')
                else:
                    plang = entry_lang
                    word = ref
                plang = clean_term(plang)
                if not plang:
                    continue
                cw = clean_term(word)
                if not cw and ety_value and not word.strip():
                    # Empty term text on a term carrying an inline etymology
                    # (e.g. `ine-pro:<alt:*gʰnédti><ety:...>`): the alt form
                    # is the only written form of the term.
                    cw = clean_term(alt)
                pw = ''
                if cw:
                    pw, _star = norm_node_word(cw)
                if pw and plang == entry_lang and pw == entry_word:
                    continue
                if pw:
                    components.append((plang, pw, parent_id, raw_ref,
                                       int(key) - component_start))
                if ety_value and resolve is not None:
                    # Inline etymology fallback (user spec 2027-01-02): only
                    # when the direct term does not resolve to an entry.
                    direct_resolves = bool(pw) and bool(
                        resolve(plang, pw, parent_id))
                    if not direct_resolves:
                        _inline_fallback_edges(
                            entry_lang, entry_word, child_id, gloss,
                            ety_value, plang, args, resolve, tidx, edges,
                            tags)
            relation_words = [(raw_ref, parent_id, position)
                              for _plang, _pw, parent_id, raw_ref, position
                              in components]
            rels = component_relations(rel, relation_words, args)
            is_affix = rel in AFFIX_BASE_RELS
            for (plang, pw, parent_id, _raw_ref, _position), word_rel in zip(
                    components, rels):
                edges.append((entry_lang, entry_word, child_id,
                              plang, pw, parent_id, word_rel, gloss))
                tags.append((tidx, is_affix))
            continue
        else:
            continue
        plang = clean_term(plang)
        if not plang:
            continue
        gloss = args.get('t') or args.get('t1') or None
        rels = component_relations(rel, words, args)
        is_affix = rel in AFFIX_BASE_RELS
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
            tags.append((tidx, is_affix))
    # form_of linkage (sense-level and word-level): not etymology-template
    # data, but captured as rel 'form_of' so it can be excluded at query
    # time. Parent lang is the entry's own lang; items carry no etym_id.
    # Dedup by normalized parent word (first gloss wins), skip self-refs.
    # Tags use the sentinel (-1, False): no template, never affix-family,
    # so secondary-affix suppression never skips form_of edges.
    seen_form_of = set()
    for target_word, fo_gloss in iter_form_of_targets(obj):
        cw = clean_term(target_word)
        if not cw:
            continue
        pw, _star = norm_node_word(cw)
        if not pw or pw == entry_word or pw in seen_form_of:
            continue
        seen_form_of.add(pw)
        edges.append((entry_lang, entry_word, default_id,
                      entry_lang, pw, '', FORM_OF_REL, fo_gloss or None))
        tags.append((-1, False))
    return entry_ids, edges, tags


def extract_entry(obj, resolve=None):
    """Return (entry IDs, ID-aware edges) for one dump entry.

    entry IDs is [main_id] ([] when the entry declares no etymology ID) and
    every edge carries child_id = main_id, so all of a line's edges are found
    through its single entries row. resolve (optional) enables
    inline-etymology fallback edges; see _extract_entry_impl.
    """
    entry_ids, edges, _tags = _extract_entry_impl(obj, resolve)
    return entry_ids, edges


def extract_entry_tagged(obj, resolve=None):
    """Return (entry IDs, edges, tags); tags[i] = (template_index, is_affix).

    Same edges as extract_entry, plus the per-edge template metadata the
    build needs for secondary affix-family suppression.
    """
    return _extract_entry_impl(obj, resolve)


def extract_edges(obj, resolve=None):
    """Extract parent edges as (child lang, word, parent lang, word, rel, gloss)."""
    _entry_ids, edges = extract_entry(obj, resolve)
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
    for pragma in ('journal_mode=MEMORY', 'synchronous=OFF',
                   'cache_size=-200000'):
        cur.execute('PRAGMA ' + pragma)
        cur.fetchall()
    cur.executescript('''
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
        CREATE INDEX idx_entries_lookup ON entries(lang, word, etym_id);
        CREATE TABLE edges(
            child_source_id INTEGER NOT NULL,
            parent_source_id INTEGER NOT NULL,
            rel TEXT NOT NULL,
            gloss TEXT,
            PRIMARY KEY(child_source_id, parent_source_id, rel)
        ) WITHOUT ROWID;
        CREATE INDEX idx_edges_parent ON edges(parent_source_id);
        CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
    ''')
    conn.commit()

    dump_path = os.path.abspath(args.dump)
    dump_size = os.path.getsize(dump_path)
    BATCH = 500000

    # --- Pass 1: entries + in-memory lookup for parent resolution ---
    # lookup: {(lang, word): [(source_id, pos, gloss, etym_id), ...]}
    log.info('pass 1/2: scanning dump %s for entries', args.dump)
    lookup = {}
    langs_batch = {}
    entries_batch = []
    n_lines = n_entries = 0

    def flush_entries():
        if langs_batch:
            cur.executemany(
                'INSERT OR IGNORE INTO langs(code, name) VALUES (?, ?)',
                list(langs_batch.items()))
            langs_batch.clear()
        if entries_batch:
            cur.executemany(
                'INSERT OR REPLACE INTO entries(source_id, line_no, byte_offset, '
                'lang, word, pos, etym_id, gloss) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                entries_batch)
            entries_batch.clear()
        conn.commit()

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
                log.info('... pass 1: %d lines, %d entries, %.1fs (%.0f lines/s)',
                         n_lines, n_entries, dt, n_lines / dt)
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
            main_id = main_entry_id(obj)
            n_entries += 1
            source_id = n_entries
            entries_batch.append(
                (source_id, n_lines, offset, lc, w_clean, pos, main_id, entry_gloss))
            key = (lc, w_clean)
            lookup.setdefault(key, []).append(
                (source_id, pos, entry_gloss, main_id, has_form_of(obj)))
            if len(entries_batch) >= BATCH:
                flush_entries()
    flush_entries()
    log.info('pass 1 done: %d lines, %d entries, %d lookup keys, %.1fs',
             n_lines, n_entries, len(lookup), time.time() - t0)

    # --- Pass 2: resolve edges to source_ids ---
    log.info('pass 2/2: resolving edges')
    edges_batch = []
    n_edges = n_dangling = n_disambiguated = 0
    n_affix_suppressed = 0
    t1 = time.time()

    def resolve_parent(parent_lang, parent_word, parent_id):
        """Resolver handed to extraction for inline-etymology fallback
        decisions (stop-at-resolvable walk); storage resolution below uses
        the same function, so the decisions agree."""
        return _resolve_parent_at_build(lookup, parent_lang, parent_word,
                                        parent_id)

    def flush_edges():
        if edges_batch:
            cur.executemany(
                'INSERT OR IGNORE INTO edges(child_source_id, parent_source_id, '
                'rel, gloss) VALUES (?, ?, ?, ?)', edges_batch)
            edges_batch.clear()
        conn.commit()

    with open(dump_path, 'rb') as f:
        line_no = 0
        source_id = 0
        while True:
            line = f.readline()
            if not line:
                break
            line_no += 1
            if args.limit and line_no > args.limit:
                break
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
            source_id += 1
            if not obj.get('etymology_templates') and not has_form_of(obj):
                continue
            _entry_ids, extracted, tags = extract_entry_tagged(
                obj, resolve_parent)
            if not extracted:
                continue
            child_pos = obj.get('pos') or ''
            child_gloss = extract_full_gloss(obj)
            child_id = main_entry_id(obj)
            primary_affix_tpl = None
            for edge, (tidx, is_affix) in zip(extracted, tags):
                (child_lang, child_word, _child_id, parent_lang, parent_word,
                 parent_id, rel, edge_gloss) = edge
                if (is_affix and primary_affix_tpl is not None
                        and tidx != primary_affix_tpl):
                    # An earlier affix-family template of this entry already
                    # stored an edge; later ones are secondary and skipped.
                    n_affix_suppressed += 1
                    continue
                resolved = _resolve_parent_at_build(
                    lookup, parent_lang, parent_word, parent_id)
                if not resolved:
                    n_dangling += 1
                    continue
                if len(resolved) > 1:
                    n_disambiguated += 1
                    parent_source_id = _disambiguate_at_build(
                        resolved, child_id, child_gloss, child_pos,
                        edge_gloss, rel)
                else:
                    parent_source_id = resolved[0][0]
                edges_batch.append(
                    (source_id, parent_source_id, rel, edge_gloss))
                n_edges += 1
                if is_affix and primary_affix_tpl is None:
                    primary_affix_tpl = tidx
                if len(edges_batch) >= BATCH:
                    flush_edges()
    flush_edges()
    log.info('pass 2 done: %d edges, %d dangling skipped, %d disambiguated, '
             '%d secondary-affix suppressed, %.1fs',
             n_edges, n_dangling, n_disambiguated, n_affix_suppressed,
             time.time() - t1)

    cur.execute('INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)',
                ('built_at', time.strftime('%Y-%m-%d %H:%M:%S')))
    cur.execute('INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)',
                ('lines', str(n_lines)))
    cur.execute('INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)',
                ('dump_path', dump_path))
    cur.execute('INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)',
                ('dump_size', str(dump_size)))
    conn.commit()
    for table in ('langs', 'entries', 'edges'):
        c = cur.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
        log.info('table %s: %d rows', table, c)
    conn.close()
    log.info('build done: %d lines in %.1fs -> %s',
             n_lines, time.time() - t0, args.db)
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


def _resolve_parent_at_build(lookup, parent_lang, parent_word, parent_id):
    """Resolve a parent reference to candidate entries using the lookup dict.

    Applies the same query_word_variants fallback chain used at query time:
    exact word first, then per-lang normalized forms, then letter
    substitutions. First variant with matches wins.

    When parent_id is non-empty, only candidates with matching etym_id are
    returned. When parent_id is empty, all candidates for (lang, word) are
    returned (matching the old resolve_entry_nodes behavior).

    Returns a list of (source_id, pos, gloss, etym_id, is_form) tuples
    (is_form = the entry is itself a form_of inflection/alternative form),
    or [] when no entry matches (dangling reference).
    """
    plang = clean_term(parent_lang)
    if not plang:
        return []
    pw = clean_term(parent_word)
    if not pw:
        return []
    pw, _ = norm_node_word(pw)
    if not pw:
        return []
    pid = clean_id(parent_id)
    for lang in lang_fallback_chain(plang):
        for variant in query_word_variants(lang, pw):
            key = (lang, variant)
            if key not in lookup:
                continue
            candidates = lookup[key]
            if pid:
                filtered = [c for c in candidates if c[3] == pid]
                if filtered:
                    return filtered
            else:
                return candidates
    return []


def _disambiguate_at_build(candidates, child_id, child_gloss, child_pos,
                           edge_gloss, rel=''):
    """Pick one parent source_id from multiple candidates at build time.

    Same strategy as the old query-time disambiguate_parent:
    1. Etym_id match with child (when child has an etym_id)
    2. form_of edges only: prefer candidates that are not themselves
       form_of entries (lemmas) — see the tier below
    3. Gloss similarity (child gloss + edge gloss vs candidate gloss)
    4. POS match with child
    5. Prefer noun
    6. First by source_id (deterministic fallback)

    candidates: list of (source_id, pos, gloss, etym_id[, is_form]) tuples;
    is_form defaults to False when absent. rel is the edge relation; the
    lemma-preference tier (step 2) applies only when rel == FORM_OF_REL.
    Returns a single source_id.
    """
    if len(candidates) <= 1:
        return candidates[0][0]

    # Step 1: exact etym_id match between child and candidate
    if child_id:
        id_matches = [c for c in candidates if c[3] == child_id]
        if len(id_matches) == 1:
            return id_matches[0][0]
        if id_matches:
            candidates = id_matches

    # Step 2 (form_of edges only): prefer candidates that are not
    # themselves form_of entries. An inflection-of edge should land on a
    # lemma; inflected-form glosses ('dative/ablative singular of caros')
    # otherwise beat the true lemma's gloss ('flesh, meat') in step 3's
    # gloss similarity — the la:carnem -> la:caro misresolution (user
    # report 2026-12-30: the edge pointed at the 'caros' dative form
    # instead of the 'flesh' lemma). Scope locked to form_of edges (user
    # decision 2026-12-30); other rels keep the old ordering. When every
    # candidate is itself a form, the tier falls through unchanged.
    if rel == FORM_OF_REL and len(candidates) > 1:
        non_form = [c for c in candidates
                    if not (len(c) > 4 and c[4])]
        if len(non_form) == 1:
            return non_form[0][0]
        if non_form:
            candidates = non_form

    # Step 3: gloss similarity (child gloss + edge gloss vs candidate gloss)
    best_score = 0.0
    best_candidates = []
    for cand in candidates:
        source_id, cand_pos, cand_gloss, _cand_etym_id = cand[:4]
        score = max(
            gloss_similarity(child_gloss, cand_gloss),
            gloss_similarity(edge_gloss or '', cand_gloss),
        )
        if score > best_score:
            best_score = score
            best_candidates = [cand]
        elif score == best_score and score > 0:
            best_candidates.append(cand)
    if best_score > 0 and len(best_candidates) == 1:
        return best_candidates[0][0]
    if best_candidates:
        candidates = best_candidates

    # Step 4: POS match with child
    if child_pos and len(candidates) > 1:
        pos_matches = [c for c in candidates if c[1] == child_pos]
        if len(pos_matches) == 1:
            return pos_matches[0][0]
        if pos_matches:
            candidates = pos_matches

    # Step 5: prefer noun
    if len(candidates) > 1:
        noun_matches = [c for c in candidates if c[1] == 'noun']
        if len(noun_matches) == 1:
            return noun_matches[0][0]
        if noun_matches:
            candidates = noun_matches

    # Step 6: deterministic fallback — first by source_id
    candidates.sort(key=lambda c: c[0])
    return candidates[0][0]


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
            'SELECT line_no, byte_offset FROM entries '
            'WHERE source_id = ?', (source_id,)).fetchone()
    except sqlite3.OperationalError:
        return {'error': 'the database has an old schema; '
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
    """Return the canonical word form as stored in entries, or None."""
    for fallback_lang in lang_fallback_chain(lang):
        for query_word in query_word_variants(fallback_lang, word):
            row = conn.execute(
                'SELECT word FROM entries WHERE lang = ? AND word = ? LIMIT 1',
                (fallback_lang, query_word)).fetchone()
            if row:
                return row['word']
    return None


def find_entry_source_ids(conn, lang, word, etym_id=None):
    """Return source_ids of entries matching (lang, word[, etym_id]).

    Applies the query_word_variants fallback chain, then lang_fallback_chain
    for special lang codes (la-lat -> la). First variant with matches wins.
    Returns [] when no entry matches.
    """
    for fallback_lang in lang_fallback_chain(lang):
        for query_word in query_word_variants(fallback_lang, word):
            sql = ('SELECT source_id FROM entries WHERE lang = ? AND word = ?')
            params = [fallback_lang, query_word]
            if etym_id is not None:
                sql += ' AND etym_id = ?'
                params.append(etym_id)
            sql += ' ORDER BY source_id'
            rows = list(conn.execute(sql, params))
            if rows:
                return [r['source_id'] for r in rows]
    return []


def find_first_entry_source_id(conn, lang, word):
    """Return the source_id of the first entry matching (lang, word) by line_no.

    Applies the query_word_variants fallback chain, then lang_fallback_chain
    for special lang codes (la-lat -> la). First variant with a match wins.
    Returns None when no entry matches.
    """
    for fallback_lang in lang_fallback_chain(lang):
        for query_word in query_word_variants(fallback_lang, word):
            row = conn.execute(
                'SELECT source_id FROM entries WHERE lang = ? AND word = ? '
                'ORDER BY line_no LIMIT 1', (fallback_lang, query_word)).fetchone()
            if row:
                return row['source_id']
    return None


def get_entry_info(conn, source_id):
    """Return {source_id, lang, word, pos, etym_id, gloss} for one entry."""
    row = conn.execute(
        'SELECT source_id, lang, word, pos, etym_id, gloss FROM entries '
        'WHERE source_id = ?', (source_id,)).fetchone()
    if row is None:
        return None
    return dict(row)


def get_entry_display(conn, source_ids):
    """Return {source_id: (lang, word, pos, etym_id, gloss)} for many entries."""
    if not source_ids:
        return {}
    placeholders = ','.join('?' * len(source_ids))
    rows = conn.execute(
        f'SELECT source_id, lang, word, pos, etym_id, gloss FROM entries '
        f'WHERE source_id IN ({placeholders})', list(source_ids)).fetchall()
    return {r['source_id']: (r['lang'], r['word'], r['pos'], r['etym_id'],
                             r['gloss']) for r in rows}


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


def get_parents(conn, source_id):
    """Return [(parent_source_id, rel, gloss), ...] for one entry."""
    rows = list(conn.execute(
        'SELECT parent_source_id, rel, gloss FROM edges '
        'WHERE child_source_id = ? ORDER BY parent_source_id, rel',
        (source_id,)))
    return [(r['parent_source_id'], r['rel'], r['gloss']) for r in rows]


def get_children(conn, source_id):
    """Return [(child_source_id, rel, gloss), ...] for one entry."""
    rows = list(conn.execute(
        'SELECT child_source_id, rel, gloss FROM edges '
        'WHERE parent_source_id = ? ORDER BY child_source_id, rel',
        (source_id,)))
    return [(r['child_source_id'], r['rel'], r['gloss']) for r in rows]


def bfs_ancestry(conn, root_source_ids, max_depth, max_nodes,
                 exclude_rels=frozenset()):
    """BFS upward from one or more root source_ids. Returns (order, edges).

    root_source_ids: a single source_id or a list of source_ids.
    order: [source_id, ...] in BFS discovery order.
    edges: [(parent_source_id, child_source_id, rel), ...] — oriented
    ancestor→descendant, same convention as bfs_descendants, so rendered
    arrows point from ancestor to descendant (user spec 2026-12-31).
    """
    if isinstance(root_source_ids, int):
        root_source_ids = [root_source_ids]
    roots = [sid for sid in root_source_ids
             if get_entry_info(conn, sid) is not None]
    if not roots:
        return [], []
    visited = set(roots)
    order = list(roots)
    queue = deque((sid, 0) for sid in roots)
    edges = []
    seen_edges = set()
    while queue:
        node_id, depth = queue.popleft()
        if depth >= max_depth:
            continue
        for parent_id, rel, _gloss in get_parents(conn, node_id):
            if rel in exclude_rels:
                continue
            if parent_id == node_id:
                continue
            edge = (parent_id, node_id, rel)
            if edge not in seen_edges:
                edges.append(edge)
                seen_edges.add(edge)
            if parent_id not in visited:
                visited.add(parent_id)
                order.append(parent_id)
                queue.append((parent_id, depth + 1))
                if len(visited) > max_nodes:
                    logging.getLogger('ancestry').warning(
                        'node limit %d reached; graph truncated', max_nodes)
                    return order, edges
    return order, edges


def bfs_descendants(conn, root_source_ids, max_depth, max_nodes,
                    exclude_rels=frozenset()):
    """BFS downward from one or more root source_ids. Returns (order, edges).

    root_source_ids: a single source_id or a list of source_ids.
    order: [source_id, ...] in BFS discovery order.
    edges: [(parent_source_id, child_source_id, rel), ...]

    Only rels in DOWNWARD_ALLOWED_RELS are followed going down (user
    spec 2026-12-30: downward edges should be inh/bor/der and similar
    plus ety/etymon — no affix family, no compound, etc). This subsumes
    the earlier form_of always-skip: form_of points from an inflected/
    collective form up to its lemma, so following it downward would
    flood descendant graphs with conjugations and declensions. Upward
    (bfs_ancestry) follows ALL rels, form_of included. Additional rels
    can be excluded via exclude_rels.
    """
    if isinstance(root_source_ids, int):
        root_source_ids = [root_source_ids]
    roots = [sid for sid in root_source_ids
             if get_entry_info(conn, sid) is not None]
    if not roots:
        return [], []
    visited = set(roots)
    order = list(roots)
    queue = deque((sid, 0) for sid in roots)
    edges = []
    seen_edges = set()
    while queue:
        node_id, depth = queue.popleft()
        if depth >= max_depth:
            continue
        for child_id, rel, _gloss in get_children(conn, node_id):
            if rel not in DOWNWARD_ALLOWED_RELS or rel in exclude_rels:
                continue
            if child_id == node_id:
                continue
            edge = (node_id, child_id, rel)
            if edge not in seen_edges:
                edges.append(edge)
                seen_edges.add(edge)
            if child_id not in visited:
                visited.add(child_id)
                order.append(child_id)
                queue.append((child_id, depth + 1))
                if len(visited) > max_nodes:
                    logging.getLogger('ancestry').warning(
                        'node limit %d reached; graph truncated', max_nodes)
                    return order, edges
    return order, edges


def bfs_bidirectional(conn, root_source_id, max_depth, max_nodes,
                      exclude_rels=frozenset()):
    """BFS both upward (ancestry) and downward (descendants) from one root.

    Returns (order, edges) where:
    - order: [source_id, ...] with root first, then ancestors, then
      descendants (deduplicated).
    - edges: [(parent_source_id, child_source_id, rel), ...] — all edges
      oriented parent→child. With rankdir=TB this renders ancestors at
      the top, the root in the middle, and descendants at the bottom.
      The downward half follows only DOWNWARD_ALLOWED_RELS (see
      bfs_descendants); the upward half keeps all rels.
    """
    up_order, up_edges = bfs_ancestry(
        conn, root_source_id, max_depth, max_nodes, exclude_rels)
    down_order, down_edges = bfs_descendants(
        conn, root_source_id, max_depth, max_nodes, exclude_rels)

    seen = set()
    order = []
    for sid in [root_source_id] + up_order + down_order:
        if sid not in seen:
            seen.add(sid)
            order.append(sid)

    edges = []
    seen_edges = set()
    # Both halves come as (parent, child, rel) — ancestor→descendant.
    for parent, child, rel in up_edges + down_edges:
        edge = (parent, child, rel)
        if edge not in seen_edges:
            seen_edges.add(edge)
            edges.append(edge)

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
    """Sanitize a string for use in a Graphviz node ID.

    Keeps only alphanumerics and underscores, collapses runs of
    underscores, and strips leading/trailing underscores.
    """
    s = re.sub(r'[^a-zA-Z0-9_]', '_', str(s))
    s = re.sub(r'_+', '_', s).strip('_')
    return s or 'node'


def format_gloss_for_label(gloss, max_total=50, max_line=25):
    """Format a gloss for a Graphviz node label.

    Truncates to max_total chars (at a word boundary, with ellipsis when
    truncated), then word-wraps into lines of at most max_line chars.
    Returns the text with newline line breaks, or '' when gloss is empty.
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
    return '\n'.join(lines)


def dot_html_escape(value):
    """Escape text for a Graphviz HTML-like label."""
    return (str(value).replace('&', '&amp;')
            .replace('<', '&lt;').replace('>', '&gt;'))


def dot_quote(value):
    """Return a quoted Graphviz string with backslashes and lines escaped."""
    text = str(value).replace('\\', '\\\\').replace('"', '\\"')
    text = text.replace('\r\n', '\\n').replace('\r', '\\n').replace('\n', '\\n')
    return f'"{text}"'


# Graphviz dot discovery (user spec 2027-01-02): PATH first, then well-known
# install locations, so tests, make_lite and the webapp PDF endpoint work even
# when the process was started without Graphviz on PATH (Windows installs to
# Program Files, which Git Bash and service-style launches often miss).
_DOT_FALLBACK_PATHS = (
    r'C:\Program Files\Graphviz\bin\dot.exe',
    r'C:\Program Files (x86)\Graphviz\bin\dot.exe',
    '/usr/bin/dot',
    '/usr/local/bin/dot',
    '/opt/homebrew/bin/dot',
)
_dot_exe = None


def find_dot():
    """Return the Graphviz dot executable path (cached).

    shutil.which('dot') on PATH first, then well-known install locations;
    falls back to bare 'dot' so subprocess raises FileNotFoundError and the
    callers' RuntimeError message fires."""
    global _dot_exe
    if _dot_exe is None:
        import shutil
        found = shutil.which('dot')
        if not found:
            for path in _DOT_FALLBACK_PATHS:
                if os.path.exists(path):
                    found = path
                    break
        _dot_exe = found or 'dot'
    return _dot_exe


def render_dot_svg(dot_source):
    """Render Graphviz DOT to SVG, raising RuntimeError on failure."""
    try:
        result = subprocess.run(
            [find_dot(), '-Tsvg'], input=dot_source, capture_output=True,
            text=True, encoding='utf-8')
    except FileNotFoundError:
        raise RuntimeError(
            "Graphviz 'dot' executable not found; install Graphviz and ensure "
            'it is on PATH or in a well-known install location') from None
    if result.returncode:
        raise RuntimeError('Graphviz dot failed: ' + result.stderr.strip())
    return result.stdout


def render_dot_pdf(dot_source):
    """Render Graphviz DOT to PDF bytes, raising RuntimeError on failure."""
    try:
        result = subprocess.run(
            [find_dot(), '-Tpdf'], input=dot_source.encode('utf-8'),
            capture_output=True)
    except FileNotFoundError:
        raise RuntimeError(
            "Graphviz 'dot' executable not found; install Graphviz and ensure "
            'it is on PATH or in a well-known install location') from None
    if result.returncode:
        raise RuntimeError('Graphviz dot failed: '
                           + result.stderr.decode('utf-8', errors='replace').strip())
    return result.stdout


def fetch_glosses(conn, order):
    """Return {source_id: gloss} for source_ids in order."""
    glosses = {}
    if not order:
        return glosses
    placeholders = ','.join('?' * len(order))
    rows = conn.execute(
        f'SELECT source_id, gloss FROM entries WHERE source_id IN ({placeholders})',
        list(order)).fetchall()
    for r in rows:
        if r['gloss']:
            glosses[r['source_id']] = r['gloss']
    return glosses


def emit_dot(root_source_id, order, edges, langs, conn=None,
             direction='TB', highlight_root=False, node_url_func=None):
    """Render the graph as Graphviz DOT text.

    order: [source_id, ...] in display order.
    edges: [(ancestor_source_id, descendant_source_id, rel), ...] —
    arrows point from ancestor to descendant.
    direction: 'TB', 'BT', 'LR', or 'RL' (default 'TB' puts ancestors on
    top, arrows pointing down to descendants).
    highlight_root: when True, renders the root (trigger) node as a
    yellow-filled box with a thick border; every other node is bare text
    (no border, no background).
    node_url_func: optional callable (source_id, lang, word, pos, etym_id)
    returning the URL attached to each node; defaults to the node's
    English Wiktionary page.
    Looks up (lang, word, pos, etym_id, gloss) from entries for each source_id.
    """
    if direction not in ('BT', 'TB', 'LR', 'RL'):
        raise ValueError(f'unsupported Graphviz rankdir: {direction!r}')
    display = get_entry_display(conn, order) if conn is not None else {}
    idx = {}
    used_ids = set()
    for sid in order:
        info = display.get(sid)
        if info is None:
            continue
        lang, word, pos, etym_id, _gloss = info
        parts = [sanitize_id(word), sanitize_id(lang)]
        if etym_id:
            parts.append(sanitize_id(etym_id))
        if pos:
            parts.append(sanitize_id(pos))
        base = '_'.join(parts)
        node_id = base
        counter = 1
        while node_id in used_ids:
            node_id = f'{base}_{counter}'
            counter += 1
        used_ids.add(node_id)
        idx[sid] = node_id
    word_counts = Counter(
        (display[sid][0], display[sid][1]) for sid in order if sid in display)
    glosses = fetch_glosses(conn, order) if conn is not None else {}
    lines = [
        'digraph ancestry {',
        f'    graph [rankdir={direction}, bgcolor="transparent", pad="0.2", '
        'nodesep="0.35", ranksep="0.5"];',
        '    node [shape=plaintext, fontname="Helvetica", fontcolor="#000000"];',
        '    edge [color="#666666", fontname="Helvetica", fontsize=10, '
        'fontcolor="#333333"];',
    ]
    for sid in order:
        info = display.get(sid)
        if info is None:
            continue
        lang, word, pos, etym_id, _gloss = info
        disp = ('*' if is_recon(lang) else '') + word
        context_parts = [langs.get(lang) or lang]
        if pos:
            context_parts.append(pos)
        if word_counts[(lang, word)] > 1:
            context_parts.append(f'id: {etym_id or "(none)"}')
        context = dot_html_escape(' · '.join(context_parts))
        lemma = dot_html_escape(disp)
        label_parts = [
            f'<FONT POINT-SIZE="10">{context}</FONT>',
            f'<FONT POINT-SIZE="16"><B>{lemma}</B></FONT>',
        ]
        gloss = glosses.get(sid)
        if gloss:
            formatted = dot_html_escape(format_gloss_for_label(gloss))
            formatted = formatted.replace('\n', '<BR/>')
            label_parts.append(
                f'<FONT POINT-SIZE="8"><I>{formatted}</I></FONT>')
        if node_url_func is not None:
            url = node_url_func(sid, lang, word, pos, etym_id)
        else:
            url = wiktionary_url(lang, word, langs)
        label = '<BR/>'.join(label_parts)
        attrs = [
            f'label=<{label}>',
            f'URL={dot_quote(url)}',
        ]
        if highlight_root and sid == root_source_id:
            attrs.extend(('shape=box', 'style="rounded,filled"',
                          'fillcolor="#fff3cd"', 'color="#333333"',
                          'penwidth=3'))
        lines.append(f'    {dot_quote(idx[sid])} [' + ', '.join(attrs) + '];')
    for u, v, rel in edges:
        if u not in idx or v not in idx:
            continue
        label = rel.replace('|', '/')
        lines.append(
            f'    {dot_quote(idx[u])} -> {dot_quote(idx[v])} '
            f'[label={dot_quote(label)}];')
    lines.append('}')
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
    t0 = time.time()

    source_ids = find_entry_source_ids(conn, lang, word)
    if not source_ids:
        raise SystemExit(f'word {word!r} ({lang}) not found in entries table')
    if len(source_ids) > 1:
        log.info('word %r (%s) has %d entries; starting BFS from all',
                 word, lang, len(source_ids))

    poss = [r['pos'] for r in conn.execute(
        'SELECT DISTINCT pos FROM entries WHERE lang = ? AND word = ?',
        (lang, word))]
    log.info('word %r (%s) pos: %s', word, langs.get(lang, lang), ', '.join(poss))

    exclude = frozenset(r.strip() for r in args.exclude_rels.split(',') if r.strip())
    if exclude:
        log.info('excluding relation types: %s', sorted(exclude))
    order, edges = bfs_ancestry(conn, source_ids, args.depth, args.max_nodes,
                                exclude)
    log.info('BFS: %d nodes, %d raw edges (%.2fs)', len(order), len(edges),
             time.time() - t0)
    if not edges:
        log.warning('no etymology edges found for %r (%s)', word, lang)
    if not args.no_reduce and edges:
        edges = transitive_reduction(order, edges)
    dot_source = emit_dot(source_ids[0], order, edges, langs, conn=conn)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            f.write(dot_source + '\n')
        log.info('wrote %s', args.out)
    print(dot_source)
    conn.close()


def cmd_info(args):
    conn = open_db(args.db)
    langs = load_langs(conn)
    lang = resolve_lang(conn, langs, args.lang)
    word, _ = norm_node_word(clean_term(args.word) or args.word.strip())
    query_word = resolve_entry_word(conn, lang, word) or word
    print(f'== {word} ({langs.get(lang, lang)} / {lang}) ==')
    source_ids = find_entry_source_ids(conn, lang, query_word)
    if not source_ids:
        print('(not in entries table)')
        conn.close()
        return
    poss = [r['pos'] for r in conn.execute(
        'SELECT DISTINCT pos FROM entries WHERE lang = ? AND word = ?',
        (lang, query_word))]
    print('pos:', ', '.join(poss) if poss else '(none)')
    print(f'entries: {len(source_ids)}')
    for sid in source_ids[:10]:
        info = get_entry_info(conn, sid)
        if info:
            print(f'  source_id={sid} pos={info["pos"] or "?"} '
                  f'etym_id={info["etym_id"] or "(none)"}')
    # Use first entry for parents/children display
    sid = source_ids[0]
    parents = get_parents(conn, sid)
    print(f'direct parents ({len(parents)}):')
    parent_display = get_entry_display(
        conn, [p[0] for p in parents])
    for parent_id, rel, _gloss in parents:
        info = parent_display.get(parent_id)
        if info:
            pl, pw, _pos, parent_etym_id, _gloss = info
            disp = ('*' if is_recon(pl) else '') + pw
            if parent_etym_id:
                disp += f' [id: {parent_etym_id}]'
            print(f'  - {rel}: {disp} ({langs.get(pl, pl)} / {pl})')
    children = get_children(conn, sid)
    print(f'direct children ({len(children)}, showing up to 50):')
    child_display = get_entry_display(
        conn, [c[0] for c in children[:50]])
    for child_id, rel, _gloss in children[:50]:
        info = child_display.get(child_id)
        if info:
            cl, cw, _pos, _etym_id, _gloss = info
            disp = ('*' if is_recon(cl) else '') + cw
            print(f'  - {rel}: {disp} ({langs.get(cl, cl)} / {cl})')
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
        'ancestry', help='print Graphviz DOT ancestry using valid entries only')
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
    pa.add_argument('--out', help='also write Graphviz DOT text to this file')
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
