"""Read-only sampler #2: breakdown of etymology_templates internals.

Measures, on windows spread across input/data.jsonl:
- bytes of template 'expansion' vs 'name'+'args' (expansion is never read
  by etylearn.py / webapp.py / make_lite.py)
- bytes of templates whose name is NOT in the parser's known sets
  (SHAPE_A_SINGLE / SHAPE_A_MULTI / SHAPE_B / ETY_TEMPLATES)
Refines the trimmed-dump size estimate from trim_sample.py.
"""
import json
import os
import sys
import time

sys.path.insert(0, 'D:/etylearn')
import etylearn  # noqa: E402  (import-safe: main guard at line 849)

DUMP = 'D:/etylearn/input/data.jsonl'
RESULTS = 'D:/etylearn/logs/trim_sample2_results.json'
LOG = 'D:/etylearn/logs/etylearn.log'
WINDOWS = 8
WIN_BYTES = 12 * 1024 * 1024

KNOWN = (set(etylearn.SHAPE_A_SINGLE) | set(etylearn.SHAPE_A_MULTI)
         | set(etylearn.SHAPE_B) | set(etylearn.ETY_TEMPLATES))


def log(msg):
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(time.strftime('%Y-%m-%d %H:%M:%S') + ' [trim_sample2] ' + msg + '\n')


def serlen(v):
    return len(json.dumps(v, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))


def main():
    size = os.path.getsize(DUMP)
    tot_lines = 0
    ety_lines = 0
    tpl_count = 0
    tpl_bytes = 0        # whole template objects
    exp_bytes = 0        # 'expansion' values
    nameargs_bytes = 0   # 'name'+'args' only
    other_bytes = 0      # any other template keys
    known_na_bytes = 0   # name+args of known-name templates
    unknown_na_bytes = 0  # name+args of unknown-name templates
    unknown_names = {}
    raw_total = 0
    kept5 = 0            # 5 keep fields, templates whole
    kept5_noexp = 0      # 5 keep fields, templates without expansion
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
                raw_total += len(raw)
                tot_lines += 1
                try:
                    obj = json.loads(raw)
                except Exception:
                    continue
                if not isinstance(obj, dict):
                    continue
                templates = obj.get('etymology_templates') or []
                kept = {k: obj[k] for k in ('word', 'lang', 'lang_code', 'pos')
                        if k in obj}
                kept5 += serlen(kept)
                if templates:
                    ety_lines += 1
                    kept5 += serlen(templates)
                    noexp = []
                    for t in templates:
                        if not isinstance(t, dict):
                            continue
                        tpl_count += 1
                        tb = serlen(t)
                        tpl_bytes += tb
                        eb = serlen(t.get('expansion')) if 'expansion' in t else 0
                        exp_bytes += eb
                        na = {k: t[k] for k in ('name', 'args') if k in t}
                        nab = serlen(na)
                        nameargs_bytes += nab
                        other_bytes += max(tb - eb - nab, 0)
                        noexp.append(na)
                        name = (t.get('name') or '').lower().rstrip('+').strip()
                        if name in KNOWN:
                            known_na_bytes += nab
                        else:
                            unknown_na_bytes += nab
                            unknown_names[name] = unknown_names.get(name, 0) + 1
                    kept5_noexp += serlen(kept) + serlen(noexp)
                else:
                    kept5_noexp += serlen(kept)
    wall = time.time() - t_start
    results = {
        'sampled_bytes': raw_total,
        'sampled_lines': tot_lines,
        'ety_lines': ety_lines,
        'wall_s': wall,
        'template_count': tpl_count,
        'template_bytes': tpl_bytes,
        'expansion_bytes': exp_bytes,
        'expansion_share_of_templates': exp_bytes / max(tpl_bytes, 1),
        'nameargs_bytes': nameargs_bytes,
        'other_key_bytes': other_bytes,
        'known_nameargs_bytes': known_na_bytes,
        'unknown_nameargs_bytes': unknown_na_bytes,
        'unknown_share_of_nameargs': unknown_na_bytes / max(nameargs_bytes, 1),
        'top_unknown_names': sorted(unknown_names.items(),
                                    key=lambda kv: -kv[1])[:15],
        'kept5_share': kept5 / max(raw_total, 1),
        'kept5_noexp_share': kept5_noexp / max(raw_total, 1),
        'trimmed_gb_kept5': kept5 / max(raw_total, 1) * size / 1e9,
        'trimmed_gb_kept5_noexp': kept5_noexp / max(raw_total, 1) * size / 1e9,
    }
    with open(RESULTS, 'w', encoding='utf-8') as f:
        json.dump(results, f, indent=1)
    print('sampled %.1f MB / %d lines (%d with templates, %d templates) in %.1fs'
          % (raw_total / 1e6, tot_lines, ety_lines, tpl_count, wall))
    print('template bytes: %.1f MB total' % (tpl_bytes / 1e6))
    print('  expansion:      %.1f%% of template bytes' % (100.0 * exp_bytes / tpl_bytes))
    print('  name+args:      %.1f%%' % (100.0 * nameargs_bytes / tpl_bytes))
    print('  other keys:     %.1f%%' % (100.0 * other_bytes / tpl_bytes))
    print('  unknown-name templates: %.1f%% of name+args bytes' % (
        100.0 * unknown_na_bytes / max(nameargs_bytes, 1)))
    print('  top unknown names: %s' % (results['top_unknown_names'][:10],))
    print('kept-5-fields share: %.2f%% -> %.2f GB' % (
        100.0 * kept5 / raw_total, results['trimmed_gb_kept5']))
    print('kept-5-fields minus expansion: %.2f%% -> %.2f GB' % (
        100.0 * kept5_noexp / raw_total, results['trimmed_gb_kept5_noexp']))
    log('done: expansion=%.1f%% of template bytes; unknown-name=%.1f%% of '
        'name+args; kept5=%.2f%% (%.2f GB), kept5-noexp=%.2f%% (%.2f GB)' % (
            100.0 * exp_bytes / tpl_bytes,
            100.0 * unknown_na_bytes / max(nameargs_bytes, 1),
            100.0 * kept5 / raw_total, results['trimmed_gb_kept5'],
            100.0 * kept5_noexp / raw_total, results['trimmed_gb_kept5_noexp']))
    print('results written to ' + RESULTS)


if __name__ == '__main__':
    main()
