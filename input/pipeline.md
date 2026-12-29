# `input/` data pipeline

How the files in [`input/`](README.md) are produced, from the raw kaikki.org
Wiktextract dump down to the committable lite artifacts:

**unzip → prune → build → lite**

```mermaid
flowchart LR
    raw_gz["raw-wiktextract-data.jsonl.gz<br/>raw kaikki.org dump<br/>(gitignored)"]
    data_jsonl["data.jsonl<br/>full unzipped dump ~26.6 GB<br/>(gitignored)"]
    data_pruned["data.pruned.jsonl<br/>all lines, fields pruned ~4 GiB<br/>(gitignored)"]
    etym_db["etym.db<br/>SQLite graph index<br/>(gitignored)"]
    data_lite["data.lite.jsonl<br/>committed entry subset"]
    etym_lite_db["etym.lite.db<br/>committed SQLite subset"]

    gunzip["gunzip<br/>(manual, no script)"]
    make_pruned["make_pruned.py"]
    build_main["etylearn.py build"]
    make_lite["make_lite.py"]
    build_lite["etylearn.py build<br/>(run by make_lite.py)"]

    raw_gz --> gunzip
    gunzip --> data_jsonl
    data_jsonl --> make_pruned
    make_pruned --> data_pruned
    data_pruned --> build_main
    build_main --> etym_db
    data_pruned --> make_lite
    etym_db --> make_lite
    make_lite --> data_lite
    data_lite --> build_lite
    build_lite --> etym_lite_db

    click raw_gz "https://github.com/mihnea-mihai/etylearn/blob/main/input/raw-wiktextract-data.jsonl.gz"
    click data_jsonl "https://github.com/mihnea-mihai/etylearn/blob/main/input/data.jsonl"
    click data_pruned "https://github.com/mihnea-mihai/etylearn/blob/main/input/data.pruned.jsonl"
    click etym_db "https://github.com/mihnea-mihai/etylearn/blob/main/input/etym.db"
    click data_lite "https://github.com/mihnea-mihai/etylearn/blob/main/input/data.lite.jsonl"
    click etym_lite_db "https://github.com/mihnea-mihai/etylearn/blob/main/input/etym.lite.db"
    click make_pruned "https://github.com/mihnea-mihai/etylearn/blob/main/make_pruned.py"
    click build_main "https://github.com/mihnea-mihai/etylearn/blob/main/etylearn.py"
    click make_lite "https://github.com/mihnea-mihai/etylearn/blob/main/make_lite.py"
    click build_lite "https://github.com/mihnea-mihai/etylearn/blob/main/etylearn.py"

    classDef script fill:#f6f8fa,stroke:#d0d7de,color:#6e7781;
    classDef gitignored stroke-dasharray:5 5,color:#6e7781;
    class gunzip,make_pruned,build_main,make_lite,build_lite script;
    class raw_gz,data_jsonl,data_pruned,etym_db gitignored;
```

## How to read the diagram

- **File nodes** (large) are clickable and point to the file's absolute URL
  on GitHub. **Dashed nodes are gitignored** (too big to commit), so their
  GitHub links 404 — they exist only in a local checkout that has the full
  dump. Only `data.lite.jsonl` and `etym.lite.db` are committed.
- **Script nodes** (small, grey) sit between two edges: Mermaid edges cannot
  be clickable, so each transition is simulated as `file → script → file`.
  The script node names the tool responsible for the transition and is
  clickable, pointing to its source on GitHub.
- The unzip step has no script in this repo (manual download + `gunzip`),
  so its node is deliberately not clickable.

## Steps

1. **unzip** — `raw-wiktextract-data.jsonl.gz` (downloaded from
   <https://kaikki.org>) is decompressed to `data.jsonl`, the full dump.
   Manual step; no script in this repo.
2. **prune** — `make_pruned.py` streams `data.jsonl` and writes
   `data.pruned.jsonl`: every line is kept, but each object is trimmed
   (recursively) to the fields shown in `specs/dump-lite.schema.jsonc`.
3. **build** — `etylearn.py build` streams `data.pruned.jsonl` into
   `etym.db`, the SQLite graph index (`langs`, `entries`, `edges`,
   `entry_source`, `meta`).
4. **lite** — `make_lite.py` computes the ascendant closure of its
   `TRIGGERS` from `etym.db`, scans `data.pruned.jsonl` once and copies the
   closure lines byte-identically into `data.lite.jsonl`; it then runs
   `etylearn.py build` on the lite dump to produce `etym.lite.db`, verifies
   that main/lite ancestry graphs and generated examples are byte-identical,
   and only then publishes both files plus `examples/*.md`. The same sync
   runs automatically after a full `etylearn.py build` of
   `data.pruned.jsonl` (unless `--no-sync-lite` is passed).
