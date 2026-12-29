#!/usr/bin/env python3
"""unzip_dump.py - unzip step: decompress the raw kaikki.org dump.

Streams input/raw-wiktextract-data.jsonl.gz to input/data.jsonl, the full
Wiktextract dump that make_pruned.py then prunes. The .gz itself is
downloaded manually from https://kaikki.org (background:
logs/wiktextract_README.md); this script only decompresses it.

Decompression is streamed in chunks, so memory stays flat for the ~26 GiB
output. The output is written to a temporary file next to --out and renamed
into place when the run finishes, so an interrupted run never leaves a
partial data.jsonl behind. Refuses to overwrite an existing --out unless
--force is passed, and refuses --in == --out.

Usage:
    python unzip_dump.py [--in input/raw-wiktextract-data.jsonl.gz]
                         [--out input/data.jsonl] [--force]

Logs to logs/etylearn.log per project convention (via logsetup.py).
"""
import argparse
import gzip
import logging
import os
import sys
import time

import logsetup

DEFAULT_IN = os.path.join('input', 'raw-wiktextract-data.jsonl.gz')
DEFAULT_OUT = os.path.join('input', 'data.jsonl')
CHUNK = 8 * 1024 * 1024
REPORT_EVERY = 1 << 30  # log progress every GiB written


def unzip(src_path, out_path, log):
    """Stream src_path (.gz) to out_path via a temp file; return (bytes, s)."""
    out_dir = os.path.dirname(os.path.abspath(out_path))
    tmp_path = os.path.join(
        out_dir, '.%s.tmp-%d' % (os.path.basename(out_path), os.getpid()))
    written = 0
    next_report = REPORT_EVERY
    t0 = time.time()
    try:
        with gzip.open(src_path, 'rb') as fin, \
                open(tmp_path, 'wb') as fout:
            while True:
                chunk = fin.read(CHUNK)
                if not chunk:
                    break
                fout.write(chunk)
                written += len(chunk)
                if written >= next_report:
                    log.info('... %.1f GiB written', written / (1 << 30))
                    next_report += REPORT_EVERY
        os.replace(tmp_path, out_path)
    except BaseException:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise
    return written, time.time() - t0


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--in', dest='src', default=DEFAULT_IN,
                    help='gzipped input dump (default: %(default)s)')
    ap.add_argument('--out', default=DEFAULT_OUT,
                    help='decompressed output dump (default: %(default)s)')
    ap.add_argument('--force', action='store_true',
                    help='overwrite --out if it already exists')
    args = ap.parse_args()

    for stream in (sys.stdout, sys.stderr):  # log lines may contain non-ASCII
        try:
            stream.reconfigure(encoding='utf-8')
        except Exception:
            pass
    logsetup.setup_logging()
    log = logging.getLogger('unzip_dump')

    if os.path.abspath(args.src) == os.path.abspath(args.out):
        ap.error('--out must not overwrite --in')
    if not os.path.exists(args.src):
        ap.error('%s not found; download it from https://kaikki.org first'
                 % args.src)
    if os.path.exists(args.out) and not args.force:
        ap.error('%s exists; pass --force to overwrite it' % args.out)

    log.info('unzipping %s -> %s', args.src, args.out)
    written, dt = unzip(args.src, args.out, log)
    gib = written / (1 << 30)
    print('wrote    : %s (%.2f GiB) in %.1fs (%.0f MiB/s)'
          % (args.out, gib, dt, written / (1024 * 1024) / dt if dt else 0))
    log.info('done: %.2f GiB in %.1fs', gib, dt)


if __name__ == '__main__':
    main()
