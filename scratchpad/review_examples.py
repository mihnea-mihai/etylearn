#!/usr/bin/env python3
"""Apply and report the manual audit of all trigger example graphs."""

import argparse
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import logsetup

logger = logging.getLogger(__name__)

TRIGGERS_PATH = ROOT / "triggers.json"
REPORT_PATH = ROOT / "scratchpad" / "example_audit.md"

OK = {
    ("father", "en"),
    ("water", "en"),
    ("fire", "en"),
    ("daughter", "en"),
    ("son", "en"),
    ("moon", "en"),
    ("Mutter", "de"),
    ("Vater", "de"),
    ("Wasser", "de"),
    ("Feuer", "de"),
    ("mamă", "ro"),
    ("soare", "ro"),
    ("lună", "ro"),
    ("year", "en"),
    ("way", "en"),
    ("day", "en"),
    ("good", "en"),
    ("Tag", "de"),
    ("gut", "de"),
    ("dagur", "is"),
    ("sjá", "is"),
    ("stór", "is"),
    ("vida", "es"),
    ("barn", "is"),
    ("vind", "nn"),
    ("modren", "enm"),
}

BAD = {
    ("mother", "en"): "The ‘dregs’ branch derives en:mother directly from gem-pro:*muþraz, skipping Middle Dutch modder; the text says the proposal is doubtful and modder is not known in this meaning.",
    ("brother", "en"): "PIE *bʰréh₂tēr is decomposed into *bʰer- + *-éh₂ as fact, although the node text says none of the origin proposals is convincing.",
    ("sister", "en"): "en:sister has inherited parent enm:sistren, a plural/alternative form of suster, not an ancestor; the main text gives enm:suster.",
    ("earth", "en"): "The PIE parent is *h₁er- ‘root’ although the root and gem-pro:*erþō texts give *h₁érteh₂ ‘earth’.",
    ("air", "en"): "The graph skips Proto-Hellenic *auhḗr between grc:ἀήρ and PIE *h₂ewsér, although the etymology tree and grc:ἀήρ text include it.",
    ("sun", "en"): "gem-pro:*sunnô derives directly from *sóh₂wl̥, omitting the oblique *sh₂wen- stem explicitly given in the text.",
    ("sky", "en"): "gem-pro:*skiwją links directly to PIE *(s)kewH-, skipping *skiwô although its own text says ‘From *skiwô’.",
    ("Bruder", "de"): "PIE *bʰréh₂tēr is decomposed into *bʰer- + *-éh₂ as fact, although the node text says none of the origin proposals is convincing.",
    ("Schwester", "de"): "The text gives MHG swëster → OHG swëster; the graph links de:Schwester directly to goh:swester, omitting MHG swëster.",
    ("Erde", "de"): "The graph omits MHG ërde and derives gem-pro:*erþō from *h₁er- instead of the text’s *h₁érteh₂.",
    ("Luft", "de"): "The graph links de:Luft directly to gmw-pro:*luftu, omitting MHG and OHG luft; gem-pro:*luftuz also dead-ends before its stated PIE *lubʰ-tu-s ancestry.",
    ("Sonne", "de"): "gem-pro:*sunnô derives directly from *sóh₂wl̥, omitting the oblique *sh̥₂uén- stem explicitly given in the text.",
    ("Mond", "de"): "The text gives MHG māne → OHG māno; the graph links de:Mond directly to goh:mano, omitting MHG māne.",
    ("Himmel", "de"): "gem-pro:*himinaz is explicitly uncertain; the niche/rejected *ḱey- proposal receives the same inherited status as dominant *h₂éḱmō.",
    ("tată", "ro"): "The graph skips Proto-Italic *tata between la:tata and PIE *tata-; the root text gives PIE *tatás, not *tata-.",
    ("frate", "ro"): "ro:frate links directly to itc-pro:*frātēr while la:frater dead-ends, bypassing the stated Latin frāter → Proto-Italic chain; la:frater has a malformed/unresolved template.",
    ("soră", "ro"): "la:soror dead-ends although its own text continues through Proto-Italic *swezōr to PIE *swésōr; its parent template is malformed/unresolved.",
    ("apă", "ro"): "la:aqua links directly to PIE *h₂ékʷeh₂, skipping Proto-Italic *akʷā stated in la:aqua’s own text.",
    ("foc", "ro"): "Two uncertain PIE alternatives are shown as definite derivations from *bʰeh₂- and *dʰegʷʰ-, dropping the -der forms shown in the root etymology tree.",
    ("pământ", "ro"): "la:-mentum dead-ends despite explicit inheritance from Proto-Italic *-məntom and PIE *-mn̥tom, extended from *-mn̥.",
    ("aer", "ro"): "The graph skips Proto-Hellenic *auhḗr between grc:ἀήρ and PIE *h₂ewsér, although the etymology tree and grc:ἀήρ text include it.",
    ("cer", "ro"): "The PIE parent resolves to *kéh₂ilos [adj] although the root and itc-pro:*kailom texts give *kéh₂ilom / *kéh₂i-lom ‘whole’.",
    ("time", "en"): "The graph stops at gem-pro:*tīmô, omitting PWG *tīmō and PIE *dih₂-mon- / *deh₂y- stated in the root and *tīmô texts.",
    ("people", "en"): "en:people has form_of parent en:person [verb] ‘to personify/to man’ (source_id 41), not the noun ‘person’, pulling in unrelated persona/persono branches.",
    ("work", "en"): "A direct inherited edge selects gmw-pro:*werk ‘rope/rope material’ (source_id 810) and gem-pro:*werką ‘rope/cord’ (source_id 577), adding a rope branch alongside the correct ‘work’ chain (source_id 809/576).",
    ("make", "en"): "The graph stops at gem-pro:*makaz and omits the stated PIE origins (*meh₂ǵ-, *meh₂ḱ-, or *meg-); *makaz itself calls its origin uncertain and only tentatively derives *meg-.",
    ("go", "en"): "enm:gon has derived parent ang:wendan, presenting the suppletive past-tense supplier as an ancestor and pulling in the windaną/wendʰ- chain.",
    ("new", "en"): "en:new has inherited parents enm:neowe and ang:neowe whose glosses are ‘alternative form of …’; these variants dead-end instead of forming the stated ME→OE chain.",
    ("Zeit", "de"): "The graph skips PIE *dih₂tís between *tīdiz and *déh₂itis and omits *-tis from *déh₂itis = *deh₂y- + *-tis.",
    ("Jahr", "de"): "The text gives MHG jār → OHG jār; the graph links de:Jahr directly to goh:jar, omitting MHG jār.",
    ("Mensch", "de"): "The graph omits MHG mensche/mensch and PWG *mannisk, linking de:Mensch → goh:mennisko → gem-pro:*manniskaz directly.",
    ("Land", "de"): "gem-pro:*landą has an explicit *lendʰ- + *-om decomposition, but the graph keeps only *lendʰ- and omits *-om.",
    ("machen", "de"): "The graph stops at gem-pro:*makaz and omits the stated PIE *mag- origin; *makaz itself calls its origin uncertain and only tentatively derives *meg-.",
    ("gehen", "de"): "gmh:gan gets goh:gangan as a derived/inherited parent although the text says the -ng- past forms are suppleted from gangan, not that gān descends from it.",
    ("sehen", "de"): "The text gives MHG sëhen → OHG sëhan; the graph links de:sehen directly to goh:sehan, omitting MHG sëhen.",
    ("groß", "de"): "The MHG parent resolves to gmh:groz [verb] (source_id 441), preterite of grieȥen ‘to grind’, not adjective grōȥ ‘great’, adding an unrelated grind branch.",
    ("timp", "ro"): "The shared la:tempus chain routes through itc-pro:*tempos to *ten-/*temh₁-, omitting the stated direct PIE *tempos parent and resolving the *temp- extension as *ten-; two proposed origins are presented as definite.",
    ("an", "ro"): "la:annus and itc-pro:*atnos both continue to PIE *h₂et-nó-s / *h₂et-, but the graph stops at itc-pro:*atnos.",
    ("om", "ro"): "The chain reaches ine-pro:*dʰéǵʰōm, which dead-ends despite its explicit *dʰeǵʰ- + *-ōm text/template.",
    ("zi", "ro"): "ro:zi links directly to PIE *dyḗws, skipping Classical Latin diēs/diem and Proto-Italic *djēm/*djous.",
    ("viață", "ro"): "Historical Vulgar Latin *vīvitia is unresolved/omitted; only the synchronic viu + -eață split is rendered.",
    ("face", "ro"): "la:facio links directly to PIE *dʰeh₁- while itc-pro:*fakjō dead-ends, instead of continuing through *fakjō to PIE *dʰh₁k-yé-ti.",
    ("merge", "ro"): "la:mergo links directly to PIE *mésgeti, skipping Proto-Italic *mezgō stated in la:mergo’s own text.",
    ("vedea", "ro"): "itc-pro:*widēō dead-ends instead of continuing to PIE *widéh₁yeti; la:video also has a direct *weyd- shortcut.",
    ("bun", "ro"): "ro:bun selects la:bonus [noun] ‘a good man/gentleman’ (source_id 198) instead of la:bonus [adj] ‘good’; the graph also skips explicitly stated Old Latin duenos and later duonus.",
    ("mare", "ro"): "The main text derives ro:mare from la:maiorem through Common Romanian *maure, which is omitted; the less likely la:marem theory is shown as an equal direct parent.",
    ("ár", "is"): "The root and Proto-Norse texts give PIE *yeh₁r-, but the graph continues through *yóh₁r̥ to *(H)yeh₁- and omits the direct *yeh₁r- derivation.",
    ("tími", "is"): "The graph stops at gem-pro:*tīmô, omitting root-text *tī- / *dī- and the *tīmô node’s own *dih₂-mon- / *deh₂y- chain.",
    ("maður", "is"): "The alternative *ǵʰmṓ branch reaches ine-pro:*dʰéǵʰōm, which dead-ends despite its explicit *dʰeǵʰ- + *-ōm decomposition.",
    ("land", "is"): "gem-pro:*landą has an explicit *lendʰ- + *-om decomposition, but the graph keeps only *lendʰ- and omits *-om.",
    ("gera", "is"): "gem-pro:*garwijaną is explicitly *garwaz + *-janą, but the graph keeps only *garwaz and omits *-janą.",
    ("fara", "is"): "gem-pro:*faraną gets two PIE *per- parents, including source_id 626 ‘before, in front; first’; the fare template should select one root, and the root text writes *por-.",
    ("góður", "is"): "non:góðr resolves to gem-pro:*batizô ‘better’ instead of the text’s *gōdaz ‘good’, adding comparative *bataz/*batiz branches.",
    ("temps", "fr"): "The shared la:tempus chain omits the stated direct PIE *tempos parent, resolves the *temp- extension as *ten-, and presents two proposed origins as definite.",
    ("an", "fr"): "la:annus and itc-pro:*atnos both continue to PIE *h₂et-nó-s / *h₂et-, but the graph stops at itc-pro:*atnos.",
    ("jour", "fr"): "fro:jor dead-ends instead of inheriting Late Latin diurnum; the la-lat:diurnum reference is unresolved.",
    ("homme", "fr"): "The chain reaches ine-pro:*dʰéǵʰōm, which dead-ends despite its explicit *dʰeǵʰ- + *-ōm decomposition.",
    ("vie", "fr"): "The graph omits older Old French viḍe and Vulgar Latin *vītam, linking fro:vie directly to la:vita instead of following the stated chain.",
    ("faire", "fr"): "la:facio links directly to PIE *dʰeh₁- while itc-pro:*fakjō dead-ends, instead of continuing through *fakjō to PIE *dʰh₁k-yé-ti.",
    ("aller", "fr"): "fro:aler dead-ends before Early Medieval Latin alāre (la-eme reference unresolved), while suppletive la:eo and la:vado are attached as direct parents of fr:aller.",
    ("voir", "fr"): "The graph omits earlier Old French vedeir; itc-pro:*widēō dead-ends before PIE *widéh₁yeti and la:video has a direct *weyd- shortcut.",
    ("bon", "fr"): "The graph links la:bonus directly to itc-pro:*dwenos, skipping explicitly stated Old Latin duenos and later duonus; the PIE roots are only possibilities in la:bonus’s text.",
    ("grand", "fr"): "la:grandis dead-ends before its stated Proto-Italic *grandis parent and shows two speculative PIE derivations as definite although its origin is left open.",
    ("tiempo", "es"): "The root tree gives direct PIE *tempos and *temp- + *h₁es-, but the graph routes through itc-pro:*tempos to *ten-/*temh₁-, omitting *tempos and resolving *temp- as *ten-.",
    ("año", "es"): "The root tree gives PIE *h₂et-nó-s → *h₂et-nom- and *h₂et-, but the graph stops at itc-pro:*atnos.",
    ("día", "es"): "osp:dia links directly to itc-pro:*djous, omitting Vulgar Latin *dia and the Classical Latin diēs reshaping stated in the text.",
    ("hombre", "es"): "The chain reaches ine-pro:*dʰéǵʰōm, which dead-ends despite its explicit *dʰeǵʰ- + *-ōm decomposition.",
    ("hacer", "es"): "la:facio links directly to PIE *dʰeh₁- while itc-pro:*fakjō dead-ends; the tree also omits *dʰeh₁k-, *-yéti, *dʰh₁kyéti, and *θakjō.",
    ("ir", "es"): "Suppletive la:sum and la:vado are direct inherited parents of es:ir; the /b/ branch uses la:vado ‘to ford’ (source_id 394) instead of ‘to go’ (source_id 393), and ser/andar suppletion is not represented.",
    ("ver", "es"): "itc-pro:*widēō dead-ends before PIE *widéh₁yeti; la:video has a direct *weyd- shortcut and the tree omits the stated suffix chain.",
    ("bueno", "es"): "The graph links la:bonus directly to itc-pro:*dwenos, skipping explicitly stated Old Latin duenos and later duonus; the PIE roots are only possibilities in la:bonus’s text.",
    ("grande", "es"): "The root text explicitly says ‘ultimately of unknown origin’, but the graph shows definite *gʰer-/*gʷʰrendʰ- derivations and omits Proto-Italic *grandis.",
    ("window", "en"): "The modern compound branch selects en:wind [verb], treats plural enm:eyen as an ancestor of en:eye, and the Old Norse wind branch falls into a verb/adjective form_of cycle instead of noun vindr.",
}

