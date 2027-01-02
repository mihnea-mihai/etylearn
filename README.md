# etylearn

Explore the etymology and ancestry of words across 5,000+ languages, derived
from the full [Wiktionary](https://www.wiktionary.org/) dump.

Ever wondered where a word comes from? etylearn traces any word back through
time — from Modern English `brother` back through Middle English, Old English
`broþor`, Proto-Germanic `*brōþēr`, all the way to the Proto-Indo-European root
`*bʰer-` ("to bear, carry") — and renders the result as an interactive graph.

![Ancestry of "brother"](https://raw.githubusercontent.com/mihnea-mihai/etylearn/main/examples/data/brother_en.svg)

## What you can do

- **Look up any word** in any language and see its full ancestry: parents,
  grandparents, and all the way back to reconstructed proto-languages.
- **Explore descendants** — see what modern words descend from an ancient root.
- **Browse interactively** in the web app — click any node in the graph to
  jump to that word's own ancestry page.
- **Export graphs** as SVG or PDF for use in documents and presentations.
- **Query from the command line** — get Graphviz DOT output for scripting.

## Quick start (no download required)

The repository ships with a **lite dataset** — a curated subset of ~800 entries
covering 100 common words and their complete ancestries. You can start
exploring immediately:

```bash
# Clone the repo
 git clone https://github.com/mihnea-mihai/etylearn.git
 cd etylearn

# Look up a word
python etylearn.py info brother --lang en

# Print its ancestry graph as Graphviz DOT
python etylearn.py ancestry brother --lang en

# Render the graph to SVG (requires Graphviz)
python etylearn.py ancestry brother --lang en --out brother.dot
dot -Tsvg brother.dot -o brother.svg
```

### Web app

```bash
python webapp.py
# then open http://127.0.0.1:8000/
```

The web app gives you a search box, interactive SVG graphs (click any node to
navigate), the raw Wiktionary JSON for each entry, and PDF export.

## Examples gallery

Pre-generated ancestry graphs for 75 words are in [`examples/`](examples/) —
open any `.md` file to see the rendered graph, the DOT source, and the
underlying data. Some highlights:

| Word | Language | Ancestry highlights |
|------|----------|-------------------|
| [brother](examples/brother_en.md) | English | PIE `*bʰréh₂tēr` → Proto-Germanic → Old English → modern |
| [Schwester](examples/Schwester_de.md) | German | Cognate of English "sister", same PIE root |
| [año](examples/año_es.md) | Spanish | Latin `annus` → Old Spanish → modern |
| [aller](examples/aller_fr.md) | French | Suppletive verb with three distinct Latin roots |

## CLI reference

### `etylearn.py info` — what does the dump know about a word?

```bash
python etylearn.py info WORD --lang LANG [--db DB]
```

Shows part of speech, parent entries (with relation types), and child entries.

### `etylearn.py ancestry` — print the ancestry graph

```bash
python etylearn.py ancestry WORD --lang LANG [options]
```

| Option | Description |
|--------|-------------|
| `--db DB` | SQLite database to query (default: `input/etym.db`) |
| `--depth N` | Maximum traversal depth (default: 40) |
| `--max-nodes N` | Maximum nodes in the graph (default: 400) |
| `--no-reduce` | Disable transitive reduction of short-circuit edges |
| `--exclude-rels LIST` | Comma-separated relation types to hide (e.g. `form_of`) |
| `--out FILE` | Also write the DOT source to a file |

### `etylearn.py build` — build the graph index from a dump

```bash
python etylearn.py build [--dump DUMP] [--db DB] [--limit N] [--no-sync-lite]
```

Streams a Wiktextract JSONL dump into a SQLite graph index. Two passes:
first builds the entries table, then extracts and resolves etymology edges.

## Web app reference

```bash
python webapp.py [--port 8000]
```

| Route | Description |
|-------|-------------|
| `GET /` | Search form |
| `GET /ancestry?word=X&lang=Y` | Ancestry page for one entry |
| `GET /api/ancestry?word=X&lang=Y` | JSON API |
| `GET /api/ancestry/pdf?word=X&lang=Y` | PDF export (requires Graphviz) |
| `GET /api/status` | Server status |

URL parameters for `/ancestry` and the API:

| Param | Description |
|-------|-------------|
| `word` | The word to look up |
| `lang` | Language code or name |
| `source_id` | Pick a specific entry when several match |
| `etym_id` | Filter by etymology section ID |
| `exclude` | Comma-separated relation types to hide (e.g. `form_of`) |

## Using the full dataset

The lite dataset covers ~800 entries. To explore **all 11 million entries**
across 5,162 languages:

1. **Download the dump** from <https://kaikki.org/dictionary/raw-wiktextract-data.jsonl.gz>
   (~26 GB compressed) and place it in `input/`.

2. **Run the pipeline**:

   ```bash
   bash unzip_dump.sh                    # decompress to input/data.jsonl
   python make_pruned.py                 # trim to input/data.pruned.jsonl (~4 GB)
   python build_db.py                    # build input/etym.db (~1 GB SQLite)
   python build_lang_ancestors.py        # language family tree (optional)
   ```

3. **Query as usual** — the CLI and web app automatically use `input/etym.db`.

   > **Note:** Building the full index takes several hours and requires ~30 GB
   > of free disk space. The lite dataset is committed to the repo so you can
   > always fall back to it.

## How it works

etylearn parses Wiktionary's etymology templates (`inh`, `der`, `bor`, `ety`,
`etymon`, `af`, `com`, ...) from the [kaikki.org](https://kaikki.org) Wiktextract
dump and builds a graph where each word entry is a node and each etymological
relationship is an edge.

```mermaid
flowchart TB
    raw_gz["raw-wiktextract-data.jsonl.gz"] --> unzip_dump["unzip_dump.sh"]
    unzip_dump --> data_jsonl["data.jsonl"]
    data_jsonl --> make_pruned["make_pruned.py"]
    make_pruned --> data_pruned["data.pruned.jsonl"]
    data_pruned --> build_db["build_db.py"]
    build_db --> etym_db[("etym.db")]
    data_pruned --> make_lite["make_lite.py"]
    etym_db --> make_lite
    make_lite --> data_lite["data.lite.jsonl"]
    make_lite --> examples["examples/"]
    data_lite --> build_lite["etylearn.py build"]
    build_lite --> etym_lite_db[("etym.lite.db")]
    etym_db <--> webapp["webapp.py"]
```

**Key features of the graph engine:**

- **Diacritic-insensitive lookup** — searching `brother` also finds `brōþor`;
  per-language normalization rules handle umlauts, stress marks, and letter
  substitutions.
- **Language code aliases** — historical and regional codes (`la-lat`, `en-US`,
  `de-AT`, ...) transparently fall back to their base language.
- **Inline etymology parsing** — nested `<ety:...>` tree notation written
  directly in Wiktionary wikitext is parsed and followed.
- **Smart disambiguation** — when a parent reference matches multiple entries,
  build-time heuristics pick the most likely candidate.
- **Transitive reduction** — short-circuit edges are removed so the graph
  shows the true ancestry chain, not every redundant link.

## Requirements

- **Python 3.10+** (no third-party packages required — standard library only)
- **Graphviz** (optional, for rendering graphs to SVG/PDF)
  - Windows: `winget install Graphviz.Graphviz` or download from <https://graphviz.org/download/>
  - macOS: `brew install graphviz`
  - Linux: `apt install graphviz`

Without Graphviz, the CLI still emits DOT source (render it anywhere), and the
web app falls back to browser-based rendering via Viz.js.

## Project layout

```
etylearn/
├── etylearn.py              # Core engine: build, ancestry, info
├── webapp.py                # Web UI + JSON API + PDF export
├── unzip_dump.sh            # Step 1: decompress the raw dump
├── make_pruned.py           # Step 2: trim dump fields
├── build_db.py              # Step 3: build SQLite graph index
├── make_lite.py             # Step 4: generate lite dataset + examples
├── build_lang_ancestors.py  # Language family tree from inheritance edges
├── check_dot.py             # Validate example graphs
├── triggers.json            # Words included in the lite dataset
├── input/
│   ├── data.lite.jsonl      # Committed lite dump (~800 entries)
│   ├── etym.lite.db         # Committed lite SQLite index
│   └── lang_code_aliases.csv# Language code fallback mappings
├── examples/                # Pre-generated ancestry graphs (75 words)
│   └── data/*.svg           # Rendered SVG images
├── specs/                   # JSON schema sketches
└── logs/                    # Log output + verification scripts
```

## License

[MIT](LICENSE)

Data sourced from [Wiktionary](https://www.wiktionary.org/) via
[kaikki.org](https://kaikki.org) (CC BY-SA 3.0).
