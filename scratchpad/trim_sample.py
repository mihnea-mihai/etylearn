"""Read-only sampler: measure per-field byte sizes in input/data.jsonl.

Estimates how much a field-trimmed FULL dump (all lines kept, only the
fields `etylearn.py build` consumes) would shrink the dump and speed up
rebuilds. Samples windows spread across the whole file so no full scan is
needed. Writes logs/trim_sample_results.json + appends to logs/etylearn.log.
"""
import collections
import json
import os
import time

DUMP = 'D:/etylearn/input/data.jsonl'
RESULTS = 'D:/etylearn/logs/trim_sample_results.json'
LOG = 'D:/etylearn/logs/etylearn.log'
WINDOWS = 16
WIN_BYTES = 20 * 1024 * 1024
KEEP = ('word', 'lang', 'lang_code', 'pos', 'etymology_templates')
TOTAL_LINES_REF = 11121531  # line count from the 2026-12-28 16:20 full build


def log(msg):
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(time.strftime('%Y-%m-%d %H:%M:%S') + ' [trim_sample] ' + msg + '\n')


def main():
    size = os.path.getsize(DUMP)
    field_bytes = collections.Counter()
    field_lines = collections.Counter()
    total_raw = 0
    total_lines = 0
    bad = 0
    kept_bytes = 0
    full_parse_s = 0.0
    trim_parse_s = 0.0
    ety_lines = 0
    ety_raw = 0
    noety_lines = 0
    noety_raw = 0
    noety_kept = 0
    max_line = 0
    t_start = time.time()
    log('start: %d windows x %dMB of %s (%.2f GB)'
        % (WINDOWS, WIN_BYTES // 1048576, DUMP, size / 1e9))
    with open(DUMP, 'rb') as f:
        for i in range(WINDOWS):
            seg = i * size // WINDOWS
            f.seek(seg)
            if seg > 0:
                f.readline()  # drop partial first line of the window
            end = seg + WIN_BYTES
            while f.tell() < end:
                line = f.readline()
                if not line:
                    break
                if not line.endswith(b'\n') and f.tell() < size:
                    break  # partial last line of the window
                raw = line.rstrip(b'\r\n')
                if not raw:
                    continue
                total_raw += len(raw)
                total_lines += 1
                if len(raw) > max_line:
                    max_line = len(raw)
                t0 = time.perf_counter()
                try:
                    obj = json.loads(raw)
                except Exception:
                    bad += 1
                    continue
                full_parse_s += time.perf_counter() - t0
                if not isinstance(obj, dict):
                    continue
                trimmed = {k: obj[k] for k in KEEP if k in obj}
                trim_raw = json.dumps(trimmed, ensure_ascii=False,
                                      separators=(',', ':')).encode('utf-8')
                t1 = time.perf_counter()
                json.loads(trim_raw)
                trim_parse_s += time.perf_counter() - t1
                kept_bytes += len(trim_raw)
                if obj.get('etymology_templates'):
                    ety_lines += 1
                    ety_raw += len(raw)
                else:
                    noety_lines += 1
                    noety_raw += len(raw)
                    noety_kept += len(trim_raw)
                for k, v in obj.items():
                    try:
                        b = len(json.dumps(v, ensure_ascii=False,
                                           separators=(',', ':')).encode('utf-8'))
                    except Exception:
                        b = 0
                    field_bytes[k] += b
                    field_lines[k] += 1
    wall = time.time() - t_start

    avg_line = total_raw / max(total_lines, 1)
    full_us = full_parse_s / max(total_lines, 1) * 1e6
    trim_us = trim_parse_s / max(total_lines, 1) * 1e6
    kept_share = kept_bytes / max(total_raw, 1)

    fields = []
    for k, b in field_bytes.most_common():
        fields.append({
            'field': k,
            'bytes': b,
            'share': b / max(total_raw, 1),
            'lines_present': field_lines[k],
            'presence': field_lines[k] / max(total_lines, 1),
            'avg_bytes_when_present': b / max(field_lines[k], 1),
        })

    # build-time model: current pace P lines/s -> per-line total budget;
    # non-parse part stays, parse part scales with trimmed line size.
    models = []
    for pace in (14500, 11000):
        total_us = 1e6 / pace
        nonparse_us = max(total_us - full_us, 1.0)
        new_us = nonparse_us + trim_us
        models.append({
            'ref_pace_lines_s': pace,
            'old_build_min': TOTAL_LINES_REF / pace / 60,
            'full_parse_us_per_line': full_us,
            'trim_parse_us_per_line': trim_us,
            'nonparse_us_per_line': nonparse_us,
            'new_us_per_line': new_us,
            'new_pace_lines_s': 1e6 / new_us,
            'new_build_min': TOTAL_LINES_REF * new_us / 1e6 / 60,
            'speedup': total_us / new_us,
        })

    results = {
        'dump': DUMP,
        'dump_bytes': size,
        'windows': WINDOWS,
        'win_bytes': WIN_BYTES,
        'sampled_bytes': total_raw,
        'sampled_lines': total_lines,
        'bad_lines': bad,
        'wall_s': wall,
        'avg_line_bytes': avg_line,
        'max_line_bytes': max_line,
        'extrapolated_lines': size / avg_line,
        'kept_fields': list(KEEP),
        'kept_bytes': kept_bytes,
        'kept_share': kept_share,
        'trimmed_dump_gb': kept_share * size / 1e9,
        'full_parse_us_per_line': full_us,
        'trim_parse_us_per_line': trim_us,
        'ety_lines': ety_lines,
        'ety_line_share': ety_lines / max(total_lines, 1),
        'ety_raw_share': ety_raw / max(total_raw, 1),
        'noety_lines': noety_lines,
        'noety_line_share': noety_lines / max(total_lines, 1),
        'noety_raw_share': noety_raw / max(total_raw, 1),
        'noety_kept_bytes': noety_kept,
        'fields': fields,
        'build_models': models,
    }
    with open(RESULTS, 'w', encoding='utf-8') as f:
        json.dump(results, f, indent=1)

    print('sampled %.1f MB in %d lines (%.1fs wall, %d bad)' % (
        total_raw / 1e6, total_lines, wall, bad))
    print('avg line %.0f B, max line %.1f MB, extrapolated lines %.1fM' % (
        avg_line, max_line / 1e6, size / avg_line / 1e6))
    print('kept-fields share: %.2f%% -> trimmed dump ~%.2f GB (from %.2f GB)' % (
        kept_share * 100, kept_share * size / 1e9, size / 1e9))
    print('lines with etymology_templates: %.1f%% of lines, %.1f%% of bytes' % (
        100.0 * ety_lines / total_lines, 100.0 * ety_raw / total_raw))
    print('lines WITHOUT etymology_templates: %.1f%% of lines, %.1f%% of bytes '
          '(kept size only %.1f%% of their raw bytes)' % (
              100.0 * noety_lines / total_lines, 100.0 * noety_raw / total_raw,
              100.0 * noety_kept / max(noety_raw, 1)))
    print('parse us/line: full %.1f vs trimmed %.1f (ratio %.2fx)' % (
        full_us, trim_us, full_us / max(trim_us, 0.001)))
    print('')
    print('%-28s %8s %8s %10s' % ('field', 'share%', 'present%', 'avgB/line'))
    for fd in fields[:25]:
        print('%-28s %8.2f %8.1f %10.0f' % (
            fd['field'], fd['share'] * 100, fd['presence'] * 100,
            fd['avg_bytes_when_present']))
    print('')
    for m in models:
        print('model @%d lines/s: build %.1f min -> %.1f min (%.2fx faster, '
              'new pace %.0f lines/s)' % (
                  m['ref_pace_lines_s'], m['old_build_min'], m['new_build_min'],
                  m['speedup'], m['new_pace_lines_s']))
    log('done: sampled %.1f MB/%d lines; kept share %.2f%% -> trimmed dump '
        '~%.2f GB; parse %.1f->%.1f us/line; models: %s' % (
            total_raw / 1e6, total_lines, kept_share * 100,
            kept_share * size / 1e9, full_us, trim_us,
            '; '.join('%.1f->%.1f min' % (m['old_build_min'], m['new_build_min'])
                      for m in models)))
    print('results written to ' + RESULTS)


if __name__ == '__main__':
    main()
