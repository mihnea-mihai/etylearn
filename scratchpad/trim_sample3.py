"""Read-only sampler #3: content examples + subfield byte profiling.

For every big top-level field, collects real (truncated) content examples
into logs/field_examples.md and profiles subfield byte shares (senses:
glosses vs examples; forms: form/tags/ipa; etc.) so we can judge what is
"100% sure never used" and price variants like "keep glosses, drop
examples". Results -> logs/trim_sample3_results.json.
"""
import collections
import json
import os
import time

DUMP = 'D:/etylearn/input/data.jsonl'
RESULTS = 'D:/etylearn/logs/trim_sample3_results.json'
EXAMPLES_MD = 'D:/etylearn/logs/field_examples.md'
LOG = 'D:/etylearn/logs/etylearn.log'
WINDOWS = 12
WIN_BYTES = 16 * 1024 * 1024
KEEP = ('word', 'lang', 'lang_code', 'pos', 'etymology_templates')
PROFILE_FIELDS = ('senses', 'forms', 'sounds', 'translations',
                  'head_templates', 'etymology_links', 'inflection_templates',
                  'synonyms', 'derived', 'related', 'descendants', 'categories')
EXAMPLE_FIELDS = ('forms', 'senses', 'head_templates', 'categories', 'sounds',
                  'translations', 'etymology_links', 'etymology_text')
MAX_EXAMPLES = 3
TRUNC = 700


def log(msg):
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(time.strftime('%Y-%m-%d %H:%M:%S') + ' [trim_sample3] ' + msg + '\n')


def ser(v):
    return json.dumps(v, ensure_ascii=False, separators=(',', ':'))


def serlen(v):
    return len(ser(v).encode('utf-8'))


