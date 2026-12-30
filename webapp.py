#!/usr/bin/env python3
"""Barebones web UI for etylearn.

Serves two pages:
  GET /          search form (word + language); submits GET to /ancestry
  GET /ancestry  the ancestry page for one specific entry: the Mermaid
                 ancestry graph plus a collapsible section with the entry's
                 pruned dump JSON, fetched on demand from the source dump
                 (default input/data.pruned.jsonl) via the line number +
                 byte offset stored at build time in the db's entry_source
                 table. URL params: word, lang, plus optional
                 source_id and etym_id to pick one entry when several
                 match (ambiguous lookups render a choice list linking to
                 the per-entry URLs). Mermaid renders in the browser via
                 CDN, so the browser needs internet access.

JSON API (unchanged): GET /api/status, GET /api/ancestry.

Usage:
    python webapp.py [--port 8000]
    then open http://127.0.0.1:8000/

Reuses etylearn.py's query functions against input/etym.db (run
"python etylearn.py build" first if the db is missing). A db built before
the entry_source table existed still serves graphs but shows a note instead
of the dump JSON. Logs to logs/etylearn.log like the CLI.
"""
import argparse
import html
import json
import logging
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

import etylearn
import logsetup

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'input', 'etym.db')
MAKE_LITE_PATH = os.path.join(BASE_DIR, 'make_lite.py')

# Serializes writes to make_lite.py's TRIGGERS list (ThreadingHTTPServer).
_triggers_lock = threading.Lock()

# Marks the line in make_lite.py after which auto-appended triggers go.
TRIGGERS_MARKER = '# --- webapp-queried (auto-appended below this line; do not edit) ---'

# Pretty-printed dump JSON longer than this is truncated in the /ancestry
# page (the full line stays in the source dump file).
ENTRY_JSON_DISPLAY_CAP = 2000000


def rebuild_status():
    """None if no rebuild is in progress, else {'since': sentinel contents}.

    Reads the module-level DB_PATH at call time so tests can point it at a
    temporary database.
    """
    sentinel = etylearn.rebuild_sentinel_path(DB_PATH)
    if not os.path.exists(sentinel):
        return None
    try:
        with open(sentinel, encoding='utf-8') as f:
            since = f.read().strip()
    except OSError:
        since = ''
    return {'since': since}


def _py_str(s):
    """Return a Python string literal (single-quoted) for embedding in source."""
    return "'" + s.replace('\\', '\\\\').replace("'", "\\'") + "'"


def record_queried_trigger(word, lang):
    """Append (word, lang) to TRIGGERS in make_lite.py if not already present.

    Called for every /ancestry query attempt (successful or not) so that
    words the user actually looks up become example roots on the next
    make_lite.py run.  Pairs already in the list are skipped.  Uses a
    process-local lock since ThreadingHTTPServer handles requests in
    parallel threads.  Failures are logged but never raised -- recording
    must not break the request path.
    """
    word = (word or '').strip()
    lang = (lang or '').strip()
    if not word or not lang:
        return
    log = logging.getLogger('webapp')
    with _triggers_lock:
        try:
            with open(MAKE_LITE_PATH, 'r', encoding='utf-8') as f:
                content = f.read()
        except OSError as e:
            log.warning('cannot read make_lite.py to record trigger: %s', e)
            return
        # Skip if this (word, lang) pair already appears as a tuple anywhere
        # in the file (covers both the curated list and prior auto-appends).
        pattern = re.compile(
            r"\(\s*" + re.escape(_py_str(word)) + r"\s*,\s*"
            + re.escape(_py_str(lang)) + r"\s*\)")
        # Also try double-quoted variant in case the file was edited by hand.
        pattern2 = re.compile(
            r'\(\s*"' + re.escape(word) + r'"\s*,\s*"'
            + re.escape(lang) + r'"\s*\)')
        if pattern.search(content) or pattern2.search(content):
            return
        lines = content.splitlines(keepends=True)
        marker_idx = None
        for i, line in enumerate(lines):
            if TRIGGERS_MARKER in line:
                marker_idx = i
                break
        if marker_idx is None:
            log.warning('TRIGGERS marker not found in make_lite.py; '
                        'not recording %r (%s)', word, lang)
            return
        # Insert right after the marker line, preserving line endings.
        newline = '\r\n' if lines[marker_idx].endswith('\r\n') else '\n'
        indent = '    '
        new_line = indent + '(' + _py_str(word) + ', ' + _py_str(lang) + '),' + newline
        lines.insert(marker_idx + 1, new_line)
        try:
            with open(MAKE_LITE_PATH, 'w', encoding='utf-8', newline='') as f:
                f.writelines(lines)
            log.info('appended trigger %r (%s) to make_lite.py TRIGGERS',
                     word, lang)
        except OSError as e:
            log.warning('cannot write make_lite.py to record trigger: %s', e)


