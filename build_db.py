#!/usr/bin/env python3
"""build_db.py - build step entry point: dump -> SQLite graph index.

Thin wrapper over etylearn.cmd_build, equivalent to `python etylearn.py
build` (which remains available). Streams the pruned dump
(input/data.pruned.jsonl by default) once and builds input/etym.db.

A full build (no --limit) also regenerates the lite dump, lite DB, and
examples via make_lite.sync_lite, unless --no-sync-lite is passed; limited
runs are dry-runs for the sync. Run make_pruned.py first if
input/data.pruned.jsonl is missing (cloud sessions: --dump
input/data.lite.jsonl).

Usage:
    python build_db.py [--dump input/data.pruned.jsonl] [--db input/etym.db]
                       [--limit N] [--no-sync-lite]

Logs to logs/etylearn.log per project convention (via logsetup.py).
"""
import argparse
import sys

import etylearn
import logsetup


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dump', default=etylearn.DEFAULT_DUMP)
    ap.add_argument('--db', default=etylearn.DEFAULT_DB)
    ap.add_argument('--limit', type=int, default=0,
                    help='stop after N lines (for testing; disables lite sync)')
    ap.add_argument('--no-sync-lite', dest='sync_lite', action='store_false',
                    default=True,
                    help='do not regenerate the lite dump, lite DB, and '
                         'examples after a full build')
    ap.add_argument('--drop-secondary-affix', action='store_true', default=False,
                    help='pilot: skip affix-family template edges once an '
                         'earlier affix-family template of the same entry '
                         'stored an edge (see etylearn.py build --help)')
    args = ap.parse_args()

    for stream in (sys.stdout, sys.stderr):  # log lines may contain non-ASCII
        try:
            stream.reconfigure(encoding='utf-8')
        except Exception:
            pass
    logsetup.setup_logging()
    etylearn.cmd_build(args)


if __name__ == '__main__':
    main()