JUDGMENT_CALLS = [
    "**father / Vater:** *peh₂- + *-tḗr is one stated possibility; the nursery alternative is not encoded.",
    "**fire / Feuer:** the *péh₂wr̥ suffix analysis is uncertain; the graph shows the -wr̥ alternative and the main chain is intact. The regularised *fuïr variant is not treated as a required intermediate.",
    "**mamă:** la:mamma is uncertain between native onomatopoeia and Greek borrowing; the graph shows the documented Greek alternative.",
    "**year:** *(H)yeh₁- is only Beekes’ possible derivation, but a direct derived edge exists.",
    "**way:** the direct *weǵʰ- root relation is explicit in text/template; the alternative *weganą analysis is not encoded.",
    "**stór, barn:** direct root relations have explicit root templates; intermediate derived forms are not shown.",
    "**vida:** a direct ultimate *gʷeyh₃- relation exists; the possible *gʷih₃wo-teh₂ alternative is not encoded.",
    "**Mutter, modren:** *méh₂tēr origin is uncertain; the graph shows the suffix alternative and the main chain is intact.",
    "**lună:** surface analysis lūx + -na is explicit in la:luna’s text and the historical chain is also present.",
    "**moon:** the root is a name/alternative-case entry, but the displayed chain matches its etymology_text.",
    "**soare:** the exact reconstruction is disputed in la:sol, but the direct *sóh₂wl̥ template/text supports the displayed edge.",
]

