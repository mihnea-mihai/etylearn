`raw-wiktextract-data.jsonl.gz` - Raw gzipped Wiktextract dump

`data.jsonl` - full Wiktextract dump, unzipped

`data.pruned.jsonl` - same dump, but where some fields were excluded

`data.lite.jsonl` - only a subset of entries, in the already pruned format

`etym.db` - database holding entries and edges - built from pruned jsonl

`etym.lite.db` - database valid only for the entries in `data.lite.jsonl`
