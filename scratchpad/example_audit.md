# Trigger example graph audit

## Scope and method

Audited all 99 triggers in `triggers.json`. For each root, compared the rendered reduced ancestry graph with the root and ancestor `etymology_text` fields in the committed lite dump, inspected raw and reduced edges, and scanned terminal nodes and affix templates for explicit ancestry that the graph did not render.

The audit used `input/etym.lite.db`, `input/data.lite.jsonl`, and the committed `examples/*.md`. `scratchpad/audit_examples.py` regenerates the raw evidence report. Missing below means missing from the rendered graph, not proven absent from the unavailable full dump.

## Classification rule

- **OK:** no clear wrong parent/form/POS/relation and no explicit main-chain parent missing. Direct root shortcuts are acceptable when a root/der template or the root text supports them. Uncertainty alone is not a failure.
- **BAD:** a concrete contradiction, wrong sense/POS selection, malformed reference, suppletion modeled as ancestry, or explicit ancestry left unresolved in the rendered graph.

## Summary: 26 OK / 73 BAD

OK entries have `render: false` and `reason: "all good"`. BAD entries keep `render: true` and have a specific `reason`. This audit changes classification metadata only; it does not change graph construction or parser code.

Existing committed `examples/*.md` files are not regenerated in this cloud session. The next lite sync will skip/remove the OK examples and retain the BAD examples for further work.

## All triggers