STYLE = """
:root {
  color-scheme: light dark;
  --bg: #ffffff;
  --fg: #000000;
  --border: #dddddd;
  --subtle-bg: #f6f6f6;
  --muted: #666666;
  --err: #b00000;
  --warn: #aa6600;
  --rebuild-bg: #fff3cd;
  --rebuild-border: #e0c060;
  --rebuild-fg: #614c00;
  --link: #0000ee;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #1a1a1a;
    --fg: #e8e8e8;
    --border: #444444;
    --subtle-bg: #2a2a2a;
    --muted: #999999;
    --err: #ff6b6b;
    --warn: #ffb74d;
    --rebuild-bg: #3d3200;
    --rebuild-border: #8a7520;
    --rebuild-fg: #ffe08a;
    --link: #8ab4ff;
  }
}
body { font-family: system-ui, sans-serif; max-width: 1100px; margin: 2rem auto; padding: 0 1rem; background: var(--bg); color: var(--fg); }
a { color: var(--link); }
#f { display: flex; gap: .5rem; margin-bottom: 1rem; }
input { padding: .4rem .6rem; font-size: 1rem; background: var(--bg); color: var(--fg); border: 1px solid var(--border); }
button { padding: .4rem 1rem; font-size: 1rem; cursor: pointer; background: var(--subtle-bg); color: var(--fg); border: 1px solid var(--border); }
#err { color: var(--err); white-space: pre-wrap; margin: .5rem 0; }
#warn { color: var(--warn); margin: .5rem 0; }
#rebuild { display: none; background: var(--rebuild-bg); border: 1px solid var(--rebuild-border); border-radius: .25rem; padding: .6rem .8rem; margin: .5rem 0; color: var(--rebuild-fg); }
#graph { overflow: auto; border: 1px solid var(--border); padding: 1rem; min-height: 150px; }
.choice { display: block; border: 1px solid var(--border); border-radius: .25rem; padding: .7rem; margin: .5rem 0; color: inherit; text-decoration: none; }
.choice:hover { background: var(--subtle-bg); }
details { margin-top: 1rem; }
pre { background: var(--subtle-bg); padding: .5rem; overflow: auto; }
.meta { color: var(--muted); }
.note { color: var(--muted); }
"""

MERMAID_CDN = ('<script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/'
               'mermaid.min.js"></script>\n')


def page_head(title, mermaid=False):
    """Shared HTML head; mermaid=True also loads the mermaid.js CDN script."""
    scripts = MERMAID_CDN if mermaid else ''
    return ('<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            '<title>' + html.escape(title) + '</title>\n' + scripts +
            '<style>' + STYLE + '</style>\n</head>\n<body>\n')


