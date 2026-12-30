#!/usr/bin/env python3
"""Survey etymology_links in the full dump to size the m-template/link fallback.

Streams input/data.jsonl with a byte-substring prefilter; parses only lines
carrying "etymology_links". Collects:
- counts: lines with links; of those, no etymology_templates & no form_of
  (ossum-like, currently skipped by the pass-2 guard), with templates, etc.
- template-name histogram (does 'm' ever appear in etymology_templates?)
- link-target shape histogram + lang-name histograms (parser design)
- display-text leading-'*' frequency (asterisk stripping need)
- samples of ossum-like entries
Writes scratchpad/survey_etym_links_result.json; logs to logs/etylearn.log.
"""
import json
import os
import time
from collections import Counter

DUMP = os.path.join('input', 'data.jsonl')
OUT = os.path.join('scratchpad', 'survey_etym_links_result.json')
PREFILTER = b'"etymology_links"'


def log(msg):
    line = time.strftime('%Y-%m-%d %H:%M:%S') + ' [survey_etym_links] ' + msg
    print(line, flush=True)
    try:
        with open(os.path.join('logs', 'etylearn.log'), 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass


def has_form_of(obj):
    if obj.get('form_of'):
        return True
    for s in obj.get('senses') or []:
        if isinstance(s, dict) and s.get('form_of'):
            return True
    return False


def main():
    t0 = time.time()
    n_lines = n_prefilter = n_links = 0
    n_ossum_like = n_with_templates = n_no_tpl_with_formof = 0
    tpl_names = Counter()
    m_tpl_occurrences = 0
    shape = Counter()
    hash_langs = Counter()
    recon_langs = Counter()
    star_display = 0
    total_links = 0
    malformed = 0
    ossum_samples = []
    shape_examples = {}
    with open(DUMP, 'rb') as f:
        for line in f:
            n_lines += 1
            if PREFILTER not in line:
                continue
            n_prefilter += 1
            try:
                obj = json.loads(line)
            except Exception:
                continue
            links = obj.get('etymology_links')
            if not links:
                continue
            n_links += 1
            templates = obj.get('etymology_templates') or []
            fo = has_form_of(obj)
            if templates:
                n_with_templates += 1
            elif fo:
                n_no_tpl_with_formof += 1
            else:
                n_ossum_like += 1
                if len(ossum_samples) < 25:
                    ossum_samples.append({
                        'word': obj.get('word'), 'lang': obj.get('lang_code'),
                        'pos': obj.get('pos'),
                        'text': (obj.get('etymology_text') or '')[:120],
                        'links': [list(p) for p in links[:6]
                                  if isinstance(p, (list, tuple))],
                    })
            for t in templates:
                if isinstance(t, dict):
                    nm = (t.get('name') or '').lower().rstrip('+')
                    tpl_names[nm] += 1
                    if nm in ('m', 'mention', 'mentions'):
                        m_tpl_occurrences += 1
            for pair in links:
                if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                    malformed += 1
                    continue
                disp, target = pair[0], pair[1]
                total_links += 1
                if isinstance(disp, str) and disp.startswith('*'):
                    star_display += 1
                if not isinstance(target, str):
                    shape['nonstr-target'] += 1
                    continue
                if target.startswith('Reconstruction:'):
                    shape['reconstruction'] += 1
                    rest = target[len('Reconstruction:'):]
                    lang_name, _, _word = rest.partition('/')
                    recon_langs[lang_name] += 1
                    key = 'reconstruction'
                elif '#' in target:
                    shape['word#Lang'] += 1
                    _word, _, lang_name = target.rpartition('#')
                    hash_langs[lang_name] += 1
                    key = 'word#Lang'
                elif ':' in target:
                    shape['other:colon'] += 1
                    key = 'other:colon'
                else:
                    shape['bare'] += 1
                    key = 'bare'
                if key not in shape_examples:
                    shape_examples[key] = [disp, target]
            if n_prefilter % 500000 == 0:
                log('... %d lines scanned, %d prefilter hits, %d with links, %.0fs'
                    % (n_lines, n_prefilter, n_links, time.time() - t0))
    result = {
        'lines_scanned': n_lines,
        'prefilter_hits': n_prefilter,
        'lines_with_links': n_links,
        'of_those_with_templates': n_with_templates,
        'of_those_no_templates_with_formof': n_no_tpl_with_formof,
        'of_those_ossum_like_no_templates_no_formof': n_ossum_like,
        'total_links': total_links,
        'malformed_link_items': malformed,
        'display_with_leading_star': star_display,
        'm_template_occurrences_in_etymology_templates': m_tpl_occurrences,
        'template_name_histogram_top40': tpl_names.most_common(40),
        'link_target_shapes': shape.most_common(),
        'hash_lang_names_top30': hash_langs.most_common(30),
        'reconstruction_lang_names_top30': recon_langs.most_common(30),
        'shape_examples': shape_examples,
        'ossum_like_samples': ossum_samples,
        'elapsed_s': round(time.time() - t0, 1),
    }
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    log('survey done: %d lines with links (%d ossum-like), %d total links, %.0fs -> %s'
        % (n_links, n_ossum_like, total_links, time.time() - t0, OUT))


main()
