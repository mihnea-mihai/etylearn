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

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>etylearn</title>
<script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"></script>
<style>
body { font-family: system-ui, sans-serif; max-width: 1100px; margin: 2rem auto; padding: 0 1rem; }
form { display: flex; gap: .5rem; margin-bottom: 1rem; }
input { padding: .4rem .6rem; font-size: 1rem; }
button { padding: .4rem 1rem; font-size: 1rem; cursor: pointer; }
#err { color: #b00; white-space: pre-wrap; margin: .5rem 0; }
#warn { color: #a60; margin: .5rem 0; }
#graph { overflow: auto; border: 1px solid #ddd; padding: 1rem; min-height: 150px; }
details { margin-top: 1rem; }
pre { background: #f6f6f6; padding: .5rem; overflow: auto; }
</style>
</head>
<body>
<h1>etylearn</h1>
<form id="f">
  <input id="word" placeholder="word (e.g. mother)" required>
  <input id="lang" placeholder="lang code or name" value="en" required>
  <button type="submit">Ancestry</button>
</form>
<div id="err"></div>
<div id="warn"></div>
<div id="graph"></div>
<details id="src" style="display:none">
  <summary>Mermaid source</summary>
  <pre id="mmd"></pre>
</details>
<script>
mermaid.initialize({ startOnLoad: false });
let counter = 0;
document.getElementById('f').addEventListener('submit', async (e) => {
  e.preventDefault();
  const word = document.getElementById('word').value.trim();
  const lang = document.getElementById('lang').value.trim();
  const err = document.getElementById('err');
  const warn = document.getElementById('warn');
  const graph = document.getElementById('graph');
  err.textContent = '';
  warn.textContent = '';
  graph.textContent = 'Loading...';
  try {
    const res = await fetch('/api/ancestry?word=' + encodeURIComponent(word) +
                            '&lang=' + encodeURIComponent(lang));
    const data = await res.json();
    if (!res.ok || data.error) {
      graph.textContent = '';
      err.textContent = data.error || ('HTTP ' + res.status);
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
});
</script>
</body>
</html>
"""


def ancestry_mmd(word, lang):
    """Return (mermaid_text, warning_or_None). Raises ValueError on bad input."""
    word = (word or '').strip()
    lang = (lang or '').strip()
    if not word or not lang:
        raise ValueError('word and lang are both required')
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
        query_word = etylearn.normalize_query_word(code, w)
        root = (code, w)
        found = conn.execute(
            'SELECT 1 FROM entries WHERE lang = ? AND word = ? LIMIT 1',
            (code, query_word)).fetchone()
        if not found:
            raise ValueError(f'word {w!r} not found in {code!r} entries')
        order, edges = etylearn.bfs_ancestry(conn, root, 40, 400)
        if edges:
            edges = etylearn.transitive_reduction(order, edges)
            warning = None
        else:
            warning = f'no etymology edges found for {w!r} ({code})'
        return etylearn.emit_mermaid(root, order, edges, langs), warning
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
        elif parsed.path == '/api/ancestry':
            qs = parse_qs(parsed.query)
            word = qs.get('word', [''])[0]
            lang = qs.get('lang', [''])[0]
            try:
                mmd, warning = ancestry_mmd(word, lang)
                self._send(200, json.dumps({'mmd': mmd, 'warning': warning}),
                           'application/json; charset=utf-8')
            except ValueError as e:
                self._send(400, json.dumps({'error': str(e)}),
                           'application/json; charset=utf-8')
            except Exception as e:
                logging.getLogger('webapp').exception('ancestry failed')
                self._send(500, json.dumps({'error': f'internal error: {e}'}),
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
