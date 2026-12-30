# Architecture

Pipeline behind the files in [`input/`](input/README.md) — from the raw
kaikki.org Wiktextract dump down to the committable lite artifacts — plus
the webapp that queries the index:

**unzip → prune → build → lite**

<svg width="305pt" height="785pt"
 viewBox="0.00 0.00 305.30 784.80" xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">
<g id="graph0" class="graph" transform="scale(1 1) rotate(0) translate(14.4 770.4)">
<title>architecture</title>
<!-- raw_gz -->
<g id="node1" class="node">
<title>raw_gz</title>
<g id="a_node1"><a xlink:href="https://github.com/mihnea-mihai/etylearn/blob/main/input/raw-wiktextract-data.jsonl.gz" xlink:title="raw&#45;wiktextract&#45;data.jsonl.gz">
<polygon fill="#f6f8fa" stroke="#d0d7de" stroke-dasharray="5,2" points="229.5,-756 17.5,-756 17.5,-720 235.5,-720 235.5,-750 229.5,-756"/>
<polyline fill="none" stroke="#d0d7de" stroke-dasharray="5,2" points="229.5,-756 229.5,-750 "/>
<polyline fill="none" stroke="#d0d7de" stroke-dasharray="5,2" points="235.5,-750 229.5,-750 "/>
<text text-anchor="middle" x="126.5" y="-734.3" font-family="Helvetica,sans-Serif" font-size="14.00" fill="#6e7781">raw&#45;wiktextract&#45;data.jsonl.gz</text>
</a>
</g>
</g>
<!-- unzip_dump -->
<g id="node7" class="node">
<title>unzip_dump</title>
<g id="a_node7"><a xlink:href="https://github.com/mihnea-mihai/etylearn/blob/main/unzip_dump.py" xlink:title="unzip_dump.py">
<path fill="#f6f8fa" stroke="#d0d7de" d="M176.5,-684C176.5,-684 76.5,-684 76.5,-684 70.5,-684 64.5,-678 64.5,-672 64.5,-672 64.5,-660 64.5,-660 64.5,-654 70.5,-648 76.5,-648 76.5,-648 176.5,-648 176.5,-648 182.5,-648 188.5,-654 188.5,-660 188.5,-660 188.5,-672 188.5,-672 188.5,-678 182.5,-684 176.5,-684"/>
<text text-anchor="middle" x="126.5" y="-662.3" font-family="Helvetica,sans-Serif" font-size="14.00" fill="#6e7781">unzip_dump.py</text>
</a>
</g>
</g>
<!-- raw_gz&#45;&gt;unzip_dump -->
<g id="edge1" class="edge">
<title>raw_gz&#45;&gt;unzip_dump</title>
<path fill="none" stroke="#57606a" d="M126.5,-719.7C126.5,-711.98 126.5,-702.71 126.5,-694.11"/>
<polygon fill="#57606a" stroke="#57606a" points="130,-694.1 126.5,-684.1 123,-694.1 130,-694.1"/>
</g>
<!-- data_jsonl -->
<g id="node2" class="node">
<title>data_jsonl</title>
<g id="a_node2"><a xlink:href="https://github.com/mihnea-mihai/etylearn/blob/main/input/data.jsonl" xlink:title="data.jsonl">
<polygon fill="#f6f8fa" stroke="#d0d7de" stroke-dasharray="5,2" points="162.5,-612 84.5,-612 84.5,-576 168.5,-576 168.5,-606 162.5,-612"/>
<polyline fill="none" stroke="#d0d7de" stroke-dasharray="5,2" points="162.5,-612 162.5,-606 "/>
<polyline fill="none" stroke="#d0d7de" stroke-dasharray="5,2" points="168.5,-606 162.5,-606 "/>
<text text-anchor="middle" x="126.5" y="-590.3" font-family="Helvetica,sans-Serif" font-size="14.00" fill="#6e7781">data.jsonl</text>
</a>
</g>
</g>
<!-- make_pruned -->
<g id="node8" class="node">
<title>make_pruned</title>
<g id="a_node8"><a xlink:href="https://github.com/mihnea-mihai/etylearn/blob/main/make_pruned.py" xlink:title="make_pruned.py">
<path fill="#f6f8fa" stroke="#d0d7de" d="M181,-540C181,-540 72,-540 72,-540 66,-540 60,-534 60,-528 60,-528 60,-516 60,-516 60,-510 66,-504 72,-504 72,-504 181,-504 181,-504 187,-504 193,-510 193,-516 193,-516 193,-528 193,-528 193,-534 187,-540 181,-540"/>
<text text-anchor="middle" x="126.5" y="-518.3" font-family="Helvetica,sans-Serif" font-size="14.00" fill="#6e7781">make_pruned.py</text>
</a>
</g>
</g>
<!-- data_jsonl&#45;&gt;make_pruned -->
<g id="edge3" class="edge">
<title>data_jsonl&#45;&gt;make_pruned</title>
<path fill="none" stroke="#57606a" d="M126.5,-575.7C126.5,-567.98 126.5,-558.71 126.5,-550.11"/>
<polygon fill="#57606a" stroke="#57606a" points="130,-550.1 126.5,-540.1 123,-550.1 130,-550.1"/>
</g>
<!-- data_pruned -->
<g id="node3" class="node">
<title>data_pruned</title>
<g id="a_node3"><a xlink:href="https://github.com/mihnea-mihai/etylearn/blob/main/input/data.pruned.jsonl" xlink:title="data.pruned.jsonl">
<polygon fill="#f6f8fa" stroke="#d0d7de" stroke-dasharray="5,2" points="190,-468 57,-468 57,-432 196,-432 196,-462 190,-468"/>
<polyline fill="none" stroke="#d0d7de" stroke-dasharray="5,2" points="190,-468 190,-462 "/>
<polyline fill="none" stroke="#d0d7de" stroke-dasharray="5,2" points="196,-462 190,-462 "/>
<text text-anchor="middle" x="126.5" y="-446.3" font-family="Helvetica,sans-Serif" font-size="14.00" fill="#6e7781">data.pruned.jsonl</text>
</a>
</g>
</g>
<!-- build_db -->
<g id="node9" class="node">
<title>build_db</title>
<g id="a_node9"><a xlink:href="https://github.com/mihnea-mihai/etylearn/blob/main/build_db.py" xlink:title="build_db.py">
<path fill="#f6f8fa" stroke="#d0d7de" d="M120.5,-396C120.5,-396 46.5,-396 46.5,-396 40.5,-396 34.5,-390 34.5,-384 34.5,-384 34.5,-372 34.5,-372 34.5,-366 40.5,-360 46.5,-360 46.5,-360 120.5,-360 120.5,-360 126.5,-360 132.5,-366 132.5,-372 132.5,-372 132.5,-384 132.5,-384 132.5,-390 126.5,-396 120.5,-396"/>
<text text-anchor="middle" x="83.5" y="-374.3" font-family="Helvetica,sans-Serif" font-size="14.00" fill="#6e7781">build_db.py</text>
</a>
</g>
</g>
<!-- data_pruned&#45;&gt;build_db -->
<g id="edge5" class="edge">
<title>data_pruned&#45;&gt;build_db</title>
<path fill="none" stroke="#57606a" d="M115.87,-431.7C110.87,-423.56 104.81,-413.69 99.29,-404.7"/>
<polygon fill="#57606a" stroke="#57606a" points="102.22,-402.79 94.01,-396.1 96.26,-406.46 102.22,-402.79"/>
</g>
<!-- make_lite -->
<g id="node10" class="node">
<title>make_lite</title>
<g id="a_node10"><a xlink:href="https://github.com/mihnea-mihai/etylearn/blob/main/make_lite.py" xlink:title="make_lite.py">
<path fill="#f6f8fa" stroke="#d0d7de" d="M210.5,-252C210.5,-252 130.5,-252 130.5,-252 124.5,-252 118.5,-246 118.5,-240 118.5,-240 118.5,-228 118.5,-228 118.5,-222 124.5,-216 130.5,-216 130.5,-216 210.5,-216 210.5,-216 216.5,-216 222.5,-222 222.5,-228 222.5,-228 222.5,-240 222.5,-240 222.5,-246 216.5,-252 210.5,-252"/>
<text text-anchor="middle" x="170.5" y="-230.3" font-family="Helvetica,sans-Serif" font-size="14.00" fill="#6e7781">make_lite.py</text>
</a>
</g>
</g>
<!-- data_pruned&#45;&gt;make_lite -->
<g id="edge7" class="edge">
<title>data_pruned&#45;&gt;make_lite</title>
<path fill="none" stroke="#57606a" d="M133.25,-431.55C137,-421.32 141.5,-408.07 144.5,-396 156.04,-349.59 163.67,-294.34 167.53,-262.11"/>
<polygon fill="#57606a" stroke="#57606a" points="171.01,-262.45 168.69,-252.11 164.06,-261.64 171.01,-262.45"/>
</g>
<!-- data_lite -->
<g id="node4" class="node">
<title>data_lite</title>
<g id="a_node4"><a xlink:href="https://github.com/mihnea-mihai/etylearn/blob/main/input/data.lite.jsonl" xlink:title="data.lite.jsonl">
<polygon fill="#f6f8fa" stroke="#d0d7de" points="157.5,-180 53.5,-180 53.5,-144 163.5,-144 163.5,-174 157.5,-180"/>
<polyline fill="none" stroke="#d0d7de" points="157.5,-180 157.5,-174 "/>
<polyline fill="none" stroke="#d0d7de" points="163.5,-174 157.5,-174 "/>
<text text-anchor="middle" x="108.5" y="-158.3" font-family="Helvetica,sans-Serif" font-size="14.00" fill="#000000">data.lite.jsonl</text>
</a>
</g>
</g>
<!-- build_lite -->
<g id="node11" class="node">
<title>build_lite</title>
<g id="a_node11"><a xlink:href="https://github.com/mihnea-mihai/etylearn/blob/main/etylearn.py" xlink:title="etylearn.py">
<path fill="#f6f8fa" stroke="#d0d7de" d="M144,-108C144,-108 73,-108 73,-108 67,-108 61,-102 61,-96 61,-96 61,-84 61,-84 61,-78 67,-72 73,-72 73,-72 144,-72 144,-72 150,-72 156,-78 156,-84 156,-84 156,-96 156,-96 156,-102 150,-108 144,-108"/>
<text text-anchor="middle" x="108.5" y="-86.3" font-family="Helvetica,sans-Serif" font-size="14.00" fill="#6e7781">etylearn.py</text>
</a>
</g>
</g>
<!-- data_lite&#45;&gt;build_lite -->
<g id="edge10" class="edge">
<title>data_lite&#45;&gt;build_lite</title>
<path fill="none" stroke="#57606a" d="M108.5,-143.7C108.5,-135.98 108.5,-126.71 108.5,-118.11"/>
<polygon fill="#57606a" stroke="#57606a" points="112,-118.1 108.5,-108.1 105,-118.1 112,-118.1"/>
</g>
<!-- etym_db -->
<g id="node5" class="node">
<title>etym_db</title>
<g id="a_node5"><a xlink:href="https://github.com/mihnea-mihai/etylearn/blob/main/input/etym.db" xlink:title="etym.db">
<path fill="#f6f8fa" stroke="#d0d7de" stroke-dasharray="5,2" d="M120.5,-320.73C120.5,-322.53 103.92,-324 83.5,-324 63.08,-324 46.5,-322.53 46.5,-320.73 46.5,-320.73 46.5,-291.27 46.5,-291.27 46.5,-289.47 63.08,-288 83.5,-288 103.92,-288 120.5,-289.47 120.5,-291.27 120.5,-291.27 120.5,-320.73 120.5,-320.73"/>
<path fill="none" stroke="#d0d7de" stroke-dasharray="5,2" d="M120.5,-320.73C120.5,-318.92 103.92,-317.45 83.5,-317.45 63.08,-317.45 46.5,-318.92 46.5,-320.73"/>
<text text-anchor="middle" x="83.5" y="-302.3" font-family="Helvetica,sans-Serif" font-size="14.00" fill="#6e7781">etym.db</text>
</a>
</g>
</g>
<!-- etym_db&#45;&gt;make_lite -->
<g id="edge8" class="edge">
<title>etym_db&#45;&gt;make_lite</title>
<path fill="none" stroke="#57606a" d="M104.56,-288.05C115.59,-279.18 129.28,-268.17 141.31,-258.48"/>
<polygon fill="#57606a" stroke="#57606a" points="143.74,-261.03 149.33,-252.03 139.35,-255.57 143.74,-261.03"/>
</g>
<!-- webapp -->
<g id="node12" class="node">
<title>webapp</title>
<g id="a_node12"><a xlink:href="https://github.com/mihnea-mihai/etylearn/blob/main/webapp.py" xlink:title="webapp.py">
<path fill="#f6f8fa" stroke="#d0d7de" d="M81,-252C81,-252 12,-252 12,-252 6,-252 0,-246 0,-240 0,-240 0,-228 0,-228 0,-222 6,-216 12,-216 12,-216 81,-216 81,-216 87,-216 93,-222 93,-228 93,-228 93,-240 93,-240 93,-246 87,-252 81,-252"/>
<text text-anchor="middle" x="46.5" y="-230.3" font-family="Helvetica,sans-Serif" font-size="14.00" fill="#6e7781">webapp.py</text>
</a>
</g>
</g>
<!-- etym_db&#45;&gt;webapp -->
<g id="edge13" class="edge">
<title>etym_db&#45;&gt;webapp</title>
<path fill="none" stroke="#57606a" d="M69.65,-278.8C66.63,-273.08 63.43,-267.03 60.4,-261.3"/>
<polygon fill="#57606a" stroke="#57606a" points="66.59,-280.49 74.35,-287.7 72.78,-277.22 66.59,-280.49"/>
<polygon fill="#57606a" stroke="#57606a" points="63.31,-259.31 55.54,-252.1 57.12,-262.58 63.31,-259.31"/>
</g>
<!-- etym_lite_db -->
<g id="node6" class="node">
<title>etym_lite_db</title>
<g id="a_node6"><a xlink:href="https://github.com/mihnea-mihai/etylearn/blob/main/input/etym.lite.db" xlink:title="etym.lite.db">
<path fill="#f6f8fa" stroke="#d0d7de" d="M158.5,-32.73C158.5,-34.53 136.09,-36 108.5,-36 80.91,-36 58.5,-34.53 58.5,-32.73 58.5,-32.73 58.5,-3.27 58.5,-3.27 58.5,-1.47 80.91,0 108.5,0 136.09,0 158.5,-1.47 158.5,-3.27 158.5,-3.27 158.5,-32.73 158.5,-32.73"/>
<path fill="none" stroke="#d0d7de" d="M158.5,-32.73C158.5,-30.92 136.09,-29.45 108.5,-29.45 80.91,-29.45 58.5,-30.92 58.5,-32.73"/>
<text text-anchor="middle" x="108.5" y="-14.3" font-family="Helvetica,sans-Serif" font-size="14.00" fill="#000000">etym.lite.db</text>
</a>
</g>
</g>
<!-- unzip_dump&#45;&gt;data_jsonl -->
<g id="edge2" class="edge">
<title>unzip_dump&#45;&gt;data_jsonl</title>
<path fill="none" stroke="#57606a" d="M126.5,-647.7C126.5,-639.98 126.5,-630.71 126.5,-622.11"/>
<polygon fill="#57606a" stroke="#57606a" points="130,-622.1 126.5,-612.1 123,-622.1 130,-622.1"/>
</g>
<!-- make_pruned&#45;&gt;data_pruned -->
<g id="edge4" class="edge">
<title>make_pruned&#45;&gt;data_pruned</title>
<path fill="none" stroke="#57606a" d="M126.5,-503.7C126.5,-495.98 126.5,-486.71 126.5,-478.11"/>
<polygon fill="#57606a" stroke="#57606a" points="130,-478.1 126.5,-468.1 123,-478.1 130,-478.1"/>
</g>
<!-- build_db&#45;&gt;etym_db -->
<g id="edge6" class="edge">
<title>build_db&#45;&gt;etym_db</title>
<path fill="none" stroke="#57606a" d="M83.5,-359.7C83.5,-351.98 83.5,-342.71 83.5,-334.11"/>
<polygon fill="#57606a" stroke="#57606a" points="87,-334.1 83.5,-324.1 80,-334.1 87,-334.1"/>
</g>
<!-- make_lite&#45;&gt;data_lite -->
<g id="edge9" class="edge">
<title>make_lite&#45;&gt;data_lite</title>
<path fill="none" stroke="#57606a" d="M155.17,-215.7C147.74,-207.3 138.68,-197.07 130.52,-187.86"/>
<polygon fill="#57606a" stroke="#57606a" points="132.9,-185.27 123.65,-180.1 127.66,-189.91 132.9,-185.27"/>
</g>
<!-- examples -->
<g id="node13" class="node">
<title>examples</title>
<g id="a_node13"><a xlink:href="https://github.com/mihnea-mihai/etylearn/tree/main/examples" xlink:title="examples/">
<polygon fill="#f6f8fa" stroke="#d0d7de" points="276.5,-180 273.5,-184 252.5,-184 249.5,-180 188.5,-180 188.5,-144 276.5,-144 276.5,-180"/>
<text text-anchor="middle" x="232.5" y="-158.3" font-family="Helvetica,sans-Serif" font-size="14.00" fill="#000000">examples/</text>
</a>
</g>
</g>
<!-- make_lite&#45;&gt;examples -->
<g id="edge12" class="edge">
<title>make_lite&#45;&gt;examples</title>
<path fill="none" stroke="#57606a" d="M185.83,-215.7C193.26,-207.3 202.32,-197.07 210.48,-187.86"/>
<polygon fill="#57606a" stroke="#57606a" points="213.34,-189.91 217.35,-180.1 208.1,-185.27 213.34,-189.91"/>
</g>
<!-- build_lite&#45;&gt;etym_lite_db -->
<g id="edge11" class="edge">
<title>build_lite&#45;&gt;etym_lite_db</title>
<path fill="none" stroke="#57606a" d="M108.5,-71.7C108.5,-63.98 108.5,-54.71 108.5,-46.11"/>
<polygon fill="#57606a" stroke="#57606a" points="112,-46.1 108.5,-36.1 105,-46.1 112,-46.1"/>
</g>
</g>
</svg>

