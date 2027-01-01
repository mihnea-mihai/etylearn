`raw-wiktextract-data.jsonl.gz` - Raw gzipped Wiktextract dump

`data.jsonl` - full Wiktextract dump, unzipped

`data.pruned.jsonl` - same dump, but where some fields were excluded

`data.lite.jsonl` - only a subset of entries, in the already pruned format

`etym.db` - database holding entries and edges - built from pruned jsonl

`etym.lite.db` - database valid only for the entries in `data.lite.jsonl`

`lang_inh_edges.csv` - language-family graph aggregated from the inh-family edges (built by build_lang_ancestors.py)

`lang_ancestors.csv` - per-language ancestor-language mapping with top/runner-up/margin support columns (built by build_lang_ancestors.py)