PAGE = page_head('etylearn') + """<h1>etylearn</h1>
<div id="rebuild"></div>
<form id="f" action="/ancestry" method="get">
  <input name="word" placeholder="word (e.g. mother)" required>
  <input name="lang" placeholder="lang code or name" value="en" required>
  <button type="submit">Ancestry</button>
</form>
<p class="note">The ancestry graph and the entry's pruned dump JSON render
at the <a href="/ancestry">/ancestry</a> URL.</p>
<script>
const rebuildBanner = document.getElementById('rebuild');
function showRebuildStatus(status) {
  if (status) {
    rebuildBanner.textContent = 'Warning: database rebuild in progress' +
      (status.since ? ' (started ' + status.since + ')' : '') +
      ' - graphs may be incomplete or incorrect until it finishes.';
    rebuildBanner.style.display = 'block';
  } else {
    rebuildBanner.textContent = '';
    rebuildBanner.style.display = 'none';
  }
}
async function refreshRebuildStatus() {
  try {
    const res = await fetch('/api/status');
    const data = await res.json();
    showRebuildStatus(data.rebuilding);
  } catch (ex) { /* keep the current banner state */ }
}
refreshRebuildStatus();
setInterval(refreshRebuildStatus, 5000);
</script>
</body>
</html>
"""


def _js_string(s):
    """Encode a string as a JS literal safe inside an inline <script> block."""
    return json.dumps(s).replace('</', '<\\/')


def _rebuild_banner(rebuild):
    """Server-rendered rebuild warning div ('' when no rebuild is running)."""
    if not rebuild:
        return ''
    text = 'Warning: database rebuild in progress'
    if rebuild.get('since'):
        text += ' (started ' + rebuild['since'] + ')'
    text += ' - graphs may be incomplete or incorrect until it finishes.'
    return ('<div id="rebuild" style="display:block">' + html.escape(text) +
            '</div>\n')


def render_ancestry_page(data, rebuild):
    """HTML for GET /ancestry once the entry resolved.

    Shows a single combined bidirectional graph (ancestors ← root →
    descendants) plus the source dump JSON.
    """
    parts = [page_head('etylearn ancestry: ' + data['word'], mermaid=True),
             '<h1>etylearn ancestry</h1>\n',
             _rebuild_banner(rebuild),
             '<p><a href="/">&#8592; new search</a></p>\n',
             '<h2>' + html.escape(data['word']) + ' (' +
             html.escape(data['lang_name']) + ')</h2>\n']
    meta = 'source_id ' + str(data['source_id'])
    if data['pos']:
        meta += ' · ' + data['pos']
    if data['etym_id']:
        meta += ' · etymology ID: ' + data['etym_id']
    parts.append('<p class="meta">' + html.escape(meta) + '</p>\n')

    if data['warning']:
        parts.append('<div id="warn">' + html.escape(data['warning']) +
                     '</div>\n')
    else:
        parts.append('<p class="note">' + str(data['nodes']) +
                     ' nodes, ' + str(data['edges']) +
                     ' edges — ancestors above, descendants below</p>\n')
    parts.append('<div id="graph">Loading graph...</div>\n')
    parts.append('<details id="src"><summary>Mermaid source</summary><pre>' +
                 html.escape(data['mmd']) + '</pre></details>\n')

    # --- Dump JSON ---
    entry = data['entry']
    if entry is None:
        parts.append('<p class="note">Dump JSON unavailable: ' +
                     html.escape(data['entry_error'] or 'unknown reason') +
                     '</p>\n')
    else:
        pretty = json.dumps(entry, ensure_ascii=False, indent=2)
        truncated = len(pretty) > ENTRY_JSON_DISPLAY_CAP
        if truncated:
            pretty = pretty[:ENTRY_JSON_DISPLAY_CAP]
        summary = 'Dump JSON (%s, line %d%s)' % (
            data['entry_dump'], data['entry_line_no'],
            '; truncated for display' if truncated else '')
        parts.append('<details id="entry-json"><summary>' +
                     html.escape(summary) + '</summary><pre>' +
                     html.escape(pretty) +
                     ('\n... (truncated for display; the full line is in ' +
                      data['entry_dump'] + ')' if truncated else '') +
                     '</pre></details>\n')

    # --- Mermaid rendering script ---
    parts.append('<script>\n'
                 "const dark = window.matchMedia('(prefers-color-scheme: dark)').matches;\n"
                 "mermaid.initialize({ startOnLoad: false, securityLevel: 'loose',\n"
                 "  theme: dark ? 'dark' : 'default' });\n"
                 'const mmd = ' + _js_string(data['mmd']) + ';\n'
                 "mermaid.render('ancestry-graph', mmd).then(({ svg }) => {\n"
                 "  document.getElementById('graph').innerHTML = svg;\n"
                 '}).catch((ex) => {\n'
                 "  document.getElementById('graph').textContent =\n"
                 "    'Mermaid render failed: ' + ex;\n"
                 '});\n'
                 '</script>\n</body>\n</html>\n')
    return ''.join(parts)


