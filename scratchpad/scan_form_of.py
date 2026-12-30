"""Survey form_of usage in the full pruned dump (run as background process).

Counts, without loading data into the agent context:
- lines with any form_of (sense-level or word-level)
- sense-level form_of grouped by gloss pattern (first two words, lowercased)
- word-level form_of count
- 'collective of' senses: count + up to 30 samples
- whether ine-pro 'wédr̥' / 'wódr̥' exist as entries
Output: scratchpad/form_of_full_survey.txt
"""
import json
import re
import sys
from collections import Counter

PRUNED = 'input/data.pruned.jsonl'
OUT = 'scratchpad/form_of_full_survey.txt'

pattern_counts = Counter()
collective_samples = []
collective_count = 0
sense_form_of_lines = 0
word_level_lines = 0
total_lines = 0
wedr_exists = False
wodr_exists = False

out = open(OUT, 'w', encoding='utf-8')

with open(PRUNED, encoding='utf-8') as f:
    for line in f:
        total_lines += 1
        if '"form_of"' not in line and 'wédr̥' not in line and 'wódr̥' not in line:
            continue
        if '"word": "wédr̥"' in line:
            wedr_exists = True
        if '"word": "wódr̥"' in line:
            wodr_exists = True
        if '"form_of"' not in line:
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        lang = obj.get('lang_code')
        word = obj.get('word')
        hit = False
        for s in obj.get('senses') or []:
            if not isinstance(s, dict):
                continue
            fo = s.get('form_of')
            if not fo:
                continue
            hit = True
            glosses = [g for g in (s.get('glosses') or []) if isinstance(g, str)]
            gloss = '; '.join(glosses).strip()
            low = gloss.lower()
            m = re.match(r"([a-z\-]+(?: [a-z\-]+)?)", low)
            key = m.group(1) if m else '(no gloss)'
            pattern_counts[key] += 1
            if low.startswith('collective of'):
                collective_count += 1
                if len(collective_samples) < 30:
                    targets = [x.get('word') for x in fo if isinstance(x, dict)]
                    collective_samples.append(f'{lang} {word} | {gloss[:100]} -> {targets}')
        if hit:
            sense_form_of_lines += 1
        if obj.get('form_of'):
            word_level_lines += 1

out.write(f'total lines scanned: {total_lines}\n')
out.write(f'lines with sense-level form_of: {sense_form_of_lines}\n')
out.write(f'lines with word-level form_of: {word_level_lines}\n')
out.write(f"ine-pro entry 'wédr̥' exists: {wedr_exists}\n")
out.write(f"ine-pro entry 'wódr̥' exists: {wodr_exists}\n")
out.write(f"'collective of' senses: {collective_count}\n\n")
out.write('--- collective of samples ---\n')
for s in collective_samples:
    out.write(s + '\n')
out.write('\n--- top 40 gloss patterns (first two words) for sense-level form_of ---\n')
for key, n in pattern_counts.most_common(40):
    out.write(f'{n}\t{key}\n')
out.close()
print('scan complete', file=sys.stderr)