| # | Trigger | Status | Render | Reason |
|---:|:---|:---|:---:|:---|
| 1 | mother (en) | BAD | true | The ‘dregs’ branch derives en:mother directly from gem-pro:*muþraz, skipping Middle Dutch modder; the text says the proposal is doubtful and modder is not known in this meaning. |
| 2 | father (en) | OK | false | all good |
| 3 | brother (en) | BAD | true | PIE *bʰréh₂tēr is decomposed into *bʰer- + *-éh₂ as fact, although the node text says none of the origin proposals is convincing. |
| 4 | sister (en) | BAD | true | en:sister has inherited parent enm:sistren, a plural/alternative form of suster, not an ancestor; the main text gives enm:suster. |
| 5 | water (en) | OK | false | all good |
| 6 | fire (en) | OK | false | all good |
| 7 | earth (en) | BAD | true | The PIE parent is *h₁er- ‘root’ although the root and gem-pro:*erþō texts give *h₁érteh₂ ‘earth’. |
| 8 | air (en) | BAD | true | The graph skips Proto-Hellenic *auhḗr between grc:ἀήρ and PIE *h₂ewsér, although the etymology tree and grc:ἀήρ text include it. |
| 9 | daughter (en) | OK | false | all good |
| 10 | son (en) | OK | false | all good |
| 11 | sun (en) | BAD | true | gem-pro:*sunnô derives directly from *sóh₂wl̥, omitting the oblique *sh₂wen- stem explicitly given in the text. |
| 12 | moon (en) | OK | false | all good |
| 13 | sky (en) | BAD | true | gem-pro:*skiwją links directly to PIE *(s)kewH-, skipping *skiwô although its own text says ‘From *skiwô’. |
| 14 | Mutter (de) | OK | false | all good |
| 15 | Vater (de) | OK | false | all good |
| 16 | Bruder (de) | BAD | true | PIE *bʰréh₂tēr is decomposed into *bʰer- + *-éh₂ as fact, although the node text says none of the origin proposals is convincing. |
| 17 | Schwester (de) | BAD | true | The text gives MHG swëster → OHG swëster; the graph links de:Schwester directly to goh:swester, omitting MHG swëster. |
| 18 | Wasser (de) | OK | false | all good |
| 19 | Feuer (de) | OK | false | all good |
| 20 | Erde (de) | BAD | true | The graph omits MHG ërde and derives gem-pro:*erþō from *h₁er- instead of the text’s *h₁érteh₂. |
| 21 | Luft (de) | BAD | true | The graph links de:Luft directly to gmw-pro:*luftu, omitting MHG and OHG luft; gem-pro:*luftuz also dead-ends before its stated PIE *lubʰ-tu-s ancestry. |
| 22 | Sonne (de) | BAD | true | gem-pro:*sunnô derives directly from *sóh₂wl̥, omitting the oblique *sh̥₂uén- stem explicitly given in the text. |
| 23 | Mond (de) | BAD | true | The text gives MHG māne → OHG māno; the graph links de:Mond directly to goh:mano, omitting MHG māne. |
| 24 | Himmel (de) | BAD | true | gem-pro:*himinaz is explicitly uncertain; the niche/rejected *ḱey- proposal receives the same inherited status as dominant *h₂éḱmō. |
| 25 | mamă (ro) | OK | false | all good |
| 26 | tată (ro) | BAD | true | The graph skips Proto-Italic *tata between la:tata and PIE *tata-; the root text gives PIE *tatás, not *tata-. |
| 27 | frate (ro) | BAD | true | ro:frate links directly to itc-pro:*frātēr while la:frater dead-ends, bypassing the stated Latin frāter → Proto-Italic chain; la:frater has a malformed/unresolved template. |
| 28 | soră (ro) | BAD | true | la:soror dead-ends although its own text continues through Proto-Italic *swezōr to PIE *swésōr; its parent template is malformed/unresolved. |
| 29 | apă (ro) | BAD | true | la:aqua links directly to PIE *h₂ékʷeh₂, skipping Proto-Italic *akʷā stated in la:aqua’s own text. |
| 30 | foc (ro) | BAD | true | Two uncertain PIE alternatives are shown as definite derivations from *bʰeh₂- and *dʰegʷʰ-, dropping the -der forms shown in the root etymology tree. |
| 31 | pământ (ro) | BAD | true | la:-mentum dead-ends despite explicit inheritance from Proto-Italic *-məntom and PIE *-mn̥tom, extended from *-mn̥. |
| 32 | aer (ro) | BAD | true | The graph skips Proto-Hellenic *auhḗr between grc:ἀήρ and PIE *h₂ewsér, although the etymology tree and grc:ἀήρ text include it. |
| 33 | soare (ro) | OK | false | all good |
| 34 | lună (ro) | OK | false | all good |
| 35 | cer (ro) | BAD | true | The PIE parent resolves to *kéh₂ilos [adj] although the root and itc-pro:*kailom texts give *kéh₂ilom / *kéh₂i-lom ‘whole’. |
| 36 | time (en) | BAD | true | The graph stops at gem-pro:*tīmô, omitting PWG *tīmō and PIE *dih₂-mon- / *deh₂y- stated in the root and *tīmô texts. |
| 37 | people (en) | BAD | true | en:people has form_of parent en:person [verb] ‘to personify/to man’ (source_id 41), not the noun ‘person’, pulling in unrelated persona/persono branches. |
| 38 | year (en) | OK | false | all good |
| 39 | way (en) | OK | false | all good |
| 40 | day (en) | OK | false | all good |
| 41 | work (en) | BAD | true | A direct inherited edge selects gmw-pro:*werk ‘rope/rope material’ (source_id 810) and gem-pro:*werką ‘rope/cord’ (source_id 577), adding a rope branch alongside the correct ‘work’ chain (source_id 809/576). |
| 42 | make (en) | BAD | true | The graph stops at gem-pro:*makaz and omits the stated PIE origins (*meh₂ǵ-, *meh₂ḱ-, or *meg-); *makaz itself calls its origin uncertain and only tentatively derives *meg-. |
| 43 | go (en) | BAD | true | enm:gon has derived parent ang:wendan, presenting the suppletive past-tense supplier as an ancestor and pulling in the windaną/wendʰ- chain. |
| 44 | good (en) | OK | false | all good |
| 45 | new (en) | BAD | true | en:new has inherited parents enm:neowe and ang:neowe whose glosses are ‘alternative form of …’; these variants dead-end instead of forming the stated ME→OE chain. |
| 46 | Zeit (de) | BAD | true | The graph skips PIE *dih₂tís between *tīdiz and *déh₂itis and omits *-tis from *déh₂itis = *deh₂y- + *-tis. |
| 47 | Jahr (de) | BAD | true | The text gives MHG jār → OHG jār; the graph links de:Jahr directly to goh:jar, omitting MHG jār. |
| 48 | Mensch (de) | BAD | true | The graph omits MHG mensche/mensch and PWG *mannisk, linking de:Mensch → goh:mennisko → gem-pro:*manniskaz directly. |
| 49 | Tag (de) | OK | false | all good |
| 50 | Land (de) | BAD | true | gem-pro:*landą has an explicit *lendʰ- + *-om decomposition, but the graph keeps only *lendʰ- and omits *-om. |
| 51 | machen (de) | BAD | true | The graph stops at gem-pro:*makaz and omits the stated PIE *mag- origin; *makaz itself calls its origin uncertain and only tentatively derives *meg-. |
| 52 | gehen (de) | BAD | true | gmh:gan gets goh:gangan as a derived/inherited parent although the text says the -ng- past forms are suppleted from gangan, not that gān descends from it. |
| 53 | sehen (de) | BAD | true | The text gives MHG sëhen → OHG sëhan; the graph links de:sehen directly to goh:sehan, omitting MHG sëhen. |
| 54 | gut (de) | OK | false | all good |
| 55 | groß (de) | BAD | true | The MHG parent resolves to gmh:groz [verb] (source_id 441), preterite of grieȥen ‘to grind’, not adjective grōȥ ‘great’, adding an unrelated grind branch. |
| 56 | timp (ro) | BAD | true | The shared la:tempus chain routes through itc-pro:*tempos to *ten-/*temh₁-, omitting the stated direct PIE *tempos parent and resolving the *temp- extension as *ten-; two proposed origins are presented as definite. |
| 57 | an (ro) | BAD | true | la:annus and itc-pro:*atnos both continue to PIE *h₂et-nó-s / *h₂et-, but the graph stops at itc-pro:*atnos. |
| 58 | om (ro) | BAD | true | The chain reaches ine-pro:*dʰéǵʰōm, which dead-ends despite its explicit *dʰeǵʰ- + *-ōm text/template. |
| 59 | zi (ro) | BAD | true | ro:zi links directly to PIE *dyḗws, skipping Classical Latin diēs/diem and Proto-Italic *djēm/*djous. |
| 60 | viață (ro) | BAD | true | Historical Vulgar Latin *vīvitia is unresolved/omitted; only the synchronic viu + -eață split is rendered. |
| 61 | face (ro) | BAD | true | la:facio links directly to PIE *dʰeh₁- while itc-pro:*fakjō dead-ends, instead of continuing through *fakjō to PIE *dʰh₁k-yé-ti. |
| 62 | merge (ro) | BAD | true | la:mergo links directly to PIE *mésgeti, skipping Proto-Italic *mezgō stated in la:mergo’s own text. |
| 63 | vedea (ro) | BAD | true | itc-pro:*widēō dead-ends instead of continuing to PIE *widéh₁yeti; la:video also has a direct *weyd- shortcut. |
| 64 | bun (ro) | BAD | true | ro:bun selects la:bonus [noun] ‘a good man/gentleman’ (source_id 198) instead of la:bonus [adj] ‘good’; the graph also skips explicitly stated Old Latin duenos and later duonus. |
| 65 | mare (ro) | BAD | true | The main text derives ro:mare from la:maiorem through Common Romanian *maure, which is omitted; the less likely la:marem theory is shown as an equal direct parent. |
| 66 | ár (is) | BAD | true | The root and Proto-Norse texts give PIE *yeh₁r-, but the graph continues through *yóh₁r̥ to *(H)yeh₁- and omits the direct *yeh₁r- derivation. |
| 67 | tími (is) | BAD | true | The graph stops at gem-pro:*tīmô, omitting root-text *tī- / *dī- and the *tīmô node’s own *dih₂-mon- / *deh₂y- chain. |
| 68 | maður (is) | BAD | true | The alternative *ǵʰmṓ branch reaches ine-pro:*dʰéǵʰōm, which dead-ends despite its explicit *dʰeǵʰ- + *-ōm decomposition. |
| 69 | dagur (is) | OK | false | all good |
| 70 | land (is) | BAD | true | gem-pro:*landą has an explicit *lendʰ- + *-om decomposition, but the graph keeps only *lendʰ- and omits *-om. |
| 71 | gera (is) | BAD | true | gem-pro:*garwijaną is explicitly *garwaz + *-janą, but the graph keeps only *garwaz and omits *-janą. |
| 72 | fara (is) | BAD | true | gem-pro:*faraną gets two PIE *per- parents, including source_id 626 ‘before, in front; first’; the fare template should select one root, and the root text writes *por-. |
| 73 | sjá (is) | OK | false | all good |
| 74 | góður (is) | BAD | true | non:góðr resolves to gem-pro:*batizô ‘better’ instead of the text’s *gōdaz ‘good’, adding comparative *bataz/*batiz branches. |
| 75 | stór (is) | OK | false | all good |
| 76 | temps (fr) | BAD | true | The shared la:tempus chain omits the stated direct PIE *tempos parent, resolves the *temp- extension as *ten-, and presents two proposed origins as definite. |
| 77 | an (fr) | BAD | true | la:annus and itc-pro:*atnos both continue to PIE *h₂et-nó-s / *h₂et-, but the graph stops at itc-pro:*atnos. |
| 78 | jour (fr) | BAD | true | fro:jor dead-ends instead of inheriting Late Latin diurnum; the la-lat:diurnum reference is unresolved. |
| 79 | homme (fr) | BAD | true | The chain reaches ine-pro:*dʰéǵʰōm, which dead-ends despite its explicit *dʰeǵʰ- + *-ōm decomposition. |
| 80 | vie (fr) | BAD | true | The graph omits older Old French viḍe and Vulgar Latin *vītam, linking fro:vie directly to la:vita instead of following the stated chain. |
| 81 | faire (fr) | BAD | true | la:facio links directly to PIE *dʰeh₁- while itc-pro:*fakjō dead-ends, instead of continuing through *fakjō to PIE *dʰh₁k-yé-ti. |
| 82 | aller (fr) | BAD | true | fro:aler dead-ends before Early Medieval Latin alāre (la-eme reference unresolved), while suppletive la:eo and la:vado are attached as direct parents of fr:aller. |
| 83 | voir (fr) | BAD | true | The graph omits earlier Old French vedeir; itc-pro:*widēō dead-ends before PIE *widéh₁yeti and la:video has a direct *weyd- shortcut. |
| 84 | bon (fr) | BAD | true | The graph links la:bonus directly to itc-pro:*dwenos, skipping explicitly stated Old Latin duenos and later duonus; the PIE roots are only possibilities in la:bonus’s text. |
| 85 | grand (fr) | BAD | true | la:grandis dead-ends before its stated Proto-Italic *grandis parent and shows two speculative PIE derivations as definite although its origin is left open. |
| 86 | tiempo (es) | BAD | true | The root tree gives direct PIE *tempos and *temp- + *h₁es-, but the graph routes through itc-pro:*tempos to *ten-/*temh₁-, omitting *tempos and resolving *temp- as *ten-. |
| 87 | año (es) | BAD | true | The root tree gives PIE *h₂et-nó-s → *h₂et-nom- and *h₂et-, but the graph stops at itc-pro:*atnos. |
| 88 | día (es) | BAD | true | osp:dia links directly to itc-pro:*djous, omitting Vulgar Latin *dia and the Classical Latin diēs reshaping stated in the text. |
| 89 | hombre (es) | BAD | true | The chain reaches ine-pro:*dʰéǵʰōm, which dead-ends despite its explicit *dʰeǵʰ- + *-ōm decomposition. |
| 90 | vida (es) | OK | false | all good |
| 91 | hacer (es) | BAD | true | la:facio links directly to PIE *dʰeh₁- while itc-pro:*fakjō dead-ends; the tree also omits *dʰeh₁k-, *-yéti, *dʰh₁kyéti, and *θakjō. |
| 92 | ir (es) | BAD | true | Suppletive la:sum and la:vado are direct inherited parents of es:ir; the /b/ branch uses la:vado ‘to ford’ (source_id 394) instead of ‘to go’ (source_id 393), and ser/andar suppletion is not represented. |
| 93 | ver (es) | BAD | true | itc-pro:*widēō dead-ends before PIE *widéh₁yeti; la:video has a direct *weyd- shortcut and the tree omits the stated suffix chain. |
| 94 | bueno (es) | BAD | true | The graph links la:bonus directly to itc-pro:*dwenos, skipping explicitly stated Old Latin duenos and later duonus; the PIE roots are only possibilities in la:bonus’s text. |
| 95 | grande (es) | BAD | true | The root text explicitly says ‘ultimately of unknown origin’, but the graph shows definite *gʰer-/*gʷʰrendʰ- derivations and omits Proto-Italic *grandis. |
| 96 | barn (is) | OK | false | all good |
| 97 | window (en) | BAD | true | The modern compound branch selects en:wind [verb], treats plural enm:eyen as an ancestor of en:eye, and the Old Norse wind branch falls into a verb/adjective form_of cycle instead of noun vindr. |
| 98 | vind (nn) | OK | false | all good |
| 99 | modren (enm) | OK | false | all good |

## Recurring root causes

- Flat `inh`/`der` templates create direct shortcuts past stated intermediates (for example MHG stages, Old Latin duenos/duonus, and Proto-Italic forms).
- Arg3 versus arg4/alternate-form resolution selects wrong roots or forms (*h₁er-, *kéh₂ilos, *dʰeh₁-, *ten-).
- `form_of` disambiguation selects wrong POS/senses (people, bun, groß, window).
- Suppletion is modeled as ordinary ancestry (go, gehen, aller, ir).
- Malformed or variety-code references leave dead ends (la:frater, la:soror, la-lat:diurnum, la-eme:alāre, Vulgar Latin *vīvitia).
- Speculative or unknown origins are rendered as definite (mother, brother/Bruder, Himmel, grand/grande, foc).

## Judgment calls for OK entries

- **father / Vater:** *peh₂- + *-tḗr is one stated possibility; the nursery alternative is not encoded.
- **fire / Feuer:** the *péh₂wr̥ suffix analysis is uncertain; the graph shows the -wr̥ alternative and the main chain is intact. The regularised *fuïr variant is not treated as a required intermediate.
- **mamă:** la:mamma is uncertain between native onomatopoeia and Greek borrowing; the graph shows the documented Greek alternative.
- **year:** *(H)yeh₁- is only Beekes’ possible derivation, but a direct derived edge exists.
- **way:** the direct *weǵʰ- root relation is explicit in text/template; the alternative *weganą analysis is not encoded.
- **stór, barn:** direct root relations have explicit root templates; intermediate derived forms are not shown.
- **vida:** a direct ultimate *gʷeyh₃- relation exists; the possible *gʷih₃wo-teh₂ alternative is not encoded.
- **Mutter, modren:** *méh₂tēr origin is uncertain; the graph shows the suffix alternative and the main chain is intact.
- **lună:** surface analysis lūx + -na is explicit in la:luna’s text and the historical chain is also present.
- **moon:** the root is a name/alternative-case entry, but the displayed chain matches its etymology_text.
- **soare:** the exact reconstruction is disputed in la:sol, but the direct *sóh₂wl̥ template/text supports the displayed edge.

These notes mean “all good” is a graph/source consistency judgment, not a claim that the underlying etymology is certain or that every alternative theory is encoded.
