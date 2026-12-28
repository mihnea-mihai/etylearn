"""Full-scale streaming benchmark of build write-path variants.

Streams the dump ONCE PER VARIANT through the real parser, replicating the
etylearn.py build loop with variant BATCH / commit-mode / PRAGMA settings,
timing read/parse/extract/write components and logging 500K-line milestones.
Writes temp DBs under logs/bench_tmp/ (removed after each variant), appends
results incrementally to logs/full_bench_results.json.

Usage:
  python logs/full_bench.py                      # full dump, default variants
  python logs/full_bench.py --dump input/data.lite.jsonl --limit 200 \
      --variants b100k,combo                     # smoke test
"""
import argparse
import json
import os
import sqlite3
import sys
import time

sys.path.insert(0, 'D:/etylearn')
import etylearn  # noqa: E402

LOG = 'D:/etylearn/logs/etylearn.log'
RESULTS = 'D:/etylearn/logs/full_bench_results.json'
TMPDIR = 'D:/etylearn/logs/bench_tmp'
REAL_BUILD_S = 907.5  # 2026-12-28 19:10 full build (11,121,531 lines)
FULL_LINES = 11121531

SCHEMA = '''
    CREATE TABLE langs(code TEXT PRIMARY KEY, name TEXT);
    CREATE TABLE entries(lang TEXT NOT NULL, word TEXT NOT NULL,
                         pos TEXT NOT NULL DEFAULT '',
                         etym_id TEXT NOT NULL DEFAULT '',
                         source_id INTEGER NOT NULL,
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
    CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
'''

COMBO_PRAGMAS = {'journal_mode': 'MEMORY', 'synchronous': 'OFF',
                 'cache_size': '-200000'}
VARIANTS = {
    'base':        dict(batch=20000,  single_tx=False, pragmas={}),
    'b100k':       dict(batch=100000, single_tx=False, pragmas={}),
    'b500k':       dict(batch=500000, single_tx=False, pragmas={}),
    'single_tx':   dict(batch=100000, single_tx=True,  pragmas={}),
    'combo':       dict(batch=100000, single_tx=False, pragmas=COMBO_PRAGMAS),
    'combo_single': dict(batch=100000, single_tx=True, pragmas=COMBO_PRAGMAS),
    'combo500k':   dict(batch=500000, single_tx=False, pragmas=COMBO_PRAGMAS),
    'combo500k_single': dict(batch=500000, single_tx=True, pragmas=COMBO_PRAGMAS),
}
DEFAULT_VARIANTS = ['b100k', 'b500k', 'combo', 'combo_single']


def log(msg):
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(time.strftime('%Y-%m-%d %H:%M:%S') + ' [full_bench] ' + msg + '\n')


