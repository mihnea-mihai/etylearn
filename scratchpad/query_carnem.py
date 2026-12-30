import sys
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, ".")
import etylearn

# Real candidates for la:carnem -> 'carō' (normalized 'caro'), from input/etym.db
cands = [
    (182590, 'noun', '1. flesh, meat of an animal; 2. flesh, meat of an animal; 3. flesh of the human body, as the seat of the passions; 4. pulp of a fruit; 5. soft part of a precious stone; 6. richness of discourse', '', False),
    (182591, 'noun', 'dative/ablative singular of caros', '', True),
    (182592, 'adj', 'dative/ablative masculine/neuter singular of cārus', '', True),
]
child_gloss = 'accusative singular of carō'
edge_gloss = 'accusative singular of carō'

print("old path (rel=''):", etylearn._disambiguate_at_build(
    cands, '', child_gloss, 'noun', edge_gloss, ''))
print("new path (rel='form_of'):", etylearn._disambiguate_at_build(
    cands, '', child_gloss, 'noun', edge_gloss, 'form_of'))
for c in cands:
    print(c[0], "sim=", round(etylearn.gloss_similarity(child_gloss, c[2]), 3))
