"""Batch-size / SQLite-pragma benchmark for the etylearn.py build write path.

Collects a representative sample of real build rows (real parser, windows
spread across input/data.jsonl), then replays the EXACT build write path
(same schema, same INSERT OR IGNORE statements, same flush logic) into temp
DBs under different BATCH sizes / commit modes / PRAGMAs. Models full-build
(11,121,531 lines) times and % savings vs the real 907.5s build.

Results -> logs/batch_bench_results.json. Temp DBs removed afterwards.
"""
import json
import os
import shutil
import sqlite3
import sys
import time

sys.path.insert(0, 'D:/etylearn')
import etylearn  # noqa: E402

DUMP = 'D:/etylearn/input/data.jsonl'
RESULTS = 'D:/etylearn/logs/batch_bench_results.json'
LOG = 'D:/etylearn/logs/etylearn.log'
TMPDIR = 'D:/etylearn/logs/bench_tmp'
WINDOWS = 14
WIN_BYTES = 48 * 1024 * 1024
FULL_LINES = 11121531
REAL_BUILD_S = 907.5  # 2026-12-28 19:10 build: 11,121,531 lines in 907.5s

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
    CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
'''
IDX_SQL = ('CREATE INDEX idx_edges_parent ON edges(parent_lang, parent_word, '
           'parent_id)')

# (name, batch, single_transaction, pragmas, defer_index)
VARIANTS = [
    ('base_20k',       20000,  False, {}, False),
    ('b100k',          100000, False, {}, False),
    ('b500k',          500000, False, {}, False),
    ('single_tx',      100000, True,  {}, False),
    ('sync_off',       20000,  False, {'synchronous': 'OFF'}, False),
    ('jmem_sync_off',  20000,  False, {'journal_mode': 'MEMORY',
                                       'synchronous': 'OFF'}, False),
    ('cache200m',      20000,  False, {'cache_size': '-200000'}, False),
    ('idx_after',      20000,  False, {}, True),
    ('combo',          100000, False, {'journal_mode': 'MEMORY',
                                       'synchronous': 'OFF',
                                       'cache_size': '-200000'}, False),
    ('combo_single',   100000, True,  {'journal_mode': 'MEMORY',
                                       'synchronous': 'OFF',
                                       'cache_size': '-200000'}, False),
    ('combo_idx_after', 100000, False, {'journal_mode': 'MEMORY',
                                        'synchronous': 'OFF',
                                        'cache_size': '-200000'}, True),
]


def log(msg):
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(time.strftime('%Y-%m-%d %H:%M:%S') + ' [batch_bench] ' + msg + '\n')


def collect():
    """Replay the build's per-line read/parse/extract logic; keep the rows."""
    size = os.path.getsize(DUMP)
    lines_data = []
    langs = {}
    n_lines = 0
    src = 0
    n_entries = n_edges = 0
    t_read = t_parse = t_extract = 0.0
    with open(DUMP, 'rb') as f:
        for i in range(WINDOWS):
            seg = i * size // WINDOWS
            f.seek(seg)
            if seg > 0:
                f.readline()
            end = seg + WIN_BYTES
            while f.tell() < end:
                t0 = time.perf_counter()
                line = f.readline()
                if not line:
                    break
                if not line.endswith(b'\n') and f.tell() < size:
                    break
                raw = line.rstrip(b'\r\n')
                t_read += time.perf_counter() - t0
                if not raw:
                    continue
                n_lines += 1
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
                if lc not in langs:
                    langs[lc] = lang_name
                pos = obj.get('pos') or ''
                if obj.get('etymology_templates'):
                    entry_ids, extracted = etylearn.extract_entry(obj)
                else:
                    entry_ids, extracted = [], []
                src += 1
                entries = [(lc, w_clean, pos, eid, src)
                           for eid in etylearn.entry_storage_ids(entry_ids,
                                                                 extracted)]
                edges = [(e[0], e[1], e[2], src, e[3], e[4], e[5], e[6], e[7])
                         for e in extracted]
                lines_data.append((entries, edges))
                n_entries += len(entries)
                n_edges += len(edges)
                t_extract += time.perf_counter() - t0
    return (lines_data, langs, n_lines, n_entries, n_edges,
            t_read, t_parse, t_extract)


def replay(dbpath, lines_data, langs, batch, single_tx, pragmas, defer_index):
    for suffix in ('', '-journal', '-wal', '-shm'):
        p = dbpath + suffix
        if os.path.exists(p):
            os.remove(p)
    conn = sqlite3.connect(dbpath)
    cur = conn.cursor()
    for k, v in pragmas.items():
        cur.execute('PRAGMA %s=%s' % (k, v))
        cur.fetchall()
    cur.executescript(SCHEMA)
    conn.commit()
    entries_batch = []
    edges_batch = []
    langs_batch = dict(langs)
    n_flush = 0
    t0 = time.perf_counter()

    def flush():
        nonlocal n_flush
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
        n_flush += 1

    for entries, edges in lines_data:
        entries_batch.extend(entries)
        edges_batch.extend(edges)
        if len(entries_batch) >= batch:
            flush()
    flush()
    if single_tx:
        conn.commit()
    t_idx = 0.0
    if defer_index:
        t1 = time.perf_counter()
        cur.execute(IDX_SQL)
        conn.commit()
        t_idx = time.perf_counter() - t1
    dt = time.perf_counter() - t0
    counts = (cur.execute('SELECT COUNT(*) FROM entries').fetchone()[0],
              cur.execute('SELECT COUNT(*) FROM edges').fetchone()[0])
    conn.close()
    return dt, t_idx, n_flush, counts


def deep_size(o):
    s = sys.getsizeof(o)
    if isinstance(o, (tuple, list)):
        for x in o:
            s += deep_size(x)
    return s


def batch_ram(lines_data, batch):
    eb = []
    gb = []
    for entries, edges in lines_data:
        eb.extend(entries)
        gb.extend(edges)
        if len(eb) >= batch:
            return deep_size(eb) + deep_size(gb), len(eb), len(gb)
    return deep_size(eb) + deep_size(gb), len(eb), len(gb)


def main():
    os.makedirs(TMPDIR, exist_ok=True)
    log('collecting sample: %d windows x %dMB' % (WINDOWS, WIN_BYTES // 1048576))
    t0 = time.time()
    (lines_data, langs, n_lines, n_entries, n_edges,
     t_read, t_parse, t_extract) = collect()
    collect_s = time.time() - t0
    log('collected %d lines, %d entries, %d edges in %.1fs'
        % (n_lines, n_entries, n_edges, collect_s))
    print('collected %d lines / %d entries / %d edges in %.1fs'
          % (n_lines, n_entries, n_edges, collect_s))

    ram = {}
    for b in (20000, 100000, 500000):
        size, ne, ng = batch_ram(lines_data, b)
        ram[b] = {'bytes': size, 'entries': ne, 'edges': ng}
        print('batch %d: ~%.0f MB RAM (%d entries + %d edges in flight)'
              % (b, size / 1e6, ne, ng))

    results = {'sample': {'lines': n_lines, 'entries': n_entries,
                          'edges': n_edges, 'collect_s': collect_s,
                          't_read_s': t_read, 't_parse_s': t_parse,
                          't_extract_s': t_extract},
               'batch_ram': ram, 'variants': {}}
    counts_ref = None
    for name, batch, single_tx, pragmas, defer_index in VARIANTS:
        dbpath = os.path.join(TMPDIR, name + '.db')
        dt, t_idx, n_flush, counts = replay(dbpath, lines_data, langs, batch,
                                            single_tx, pragmas, defer_index)
        if counts_ref is None:
            counts_ref = counts
        ok = (counts == counts_ref)
        results['variants'][name] = {
            'batch': batch, 'single_tx': single_tx, 'pragmas': pragmas,
            'defer_index': defer_index, 'write_s': dt, 'index_s': t_idx,
            'flushes': n_flush, 'counts': counts, 'counts_match': ok,
        }
        print('%-16s write %6.2fs (idx %.2fs) flushes %4d counts %s %s'
              % (name, dt, t_idx, n_flush, counts,
                 'OK' if ok else 'MISMATCH!'))
        log('%s: write %.2fs idx %.2fs flushes %d counts %s'
            % (name, dt, t_idx, n_flush, counts))

    # model full build
    k = FULL_LINES / n_lines
    read_us = t_read / n_lines * 1e6
    parse_us = t_parse / n_lines * 1e6
    extract_us = t_extract / n_lines * 1e6
    base = results['variants']['base_20k']
    base_write_us = base['write_s'] / n_lines * 1e6
    base_total_us = read_us + parse_us + extract_us + base_write_us
    base_full_s = base_total_us * FULL_LINES / 1e6
    print('')
    print('per-line us: read %.1f parse %.1f extract %.1f write(base) %.1f '
          '-> modeled baseline full build %.0fs (real: %.0fs)'
          % (read_us, parse_us, extract_us, base_write_us, base_full_s,
             REAL_BUILD_S))
    print('')
    print('%-16s %10s %12s %10s %12s' % ('variant', 'write_s', 'full_build_s',
                                         'save_s', 'save_%_total'))
    model = {}
    for name, v in results['variants'].items():
        write_us = (v['write_s']) / n_lines * 1e6
        total_us = read_us + parse_us + extract_us + write_us
        full_s = total_us * FULL_LINES / 1e6
        save_s = base_full_s - full_s
        pct = 100.0 * save_s / base_full_s
        pct_real = 100.0 * save_s / REAL_BUILD_S
        model[name] = {'full_build_s': full_s, 'save_s': save_s,
                       'save_pct_modeled': pct, 'save_pct_real': pct_real}
        print('%-16s %10.2f %12.0f %10.0f %11.1f%% (vs real %.1f%%)'
              % (name, v['write_s'], full_s, save_s, pct, pct_real))
    results['model'] = {
        'full_lines': FULL_LINES, 'real_build_s': REAL_BUILD_S,
        'read_us': read_us, 'parse_us': parse_us, 'extract_us': extract_us,
        'base_write_us': base_write_us, 'base_full_s': base_full_s,
        'per_variant': model,
        'caveat': ('write time scales superlinearly with DB size (B-tree '
                   'depth, cache pressure); sample DB is much smaller than '
                   'the full 534MB, so absolute full-build write times are '
                   'underestimated and cache_size benefits likely too; '
                   'ranking should hold'),
    }
    with open(RESULTS, 'w', encoding='utf-8') as f:
        json.dump(results, f, indent=1)
    shutil.rmtree(TMPDIR, ignore_errors=True)
    log('done: modeled baseline %.0fs vs real %.0fs; best variant %s' % (
        base_full_s, REAL_BUILD_S,
        min(model.items(), key=lambda kv: kv[1]['full_build_s'])[0]))
    print('results written to ' + RESULTS)


if __name__ == '__main__':
    main()