def render_choices_page(candidates, word, lang, rebuild):
    """HTML for GET /ancestry when several entries match: one link each."""
    parts = [page_head('etylearn ancestry: ' + word),
             '<h1>etylearn ancestry</h1>\n',
             _rebuild_banner(rebuild),
             '<p><a href="/">&#8592; new search</a></p>\n',
             '<h2>' + html.escape(word) + ' (' + html.escape(lang) +
             ')</h2>\n',
             '<p>Several entries match. Choose the etymology you mean:</p>\n']
    for candidate in candidates:
        query = urlencode({'word': word, 'lang': lang,
                           'source_id': candidate['source_id'],
                           'etym_id': candidate['etym_id']})
        parts.append('<a class="choice" href="/ancestry?' +
                     html.escape(query, quote=True) + '">' +
                     html.escape(candidate['label']) + '</a>\n')
    parts.append('</body>\n</html>\n')
    return ''.join(parts)


def render_error_page(message, rebuild):
    """HTML for a failed GET /ancestry (bad input, unknown word, ...)."""
    return ''.join([page_head('etylearn ancestry'),
                    '<h1>etylearn ancestry</h1>\n',
                    _rebuild_banner(rebuild),
                    '<p><a href="/">&#8592; new search</a></p>\n',
                    '<div id="err">' + html.escape(message) + '</div>\n',
                    '</body>\n</html>\n'])


class AmbiguousEntryError(ValueError):
    def __init__(self, candidates):
        super().__init__('multiple entries found; select one')
        self.candidates = candidates


def entry_candidates(conn, lang, word, langs):
    rows = list(conn.execute(
        'SELECT source_id, pos, etym_id, gloss FROM entries '
        'WHERE lang = ? AND word = ? ORDER BY source_id, etym_id', (lang, word)))
    candidates = []
    for index, row in enumerate(rows, 1):
        parent_rows = etylearn.get_parents(conn, row['source_id'])
        parent_display = etylearn.get_entry_display(
            conn, [p[0] for p in parent_rows])
        parents = []
        for parent_id, rel, _gloss in parent_rows:
            info = parent_display.get(parent_id)
            if info:
                pl, pw, _pos, parent_etym_id, _gloss = info
                parents.append({
                    'lang': pl,
                    'word': pw,
                    'etym_id': parent_etym_id,
                    'relation': rel,
                })
        identity = row['pos'] or 'entry'
        if row['etym_id']:
            identity += f" (etymology ID: {row['etym_id']})"
        summaries = []
        for parent in parents:
            display_word = ('*' if etylearn.is_recon(parent['lang']) else '')
            display_word += parent['word']
            if parent['etym_id']:
                display_word += f" [id: {parent['etym_id']}]"
            language = langs.get(parent['lang']) or parent['lang']
            summaries.append(
                f"{parent['relation']}: {display_word} ({language})")
        if len(summaries) > 3:
            summaries = summaries[:3] + [f'+{len(summaries) - 3} more']
        detail = '; '.join(summaries) if summaries else 'no parsed etymology edges'
        candidates.append({
            'source_id': row['source_id'],
            'pos': row['pos'],
            'etym_id': row['etym_id'],
            'gloss': row['gloss'] or '',
            'parents': parents,
            'label': f'{index}. {identity} — {detail}',
        })
    return candidates


