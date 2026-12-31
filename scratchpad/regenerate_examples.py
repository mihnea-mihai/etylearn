#!/usr/bin/env python3
"""Regenerate examples/*.md + examples/data/*.svg from the lite DB.

Cloud sessions lack the full DB, so this uses the lite-DB trick from
.vibe/README.md: copy input/etym.lite.db, repoint meta.dump_path at the
local input/data.lite.jsonl (byte offsets stay valid — dump_size matches),
then call make_lite.write_examples directly. Writes to a temp dir first;
publishes only on success.
"""
import logging
import os
import shutil
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import etylearn
import logsetup
import make_lite

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
LITE_DB = os.path.join(ROOT, 'input', 'etym.lite.db')
LITE_DUMP = os.path.join(ROOT, 'input', 'data.lite.jsonl')
EXAMPLES_DIR = os.path.join(ROOT, 'examples')


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8')
        except Exception:
            pass
    logsetup.setup_logging()
    log = logging.getLogger('regenerate_examples')

    tmp_dir = tempfile.mkdtemp(prefix='.regen-examples-')
    try:
        tmp_db = os.path.join(tmp_dir, 'etym.lite.db')
        shutil.copyfile(LITE_DB, tmp_db)
        conn = sqlite3.connect(tmp_db)
        try:
            conn.execute(
                'INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)',
                ('dump_path', LITE_DUMP))
            conn.commit()
        finally:
            conn.close()

        out_dir = os.path.join(tmp_dir, 'examples')
        conn = etylearn.open_db(tmp_db)
        try:
            written = make_lite.write_examples(
                conn, make_lite.TRIGGERS, out_dir, log)
        finally:
            conn.close()
        log.info('wrote %d examples to %s', len(written), out_dir)

        # Publish: replace generated .md and data/*.svg, remove stale ones.
        make_lite._publish_examples(out_dir, EXAMPLES_DIR)
        print(f'published {len(written)} examples -> {EXAMPLES_DIR}')
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == '__main__':
    main()