def run_variant(name, cfg, dump, limit):
    dbpath = os.path.join(TMPDIR, 'full_%s.db' % name)
    for suffix in ('', '-journal', '-wal', '-shm'):
        p = dbpath + suffix
        if os.path.exists(p):
            os.remove(p)
    conn = sqlite3.connect(dbpath)
    cur = conn.cursor()
    for k, v in cfg['pragmas'].items():
        cur.execute('PRAGMA %s=%s' % (k, v))
        cur.fetchall()
    cur.executescript(SCHEMA)
    conn.commit()

    batch = cfg['batch']
    single_tx = cfg['single_tx']
    langs_batch = {}
    entries_batch = []
    edges_batch = []
    n_lines = n_entries = n_edges = 0
    src = 0
    t_read = t_parse = t_extract = t_write = 0.0
    n_flush = 0
    t_start = time.time()

    def flush():
        nonlocal n_flush, t_write
        t0 = time.perf_counter()
        if langs_batch:
            cur.executemany('INSERT OR IGNORE INTO langs(code, name) '
                            'VALUES (?, ?)', list(langs_batch.items()))
            langs_batch.clear()
        if entries_batch:
            cur.executemany('INSERT OR IGNORE INTO entries(lang, word, pos, '
                            'etym_id, source_id) VALUES (?, ?, ?, ?, ?)',
                            entries_batch)
            entries_batch.clear()
        if edges_batch:
            cur.executemany('INSERT OR IGNORE INTO edges(child_lang, '
                            'child_word, child_id, child_source, parent_lang, '
                            'parent_word, parent_id, rel, gloss) '
                            'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)', edges_batch)
            edges_batch.clear()
        if not single_tx:
            conn.commit()
        t_write += time.perf_counter() - t0
        n_flush += 1

    log('%s: start (batch=%d single_tx=%s pragmas=%s)'
        % (name, batch, single_tx, cfg['pragmas']))
    with open(dump, 'rb') as f:
        for line in f:
            t0 = time.perf_counter()
            raw = line.rstrip(b'\r\n')
            t_read += time.perf_counter() - t0
            if not raw:
                continue
            n_lines += 1
            if limit and n_lines > limit:
                break
            if n_lines % 500000 == 0:
                dt = time.time() - t_start
                msg = ('%s: ... %d lines, %d entries, %d edges, %.1fs '
                       '(%.0f lines/s)' % (name, n_lines, n_entries, n_edges,
                                           dt, n_lines / dt))
                log(msg)
                print(msg, flush=True)
            t0 = time.perf_counter()
            try:
                obj = json.loads(raw)
            except Exception:
                continue
            t_parse += time.perf_counter() - t0
            t0 = time.perf_counter()
            lc = obj.get('lang_code')
            w = obj.get('word')
            if not lc or not w:
                t_extract += time.perf_counter() - t0
                continue
            w_clean = etylearn.clean_term(w)
            if not w_clean:
                t_extract += time.perf_counter() - t0
                continue
            w_clean, _ = etylearn.norm_node_word(w_clean)
            lang_name = obj.get('lang') or ''
            if lc not in langs_batch:
                langs_batch[lc] = lang_name
            pos = obj.get('pos') or ''
            if obj.get('etymology_templates'):
                entry_ids, extracted = etylearn.extract_entry(obj)
            else:
                entry_ids, extracted = [], []
            src += 1
            n_entries += 1
            for eid in etylearn.entry_storage_ids(entry_ids, extracted):
                entries_batch.append((lc, w_clean, pos, eid, src))
            for e in extracted:
                edges_batch.append((e[0], e[1], e[2], src, e[3], e[4], e[5],
                                    e[6], e[7]))
            n_edges += len(extracted)
            t_extract += time.perf_counter() - t0
            if len(entries_batch) >= batch:
                flush()
    flush()
    if single_tx:
        t0 = time.perf_counter()
        conn.commit()
        t_write += time.perf_counter() - t0
    total_s = time.time() - t_start
    counts = (cur.execute('SELECT COUNT(*) FROM entries').fetchone()[0],
              cur.execute('SELECT COUNT(*) FROM edges').fetchone()[0])
    conn.close()
    for suffix in ('', '-journal', '-wal', '-shm'):
        p = dbpath + suffix
        if os.path.exists(p):
            os.remove(p)
    res = {
        'variant': name, 'batch': batch, 'single_tx': single_tx,
        'pragmas': cfg['pragmas'], 'lines': n_lines, 'entries': n_entries,
        'edges': n_edges, 'db_counts': counts, 'flushes': n_flush,
        'total_s': total_s, 't_read_s': t_read, 't_parse_s': t_parse,
        't_extract_s': t_extract, 't_write_s': t_write,
        'lines_s': n_lines / total_s,
    }
    log('%s: done %d lines in %.1fs (%.0f lines/s) write=%.1fs parse=%.1fs '
        'extract=%.1fs read=%.1fs counts=%s'
        % (name, n_lines, total_s, n_lines / total_s, t_write, t_parse,
           t_extract, t_read, counts))
    print('%s: done %d lines in %.1fs (%.0f lines/s) | write %.1fs parse %.1fs '
          'extract %.1fs read %.1fs | counts %s'
          % (name, n_lines, total_s, n_lines / total_s, t_write, t_parse,
             t_extract, t_read, counts), flush=True)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dump', default='D:/etylearn/input/data.jsonl')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--variants', default=','.join(DEFAULT_VARIANTS))
    args = ap.parse_args()
    names = [v.strip() for v in args.variants.split(',') if v.strip()]
    os.makedirs(TMPDIR, exist_ok=True)
    results = {'dump': args.dump, 'limit': args.limit,
               'real_build_s': REAL_BUILD_S, 'full_lines': FULL_LINES,
               'variants': {}}
    if os.path.exists(RESULTS):
        try:
            with open(RESULTS, encoding='utf-8') as f:
                results = json.load(f)
            results['variants'] = results.get('variants', {})
        except Exception:
            pass
    counts_ref = None
    for name in names:
        res = run_variant(name, VARIANTS[name], args.dump, args.limit)
        if counts_ref is None:
            counts_ref = res['db_counts']
        res['counts_match'] = (res['db_counts'] == counts_ref)
        results['variants'][name] = res
        results['counts_ref'] = counts_ref
        with open(RESULTS, 'w', encoding='utf-8') as f:
            json.dump(results, f, indent=1)
    print('')
    print('%-14s %10s %10s %10s %10s %10s' % ('variant', 'total_s',
          'lines/s', 'write_s', 'save_vs_real', 'save_%'))
    for name, r in results['variants'].items():
        save = REAL_BUILD_S - r['total_s']
        print('%-14s %10.1f %10.0f %10.1f %10.1f %9.1f%%'
              % (name, r['total_s'], r['lines_s'], r['t_write_s'], save,
                 100.0 * save / REAL_BUILD_S))
    log('all variants done: %s'
        % ', '.join('%s=%.0fs' % (n, r['total_s'])
                    for n, r in results['variants'].items()))
    print('results written to ' + RESULTS)


if __name__ == '__main__':
    main()
