#!/usr/bin/env python3
"""logsetup - shared logging setup for all etylearn project scripts.

Per project convention, every script logs status and useful information to
logs/etylearn.log (relative to the current working directory, so run scripts
from the project root). Import this module for logging instead of importing
etylearn just for setup_logging():

    import logsetup

    logsetup.setup_logging()
    log = logging.getLogger('my_script')

etylearn.py re-exports LOG_PATH and setup_logging from here, so older
callers using etylearn.setup_logging() keep working.
"""
import logging
import os
import sys

LOG_PATH = os.path.join('logs', 'etylearn.log')


def setup_logging():
    """Configure root logging: logs/etylearn.log file + stderr console."""
    os.makedirs('logs', exist_ok=True)
    fmt = logging.Formatter('%(asctime)s %(levelname)s %(message)s')
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fh = logging.FileHandler(LOG_PATH, encoding='utf-8')
    fh.setFormatter(fmt)
    root.addHandler(fh)
    ch = logging.StreamHandler(sys.stderr)
    ch.setFormatter(fmt)
    root.addHandler(ch)