def main():
    size = os.path.getsize(DUMP)
    field_bytes = collections.Counter()
    subfields = {f: collections.Counter() for f in PROFILE_FIELDS}
    examples = {f: [] for f in EXAMPLE_FIELDS}
    total_raw = 0
    total_lines = 0
    kept5 = 0
    kept5_noexp = 0
    glosses_bytes = 0
    examples_bytes = 0
    example_text_bytes = 0
    senses_bytes = 0
    t_start = time.time()
    log('start: %d windows x %dMB' % (WINDOWS, WIN_BYTES // 1048576))
    with open(DUMP, 'rb') as f:
        for i in range(WINDOWS):
            seg = i * size // WINDOWS
            f.seek(seg)
            if seg > 0:
                f.readline()
            end = seg + WIN_BYTES
            while f.tell() < end:
                line = f.readline()
                if not line:
                    break
                if not line.endswith(b'\n') and f.tell() < size:
                    break
                raw = line.rstrip(b'\r\n')
                if not raw:
                    continue
                total_raw += len(raw)
                total_lines += 1
                try:
                    obj = json.loads(raw)
                except Exception:
                    continue
                if not isinstance(obj, dict):
                    continue
                ctx = '%s/%s (%s)' % (obj.get('word'), obj.get('lang_code'),
                                      obj.get('pos'))
                for k, v in obj.items():
                    field_bytes[k] += serlen(v)
                # kept-5 size, with and without template expansion
                kept = {k: obj[k] for k in KEEP if k in obj}
                kept5 += serlen(kept)
                templates = obj.get('etymology_templates') or []
                if templates:
                    noexp = [{kk: t[kk] for kk in ('name', 'args') if kk in t}
                             for t in templates if isinstance(t, dict)]
                    kept5_noexp += serlen({k: obj[k] for k in KEEP[:4]
                                            if k in obj}) + serlen(noexp)
                else:
                    kept5_noexp += serlen(kept)
                # senses internals
                senses = obj.get('senses')
                if isinstance(senses, list):
                    for s in senses:
                        if not isinstance(s, dict):
                            continue
                        senses_bytes += serlen(s)
                        g = s.get('glosses')
                        if g:
                            glosses_bytes += serlen(g)
                        ex = s.get('examples')
                        if ex:
                            examples_bytes += serlen(ex)
                            for e in ex:
                                if isinstance(e, dict):
                                    t = e.get('text')
                                    if t:
                                        example_text_bytes += serlen(t)
                # generic subfield profiling
                for fld in PROFILE_FIELDS:
                    v = obj.get(fld)
                    if v is None:
                        continue
                    c = subfields[fld]
                    if isinstance(v, list):
                        for item in v:
                            if isinstance(item, dict):
                                for k2, v2 in item.items():
                                    c[k2] += serlen(v2)
                            else:
                                c['<scalar>'] += serlen(item)
                    elif isinstance(v, dict):
                        for k2, v2 in v.items():
                            c[k2] += serlen(v2)
                    else:
                        c['<scalar>'] += serlen(v)
                # content examples
                for fld in EXAMPLE_FIELDS:
                    if len(examples[fld]) >= MAX_EXAMPLES:
                        continue
                    v = obj.get(fld)
                    if not v:
                        continue
                    s = ser(v)
                    examples[fld].append((ctx, s[:TRUNC] +
                                          ('...' if len(s) > TRUNC else '')))
    wall = time.time() - t_start
    share = lambda b: b / max(total_raw, 1)  # noqa: E731

    results = {
        'sampled_bytes': total_raw, 'sampled_lines': total_lines,
        'wall_s': wall, 'dump_bytes': size,
        'field_shares': {k: share(v) for k, v in field_bytes.most_common()},
        'subfields': {f: dict(c.most_common(8)) for f, c in subfields.items()},
        'senses_bytes_share': share(senses_bytes),
        'glosses_share': share(glosses_bytes),
        'examples_share': share(examples_bytes),
        'example_text_share': share(example_text_bytes),
        'kept5_share': share(kept5),
        'kept5_noexp_share': share(kept5_noexp),
    }
    gb = lambda s: s * size / 1e9  # noqa: E731
    results['variants_gb'] = {
        'A_kept5': gb(share(kept5)),
        'B_kept5_noexp': gb(share(kept5_noexp)),
        'A_plus_glosses': gb(share(kept5) + share(glosses_bytes)),
        'B_plus_glosses': gb(share(kept5_noexp) + share(glosses_bytes)),
        'A_plus_senses_no_examples': gb(share(kept5) + share(senses_bytes)
                                         - share(examples_bytes)),
        'A_plus_full_senses': gb(share(kept5) + share(senses_bytes)),
    }
    with open(RESULTS, 'w', encoding='utf-8') as f:
        json.dump(results, f, indent=1)

    with open(EXAMPLES_MD, 'w', encoding='utf-8') as f:
        f.write('# Dump field content examples (sampled %s, %d lines)\n\n'
                % (time.strftime('%Y-%m-%d %H:%M'), total_lines))
        f.write('Sampled %.1f MB in %d windows across the whole dump. '
                'Each example truncated to %d chars.\n\n'
                % (total_raw / 1e6, WINDOWS, TRUNC))
        for fld in EXAMPLE_FIELDS:
            f.write('## %s (%.2f%% of dump bytes)\n\n'
                    % (fld, 100 * share(field_bytes.get(fld, 0))))
            for ctx, s in examples[fld]:
                f.write('- **%s**\n\n```json\n%s\n```\n\n' % (ctx, s))
            if not examples[fld]:
                f.write('_none found in sample_\n\n')
        f.write('## Subfield byte profiles (share within the field)\n\n')
        for fld in PROFILE_FIELDS:
            c = subfields[fld]
            tot = sum(c.values()) or 1
            f.write('### %s\n\n' % fld)
            for k, v in c.most_common(8):
                f.write('- `%s`: %.1f%%\n' % (k, 100.0 * v / tot))
            f.write('\n')

    print('sampled %.1f MB / %d lines in %.1fs' % (total_raw / 1e6,
                                                   total_lines, wall))
    print('senses: total %.2f%% | glosses %.2f%% | examples %.2f%% '
          '(of which text %.2f%%) of dump bytes' % (
              100 * share(senses_bytes), 100 * share(glosses_bytes),
              100 * share(examples_bytes), 100 * share(example_text_bytes)))
    print('variants (GB): ' + ', '.join('%s=%.2f' % (k, v) for k, v in
                                        results['variants_gb'].items()))
    print('subfield profiles (top 5 each):')
    for fld in PROFILE_FIELDS:
        c = subfields[fld]
        tot = sum(c.values()) or 1
        top = ', '.join('%s %.0f%%' % (k, 100.0 * v / tot)
                        for k, v in c.most_common(5))
        print('  %-22s %s' % (fld, top))
    log('done: glosses=%.2f%% examples=%.2f%% of dump; variants GB: %s' % (
        100 * share(glosses_bytes), 100 * share(examples_bytes),
        ', '.join('%s=%.2f' % (k, v) for k, v in results['variants_gb'].items())))
    print('examples written to ' + EXAMPLES_MD)
    print('results written to ' + RESULTS)


if __name__ == '__main__':
    main()
