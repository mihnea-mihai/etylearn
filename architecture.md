# Architecture

Pipeline behind the files in [`input/`](input/README.md) — from the raw
kaikki.org Wiktextract dump down to the committable lite artifacts — plus
the webapp that queries the index:

**unzip → prune → build → lite**

```mermaid
flowchart TD
    raw_gz["fa:fa-file raw-wiktextract-data.jsonl.gz"]
    data_jsonl["fa:fa-file data.jsonl"]
    data_pruned["fa:fa-file data.pruned.jsonl"]
    data_lite["fa:fa-file data.lite.jsonl"]
    etym_db[("fa:fa-database etym.db")]
    etym_lite_db[("fa:fa-database etym.lite.db")]

    unzip_dump["fa:fa-code unzip_dump.py"]
    make_pruned["fa:fa-code make_pruned.py"]
    build_db["fa:fa-code build_db.py"]
    make_lite["fa:fa-code make_lite.py"]
    build_lite["fa:fa-code etylearn.py"]
    webapp["fa:fa-globe webapp.py"]
    examples["fa:fa-folder examples/"]

    raw_gz --> unzip_dump
    unzip_dump --> data_jsonl
    data_jsonl --> make_pruned
    make_pruned --> data_pruned
    data_pruned --> build_db
    build_db --> etym_db
    data_pruned --> make_lite
    etym_db --> make_lite
    make_lite --> data_lite
    data_lite --> build_lite
    build_lite --> etym_lite_db
    make_lite --> examples
    etym_db <--> webapp

    click raw_gz "https://github.com/mihnea-mihai/etylearn/blob/main/input/raw-wiktextract-data.jsonl.gz"
    click data_jsonl "https://github.com/mihnea-mihai/etylearn/blob/main/input/data.jsonl"
    click data_pruned "https://github.com/mihnea-mihai/etylearn/blob/main/input/data.pruned.jsonl"
    click data_lite "https://github.com/mihnea-mihai/etylearn/blob/main/input/data.lite.jsonl"
    click etym_db "https://github.com/mihnea-mihai/etylearn/blob/main/input/etym.db"
    click etym_lite_db "https://github.com/mihnea-mihai/etylearn/blob/main/input/etym.lite.db"
    click unzip_dump "https://github.com/mihnea-mihai/etylearn/blob/main/unzip_dump.py"
    click make_pruned "https://github.com/mihnea-mihai/etylearn/blob/main/make_pruned.py"
    click build_db "https://github.com/mihnea-mihai/etylearn/blob/main/build_db.py"
    click make_lite "https://github.com/mihnea-mihai/etylearn/blob/main/make_lite.py"
    click build_lite "https://github.com/mihnea-mihai/etylearn/blob/main/etylearn.py"
    click webapp "https://github.com/mihnea-mihai/etylearn/blob/main/webapp.py"
    click examples "https://github.com/mihnea-mihai/etylearn/tree/main/examples"

    classDef script fill:#f6f8fa,stroke:#d0d7de,color:#6e7781;
    classDef gitignored stroke-dasharray:5 5,color:#6e7781;
    class unzip_dump,make_pruned,build_db,make_lite,build_lite,webapp script;
    class raw_gz,data_jsonl,data_pruned,etym_db gitignored;
```

## How to read the diagram

- Every node is clickable and points to its absolute URL on GitHub.
- **Cylinders** are SQLite databases; **`examples/`** is a folder.
- **Dashed border** = gitignored (too big to commit, so the GitHub link
  404s — the file exists only in a local checkout with the full dump).
  Only `data.lite.jsonl` and `etym.lite.db` are committed.
- **Small grey nodes** are scripts: Mermaid edges cannot be clickable, so
  each transition is simulated as `file → script → file`, and the script
  node carries the link to its source.
- `webapp.py` queries `etym.db` (bidirectional edge); `make_lite.py` also
  generates the `examples/` folder. All scripts log via `logsetup.py` to
  `logs/etylearn.log`; `build_db.py` is a thin wrapper over
  `etylearn.py build`, which remains available.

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
   that main/lite ancestry graphs and generated examples are byte-identical,
   and only then publishes both files plus `examples/*.md`. The same sync
   runs automatically after a full `build_db.py` / `etylearn.py build` of
   `data.pruned.jsonl` (unless `--no-sync-lite` is passed).