RECURRING_ISSUES = [
    "Flat `inh`/`der` templates create direct shortcuts past stated intermediates (for example MHG stages, Old Latin duenos/duonus, and Proto-Italic forms).",
    "Arg3 versus arg4/alternate-form resolution selects wrong roots or forms (*h₁er-, *kéh₂ilos, *dʰeh₁-, *ten-).",
    "`form_of` disambiguation selects wrong POS/senses (people, bun, groß, window).",
    "Suppletion is modeled as ordinary ancestry (go, gehen, aller, ir).",
    "Malformed or variety-code references leave dead ends (la:frater, la:soror, la-lat:diurnum, la-eme:alāre, Vulgar Latin *vīvitia).",
    "Speculative or unknown origins are rendered as definite (mother, brother/Bruder, Himmel, grand/grande, foc).",
]


def key(entry):
    return entry["word"], entry["lang"]


def render_report(triggers):
    lines = [
        "# Trigger example graph audit",
        "",
        "## Scope and method",
        "",
        f"Audited all {len(triggers)} triggers in `triggers.json`. For each root, compared the rendered reduced ancestry graph with the root and ancestor `etymology_text` fields in the committed lite dump, inspected raw and reduced edges, and scanned terminal nodes and affix templates for explicit ancestry that the graph did not render.",
        "",
        "The audit used `input/etym.lite.db`, `input/data.lite.jsonl`, and the committed `examples/*.md`. `scratchpad/audit_examples.py` regenerates the raw evidence report. Missing below means missing from the rendered graph, not proven absent from the unavailable full dump.",
        "",
        "## Classification rule",
        "",
        "- **OK:** no clear wrong parent/form/POS/relation and no explicit main-chain parent missing. Direct root shortcuts are acceptable when a root/der template or the root text supports them. Uncertainty alone is not a failure.",
        "- **BAD:** a concrete contradiction, wrong sense/POS selection, malformed reference, suppletion modeled as ancestry, or explicit ancestry left unresolved in the rendered graph.",
        "",
        f"## Summary: {len(OK)} OK / {len(BAD)} BAD",
        "",
        "OK entries have `render: false` and `reason: \"all good\"`. BAD entries keep `render: true` and have a specific `reason`. This audit changes classification metadata only; it does not change graph construction or parser code.",
        "",
        "Existing committed `examples/*.md` files are not regenerated in this cloud session. The next lite sync will skip/remove the OK examples and retain the BAD examples for further work.",
        "",
        "## All triggers",
        "",
        "| # | Trigger | Status | Render | Reason |",
        "|---:|:---|:---|:---:|:---|",
    ]
    for index, entry in enumerate(triggers, 1):
        k = key(entry)
        status = "OK" if k in OK else "BAD"
        reason = "all good" if k in OK else BAD[k]
        label = f"{entry['word']} ({entry['lang']})"
        lines.append(f"| {index} | {label} | {status} | {str(entry['render']).lower()} | {reason} |")
    lines.extend(["", "## Recurring root causes", ""])
    lines.extend(f"- {issue}" for issue in RECURRING_ISSUES)
    lines.extend(["", "## Judgment calls for OK entries", ""])
    lines.extend(f"- {note}" for note in JUDGMENT_CALLS)
    lines.extend([
        "",
        "These notes mean “all good” is a graph/source consistency judgment, not a claim that the underlying etymology is certain or that every alternative theory is encoded.",
        "",
    ])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="write triggers.json and the audit report")
    args = parser.parse_args()
    logsetup.setup_logging()

    triggers = json.loads(TRIGGERS_PATH.read_text(encoding="utf-8"))
    keys = [key(entry) for entry in triggers]
    assert len(keys) == len(set(keys)) == 99, f"expected 99 unique triggers, got {len(keys)}"
    assert not (OK & BAD.keys()), f"overlap: {sorted(OK & BAD.keys())}"
    assert set(keys) == OK | BAD.keys(), (
        f"classification mismatch; missing={set(keys) - OK - BAD.keys()}, "
        f"extra={(OK | BAD.keys()) - set(keys)}"
    )
    assert len(OK) == 26 and len(BAD) == 73, (len(OK), len(BAD))

    for entry in triggers:
        k = key(entry)
        if k in OK:
            entry["render"] = False
            entry["reason"] = "all good"
        else:
            entry["render"] = True
            entry["reason"] = BAD[k]

    assert sum(not entry["render"] for entry in triggers) == 26
    assert sum(entry["render"] for entry in triggers) == 73
    assert all(entry["reason"] for entry in triggers)

    report = render_report(triggers)
    if args.apply:
        TRIGGERS_PATH.write_text(json.dumps(triggers, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        REPORT_PATH.write_text(report, encoding="utf-8")
        logger.info("Applied example audit: %d OK, %d BAD; wrote %s", len(OK), len(BAD), REPORT_PATH)
    else:
        print(report)
    print(f"Validated {len(triggers)} triggers: {len(OK)} OK, {len(BAD)} BAD")


if __name__ == "__main__":
    main()
