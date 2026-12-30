# Architecture

Pipeline behind the files in [`input/`](input/README.md) — from the raw
kaikki.org Wiktextract dump down to the committable lite artifacts — plus
the webapp that queries the index:

**unzip → prune → build → lite**

![Pipeline architecture](architecture.svg)

[Graphviz DOT source](architecture.dot) · [SVG image](architecture.svg)

## How to read the diagram

- Every node is clickable and points to its absolute URL on GitHub.
- **Cylinders** are SQLite databases; **`examples/`** is a folder.
- **Dashed border** = gitignored (too big to commit, so the GitHub link
  404s — the file exists only in a local checkout with the full dump).
  Only `data.lite.jsonl` and `etym.lite.db` are committed.
- **Small grey nodes** are scripts. Each transition is simulated as
  `file → script → file`, and the script node carries the link to its source.
- `webapp.py` queries `etym.db` (bidirectional edge); `make_lite.py` also
  generates the `examples/` folder. All scripts log via `logsetup.py` to
  `logs/etylearn.log`; `build_db.py` is a thin wrapper over
  `etylearn.py build`, which remains available.

## Graphviz rendering

- `etylearn.py ancestry` emits Graphviz DOT. Use `dot -Tsvg graph.dot -o
  graph.svg` to render it locally.
- `make_lite.py` requires the Graphviz `dot` executable on `PATH` and writes
  `.md`, `.dot`, and `.svg` files for every example. Install Graphviz from
  <https://graphviz.org/download/> if `dot -V` is unavailable.
- The webapp renders DOT in the browser with Viz.js (Graphviz compiled to
  WebAssembly) from a pinned CDN URL, so browser rendering needs internet
  access but the web server does not need Graphviz installed.
- `check_dot.py` compiles DOT sources with Graphviz and validates the SVG
  images linked from generated Markdown pages.

## Steps

1. **unzip** — `unzip_dump.py` streams `raw-wiktextract-data.jsonl.gz`
   (downloaded manually from <https://kaikki.org>) to `data.jsonl`, the
   full dump, refusing to overwrite an existing output unless `--force`.
2. **prune** — `make_pruned.py` streams `data.jsonl` and writes
   `data.pruned.jsonl`: every line is kept, but each object is trimmed
   (recursively) to the fields shown in `specs/dump-lite.schema.jsonc`.
3. **build** — `build_db.py` (thin wrapper over `etylearn.py build`)
   streams `data.pruned.jsonl` into `etym.db`, the SQLite graph index
   (`langs`, `entries`, `edges`, `entry_source`, `meta`).
4. **lite** — `make_lite.py` computes the ascendant closure of its
   `TRIGGERS` from `etym.db`, scans `data.pruned.jsonl` once and copies the
   closure lines byte-identically into `data.lite.jsonl`; it then runs
   `etylearn.py build` on the lite dump to produce `etym.lite.db`, verifies
   that main/lite ancestry graphs and generated Markdown, DOT, and SVG
   examples are byte-identical, and only then publishes both files plus
   `examples/*`. The same sync runs automatically after a full `build_db.py`
   / `etylearn.py build` of `data.pruned.jsonl` (unless `--no-sync-lite` is
   passed).