def ancestry_data(word, lang, source_id=None, etym_id=None,
                  exclude_rels=frozenset()):
    """Resolve one entry; return its ancestry + descendants graphs + dump JSON.

    Returns a dict with keys: word, lang, lang_name, pos, source_id, etym_id,
    mmd (ancestry Mermaid), mmd_desc (descendants Mermaid), warning,
    desc_warning, entry (the parsed source dump line, or None when it cannot
    be fetched), entry_line_no, entry_dump (source file basename),
    entry_error (why the line is unavailable), desc_nodes, desc_edges.
    Raises ValueError on bad input and AmbiguousEntryError when several
    entries match without a selection.
    """
    word = (word or '').strip()
    lang = (lang or '').strip()
    if not word or not lang:
        raise ValueError('word and lang are both required')
    if source_id is None and etym_id is not None:
        raise ValueError('source_id is required when etym_id is provided')
    if source_id is not None:
        try:
            source_id = int(source_id)
        except (TypeError, ValueError):
            raise ValueError('source_id must be an integer')
    try:
        conn = etylearn.open_db(DB_PATH)
    except SystemExit as e:
        raise ValueError(str(e))
    try:
        langs = etylearn.load_langs(conn)
        try:
            code = etylearn.resolve_lang(conn, langs, lang)
        except SystemExit as e:
            raise ValueError(str(e))
        w, _ = etylearn.norm_node_word(etylearn.clean_term(word) or word)
        entry_word = etylearn.resolve_entry_word(conn, code, w)
        if entry_word is None:
            raise ValueError(f'word {w!r} not found in {code!r} entries')
        candidates = entry_candidates(conn, code, entry_word, langs)
        if source_id is None:
            if len(candidates) > 1:
                raise AmbiguousEntryError(candidates)
            selected = candidates[0]
        else:
            matches = [c for c in candidates if c['source_id'] == source_id]
            if etym_id is not None:
                matches = [c for c in matches if c['etym_id'] == etym_id]
            if len(matches) > 1:
                raise AmbiguousEntryError(matches)
            if not matches:
                raise ValueError('selected entry not found; submit the word again')
            selected = matches[0]
        root_source_id = selected['source_id']

        # Combined bidirectional graph: ancestors ← root → descendants
        order, edges = etylearn.bfs_bidirectional(
            conn, root_source_id, 40, 400, exclude_rels)
        if edges:
            edges = etylearn.transitive_reduction(order, edges)
            warning = None
        else:
            warning = f'no etymology edges found for {w!r} ({code})'
        mmd = etylearn.emit_mermaid(
            root_source_id, order, edges, langs,
            conn=conn, direction='TD', highlight_root=True)

        fetched = etylearn.fetch_dump_line(conn, selected['source_id'])
        entry = None
        entry_line_no = None
        entry_dump = None
        entry_error = None
        if 'error' in fetched:
            entry_error = fetched['error']
        else:
            try:
                entry = json.loads(fetched['text'])
                entry_line_no = fetched['line_no']
                entry_dump = fetched['dump']
            except Exception:
                entry_error = 'source dump line is not valid JSON'
        return {
            'word': entry_word,
            'lang': code,
            'lang_name': langs.get(code) or code,
            'pos': selected['pos'],
            'source_id': selected['source_id'],
            'etym_id': selected['etym_id'],
            'mmd': mmd,
            'warning': warning,
            'nodes': len(order),
            'edges': len(edges),
            'entry': entry,
            'entry_line_no': entry_line_no,
            'entry_dump': entry_dump,
            'entry_error': entry_error,
        }
    finally:
        conn.close()


