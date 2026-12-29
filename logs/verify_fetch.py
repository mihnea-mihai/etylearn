"""Verify fetch_dump_line() against an independent full scan of the dump.

Samples entry_source rows, fetches each line via the stored byte offset,
then scans the dump once recording the raw text at the sampled line
numbers; fetched text must be byte-identical. Also reports the max dump
line length (webapp display-cap sizing). Usage: python logs/verify_fetch.py [N]
"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import etylearn

DB = os.path.join('input', 'etym.db')


def main():
    n_samples = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    conn = etylearn.open_db(DB)
    total = conn.execute('SELECT COUNT(*) FROM entry_source').fetchone()[0]
    rng = random.Random(20261229)
    ids = sorted(rng.sample(range(1, total + 1), min(n_samples, total)))
    ids += [1, total]
    rows = {r['source_id']: r for r in conn.execute(
        'SELECT source_id, line_no FROM entry_source WHERE source_id IN (%s)'
        % ','.join('?' * len(ids)), ids)}
    fetched = {}
    for sid in ids:
        res = etylearn.fetch_dump_line(conn, sid)
        assert 'error' not in res, (sid, res)
        fetched[sid] = res
    meta = {r['key']: r['value'] for r in conn.execute(
        'SELECT key, value FROM meta')}
    dump_path = meta['dump_path']
    wanted = {rows[sid]['line_no']: sid for sid in ids}
    seen = {}
    max_len = 0
    n = 0
    with open(dump_path, 'rb') as f:
        for raw in f:
            n += 1
            if len(raw) > max_len:
                max_len = len(raw)
            sid = wanted.get(n)
            if sid is not None:
                seen[sid] = raw.rstrip(b'\r\n')
    conn.close()
    bad = 0
    for sid in ids:
        if fetched[sid]['text'].encode('utf-8') != seen.get(sid):
            bad += 1
            print('MISMATCH source_id', sid)
    print('sampled %d entries over %d dump lines; mismatches: %d'
          % (len(ids), n, bad))
    print('max dump line length: %d bytes' % max_len)
    print('dump: %s (meta size %s, actual %d)'
          % (dump_path, meta.get('dump_size'), os.path.getsize(dump_path)))
    sys.exit(1 if bad else 0)


main()
