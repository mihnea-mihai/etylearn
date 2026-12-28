#!/usr/bin/env python3
"""Barebones web UI for etylearn.

Serves one page: enter a word + language, click the button, see the
Mermaid ancestry graph rendered in the browser (mermaid.js via CDN,
so the browser needs internet access).

Usage:
    python webapp.py [--port 8000]
    then open http://127.0.0.1:8000/

Reuses etylearn.py's query functions against input/etym.db (run
"python etylearn.py build" first if the db is missing).
Logs to logs/etylearn.log like the CLI.
"""
import argparse
import json
import logging
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import etylearn

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'input', 'etym.db')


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

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>etylearn</title>
<script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"></script>
<style>
body { font-family: system-ui, sans-serif; max-width: 1100px; margin: 2rem auto; padding: 0 1rem; }
#f { display: flex; gap: .5rem; margin-bottom: 1rem; }
input { padding: .4rem .6rem; font-size: 1rem; }
button { padding: .4rem 1rem; font-size: 1rem; cursor: pointer; }
#err { color: #b00; white-space: pre-wrap; margin: .5rem 0; }
#warn { color: #a60; margin: .5rem 0; }
#rebuild { display: none; background: #fff3cd; border: 1px solid #e0c060; border-radius: .25rem; padding: .6rem .8rem; margin: .5rem 0; color: #614c00; }
#graph { overflow: auto; border: 1px solid #ddd; padding: 1rem; min-height: 150px; }
#choices { margin: 1rem 0; }
.choice { display: block; border: 1px solid #ddd; border-radius: .25rem; padding: .7rem; margin: .5rem 0; cursor: pointer; }
.choice:hover { background: #f6f6f6; }
.choice input { width: auto; margin-right: .6rem; }
#choice-form button { margin-top: .5rem; }
details { margin-top: 1rem; }
pre { background: #f6f6f6; padding: .5rem; overflow: auto; }
</style>
</head>
<body>
<h1>etylearn</h1>
<div id="rebuild"></div>
<form id="f">
  <input id="word" placeholder="word (e.g. mother)" required>
  <input id="lang" placeholder="lang code or name" value="en" required>
  <button type="submit">Ancestry</button>
</form>
<div id="err"></div>
<div id="warn"></div>
<div id="choices" style="display:none">
  <p>Several entries match. Choose the etymology you mean:</p>
  <form id="choice-form">
    <div id="choice-list"></div>
    <button type="submit">Show ancestry</button>
  </form>
</div>
<div id="graph"></div>
<details id="src" style="display:none">
  <summary>Mermaid source</summary>
  <pre id="mmd"></pre>
</details>
<script>
mermaid.initialize({ startOnLoad: false, securityLevel: 'loose' });
let counter = 0;
const err = document.getElementById('err');
const warn = document.getElementById('warn');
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
const graph = document.getElementById('graph');
const choices = document.getElementById('choices');
const choiceList = document.getElementById('choice-list');
const choiceForm = document.getElementById('choice-form');

function showChoices(candidates, word, lang) {
  choiceList.textContent = '';
  candidates.forEach((candidate, index) => {
    const label = document.createElement('label');
    label.className = 'choice';
    const radio = document.createElement('input');
    radio.type = 'radio';
    radio.name = 'entry';
    radio.value = String(index);
    radio.required = true;
    const text = document.createElement('span');
    text.textContent = candidate.label;
    label.appendChild(radio);
    label.appendChild(text);
    choiceList.appendChild(label);
  });
  choices.style.display = 'block';
  choiceForm.onsubmit = (e) => {
    e.preventDefault();
    const selected = choiceList.querySelector('input[name="entry"]:checked');
    if (selected) {
      loadAncestry(word, lang, candidates[Number(selected.value)]);
    }
  };
}

async function loadAncestry(word, lang, selection) {
  err.textContent = '';
  warn.textContent = '';
  choices.style.display = 'none';
  graph.textContent = 'Loading...';
  document.getElementById('src').style.display = 'none';
  document.getElementById('mmd').textContent = '';
  try {
    let url = '/api/ancestry?word=' + encodeURIComponent(word) +
              '&lang=' + encodeURIComponent(lang);
    if (selection) {
      url += '&source_id=' + encodeURIComponent(selection.source_id) +
             '&etym_id=' + encodeURIComponent(selection.etym_id);
    }
    const res = await fetch(url);
    const data = await res.json();
    if ('rebuilding' in data) {
      showRebuildStatus(data.rebuilding);
    }
    if (!res.ok || data.error) {
      graph.textContent = '';
      err.textContent = data.error || ('HTTP ' + res.status);
      return;
    }
    if (data.candidates) {
      graph.textContent = '';
      showChoices(data.candidates, word, lang);
      return;
    }
    const { svg } = await mermaid.render('graph' + (++counter), data.mmd);
    graph.innerHTML = svg;
    warn.textContent = data.warning || '';
    document.getElementById('mmd').textContent = data.mmd;
    document.getElementById('src').style.display = 'block';
  } catch (ex) {
    graph.textContent = '';
    err.textContent = String(ex);
  }
}

document.getElementById('f').addEventListener('submit', (e) => {
  e.preventDefault();
  const word = document.getElementById('word').value.trim();
  const lang = document.getElementById('lang').value.trim();
  loadAncestry(word, lang);
});
</script>
</body>
</html>
"""


class AmbiguousEntryError(ValueError):
    def __init__(self, candidates):
        super().__init__('multiple entries found; select one')
        self.candidates = candidates


def entry_candidates(conn, lang, word, langs):
    for table, column in (('entries', 'source_id'), ('edges', 'child_source')):
        columns = {row['name'] for row in conn.execute(f'PRAGMA table_info({table})')}
        if column not in columns:
            raise ValueError(
                'database schema is too old for disambiguation; '
                'run "python etylearn.py build" again')
    rows = list(conn.execute(
        'SELECT source_id, pos, etym_id FROM entries '
        'WHERE lang = ? AND word = ? ORDER BY source_id, etym_id', (lang, word)))
    candidates = []
    for index, row in enumerate(rows, 1):
        parent_rows = etylearn.get_parents(
            conn, lang, word, row['etym_id'], row['source_id'])
        parents = [{
            'lang': parent_lang,
            'word': parent_word,
            'etym_id': parent_id,
            'relation': rel,
        } for parent_lang, parent_word, parent_id, rel in parent_rows]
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
            'parents': parents,
            'label': f'{index}. {identity} — {detail}',
        })
    return candidates


def ancestry_mmd(word, lang, source_id=None, etym_id=None):
    """Return (mermaid_text, warning_or_None). Raises ValueError on bad input."""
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
        root = (code, entry_word, selected['etym_id'], selected['source_id'])
        order, edges = etylearn.bfs_ancestry(conn, root, 40, 400)
        if edges:
            edges = etylearn.transitive_reduction(order, edges)
            warning = None
        else:
            warning = f'no etymology edges found for {w!r} ({code})'
        return etylearn.emit_mermaid(root[:3], order, edges, langs), warning
    finally:
        conn.close()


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
        elif parsed.path == '/api/status':
            self._send(200, json.dumps({'rebuilding': rebuild_status()}),
                       'application/json; charset=utf-8')
        elif parsed.path == '/api/ancestry':
            qs = parse_qs(parsed.query, keep_blank_values=True)
            word = qs.get('word', [''])[0]
            lang = qs.get('lang', [''])[0]
            source_id = qs.get('source_id', [None])[0]
            etym_id = qs.get('etym_id', [None])[0]
            try:
                mmd, warning = ancestry_mmd(word, lang, source_id, etym_id)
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
    etylearn.setup_logging()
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