def ancestry_mmd(word, lang, source_id=None, etym_id=None,
                 exclude_rels=frozenset()):
    """Return (mermaid_text, warning_or_None). Raises ValueError on bad input."""
    data = ancestry_data(word, lang, source_id, etym_id, exclude_rels)
    return data['mmd'], data['warning']


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        data = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == '/':
            self._send(200, PAGE, 'text/html; charset=utf-8')
        elif parsed.path == '/ancestry':
            qs = parse_qs(parsed.query, keep_blank_values=True)
            word = qs.get('word', [''])[0]
            lang = qs.get('lang', [''])[0]
            source_id = qs.get('source_id', [None])[0]
            etym_id = qs.get('etym_id', [None])[0]
            exclude_rels = frozenset(
                r.strip() for r in qs.get('exclude', [''])[0].split(',')
                if r.strip())
            record_queried_trigger(word, lang)
            rebuild = rebuild_status()
            try:
                data = ancestry_data(word, lang, source_id, etym_id,
                                     exclude_rels)
                self._send(200, render_ancestry_page(data, rebuild),
                           'text/html; charset=utf-8')
            except AmbiguousEntryError as e:
                self._send(200, render_choices_page(
                    e.candidates, word, lang, rebuild),
                    'text/html; charset=utf-8')
            except ValueError as e:
                self._send(400, render_error_page(str(e), rebuild),
                           'text/html; charset=utf-8')
            except Exception as e:
                logging.getLogger('webapp').exception('ancestry page failed')
                self._send(500, render_error_page(
                    f'internal error: {e}', rebuild),
                    'text/html; charset=utf-8')
        elif parsed.path == '/api/status':
            self._send(200, json.dumps({'rebuilding': rebuild_status()}),
                       'application/json; charset=utf-8')
        elif parsed.path == '/api/ancestry':
            qs = parse_qs(parsed.query, keep_blank_values=True)
            word = qs.get('word', [''])[0]
            lang = qs.get('lang', [''])[0]
            source_id = qs.get('source_id', [None])[0]
            etym_id = qs.get('etym_id', [None])[0]
            exclude_rels = frozenset(
                r.strip() for r in qs.get('exclude', [''])[0].split(',')
                if r.strip())
            record_queried_trigger(word, lang)
            try:
                mmd, warning = ancestry_mmd(word, lang, source_id, etym_id,
                                            exclude_rels)
                self._send(200, json.dumps(
                    {'mmd': mmd, 'warning': warning,
                     'rebuilding': rebuild_status()}),
                    'application/json; charset=utf-8')
            except AmbiguousEntryError as e:
                self._send(200, json.dumps(
                    {'candidates': e.candidates,
                     'rebuilding': rebuild_status()}),
                    'application/json; charset=utf-8')
            except ValueError as e:
                self._send(400, json.dumps(
                    {'error': str(e), 'rebuilding': rebuild_status()}),
                    'application/json; charset=utf-8')
            except Exception as e:
                logging.getLogger('webapp').exception('ancestry failed')
                self._send(500, json.dumps(
                    {'error': f'internal error: {e}',
                     'rebuilding': rebuild_status()}),
                    'application/json; charset=utf-8')
        else:
            self._send(404, 'not found', 'text/plain; charset=utf-8')

    def log_message(self, fmt, *args):
        logging.getLogger('webapp').info('%s ' + fmt,
                                         self.address_string(), *args)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--port', type=int, default=8000)
    args = ap.parse_args()
    os.chdir(BASE_DIR)  # so logs/ resolves like the CLI, per project convention
    logsetup.setup_logging()
    log = logging.getLogger('webapp')
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    log.info('serving on http://127.0.0.1:%d (db: %s)', args.port, DB_PATH)
    print(f'etylearn web app on http://127.0.0.1:{args.port}/  (Ctrl+C to stop)')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
