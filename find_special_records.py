"""Find and print the full shape of special records in input/data.jsonl:
redirect records (have 'title'), records lacking 'pos', and records with
rare top-level fields ('alt_of'). Prints to logs/special_records.txt.
Scans the whole file; run in background."""
import json

OUT = "logs/special_records.txt"

def main():
    n = 0
    found = {"redirect": 0, "nopos": 0, "alt_of": 0}
    limits = {"redirect": 3, "nopos": 5, "alt_of": 2}
    with open("input/data.jsonl", encoding="utf-8") as f, \
         open(OUT, "w", encoding="utf-8") as out:
        for line in f:
            n += 1
            rec = json.loads(line)
            kinds = []
            if "title" in rec:
                kinds.append("redirect")
            if "pos" not in rec:
                kinds.append("nopos")
            if "alt_of" in rec:
                kinds.append("alt_of")
            for k in kinds:
                if found[k] < limits[k]:
                    found[k] += 1
                    out.write(f"=== {k} record #{n} ===\n")
                    out.write(json.dumps(rec, ensure_ascii=False, indent=1)[:3000])
                    out.write("\n\n")
                    out.flush()
            if n % 2000000 == 0:
                out.write(f"... progress {n}, found {found}\n")
                out.flush()
            if all(found[k] >= limits[k] for k in found):
                out.write(f"all found by record {n}\n")
                break
        out.write(f"done at record {n}, found {found}\n")
    print("done", n, found)

if __name__ == "__main__":
    main()