<details>
<summary>Graphviz DOT source</summary>

```dot
digraph architecture {
    graph [rankdir=TB, bgcolor="transparent", pad="0.2", nodesep="0.35", ranksep="0.5"];
    node [shape=box, style="rounded,filled", fillcolor="#f6f8fa", color="#d0d7de", fontname="Helvetica", fontcolor="#000000"];
    edge [color="#57606a", fontname="Helvetica", fontsize=10];

    raw_gz [label="raw-wiktextract-data.jsonl.gz", shape=note, style="filled,dashed", fontcolor="#6e7781", URL="https://github.com/mihnea-mihai/etylearn/blob/main/input/raw-wiktextract-data.jsonl.gz"];
    data_jsonl [label="data.jsonl", shape=note, style="filled,dashed", fontcolor="#6e7781", URL="https://github.com/mihnea-mihai/etylearn/blob/main/input/data.jsonl"];
    data_pruned [label="data.pruned.jsonl", shape=note, style="filled,dashed", fontcolor="#6e7781", URL="https://github.com/mihnea-mihai/etylearn/blob/main/input/data.pruned.jsonl"];
    data_lite [label="data.lite.jsonl", shape=note, URL="https://github.com/mihnea-mihai/etylearn/blob/main/input/data.lite.jsonl"];
    etym_db [label="etym.db", shape=cylinder, style="filled,dashed", fontcolor="#6e7781", URL="https://github.com/mihnea-mihai/etylearn/blob/main/input/etym.db"];
    etym_lite_db [label="etym.lite.db", shape=cylinder, URL="https://github.com/mihnea-mihai/etylearn/blob/main/input/etym.lite.db"];

    unzip_dump [label="unzip_dump.py", fontcolor="#6e7781", URL="https://github.com/mihnea-mihai/etylearn/blob/main/unzip_dump.py"];
    make_pruned [label="make_pruned.py", fontcolor="#6e7781", URL="https://github.com/mihnea-mihai/etylearn/blob/main/make_pruned.py"];
    build_db [label="build_db.py", fontcolor="#6e7781", URL="https://github.com/mihnea-mihai/etylearn/blob/main/build_db.py"];
    make_lite [label="make_lite.py", fontcolor="#6e7781", URL="https://github.com/mihnea-mihai/etylearn/blob/main/make_lite.py"];
    build_lite [label="etylearn.py", fontcolor="#6e7781", URL="https://github.com/mihnea-mihai/etylearn/blob/main/etylearn.py"];
    webapp [label="webapp.py", fontcolor="#6e7781", URL="https://github.com/mihnea-mihai/etylearn/blob/main/webapp.py"];
    examples [label="examples/", shape=folder, URL="https://github.com/mihnea-mihai/etylearn/tree/main/examples"];

    raw_gz -> unzip_dump;
    unzip_dump -> data_jsonl;
    data_jsonl -> make_pruned;
    make_pruned -> data_pruned;
    data_pruned -> build_db;
    build_db -> etym_db;
    data_pruned -> make_lite;
    etym_db -> make_lite;
    make_lite -> data_lite;
    data_lite -> build_lite;
    build_lite -> etym_lite_db;
    make_lite -> examples;
    etym_db -> webapp [dir=both];
}
```

</details>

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
  one `.md` file per example with an absolute `main`-branch image URL and
  fenced DOT. SVG renderings are written to `examples/data/`. Install Graphviz
  from <https://graphviz.org/download/> if `dot -V` is unavailable.
- The webapp renders DOT in the browser with Viz.js (Graphviz compiled to
  WebAssembly) from a pinned CDN URL, so browser rendering needs internet
  access but the web server does not need Graphviz installed.
- `check_dot.py` compiles fenced DOT sources with Graphviz and validates
  inline SVG or the local `data/` SVG referenced by each Markdown page.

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
   that main/lite ancestry graphs, Markdown examples, and their `data/` SVG
   renderings are byte-identical, and only then publishes both files plus
   `examples/*`. The same sync runs automatically after a full `build_db.py`
   / `etylearn.py build` of `data.pruned.jsonl` (unless `--no-sync-lite` is
   passed).
