"""ATS evaluation v2: read the CV the way an applicant tracking system does. 0 LLM token.

Simulates documented ATS practices (text parsing, literal keyword search, screening
questions) without claiming to reproduce any vendor's proprietary ranking:
1. readability: can a parser read text, sections, contacts and dates?
2. keywords, on the CV RESULT of /cv/extract (no re-extraction), two independent
   indicators: lexical (the offer's literal words) and normalized (same skill, any wording);
3. eligibility: hard criteria only; a keyword absent from the CV is 'to verify', never a
   rejection (app/ats/eligibility.py);
4. language and technology spelling, on the document's text.
Weights and thresholds are CareerMatch choices, not industry standards.
"""

import re

from app.ats.eligibility import screen
from app.ats.keywords import cv_items, keyword_results
from app.ats.models import (
    ATS_VERSION,
    AtsReport,
    AtsScores,
    Eligibility,
    KeywordResult,
    ParsingCheck,
)
from app.ats.spelling import detect_language, language_issues, technology_spelling
from app.documents.layout import LayoutLine
from app.extraction.models import LlmExtraction
from app.offers.models import OfferProfile

PENALTY = {"ok": 0, "info": 0, "warning": 10, "error": 30}
KEYWORD_WEIGHT = {"mandatory": 2.0, "optional": 1.0, "mentioned": 0.5}
PRIVATE_USE = re.compile("[-]")  # icon fonts: unreadable for a parser


def parsing_checks(extraction: LlmExtraction, lines: list[LayoutLine]) -> list[ParsingCheck]:
    profile = extraction.profile
    checks: list[ParsingCheck] = []
    text = "\n".join(line.text for line in lines)
    letters = sum(c.isalnum() for c in text)
    checks.append(
        ParsingCheck(
            id="texte_extractible",
            status="ok" if letters >= 300 else "error",
            message=(
                "Le texte du CV est lisible par un logiciel."
                if letters >= 300
                else "Très peu de texte lisible : le CV est peut-être une image (scan, export "
                "graphique). Un ATS n'y trouverait presque rien."
            ),
        )
    )
    broken = [line.id for line in lines if "�" in line.text]
    if broken:
        checks.append(
            ParsingCheck(
                id="caracteres_illisibles",
                status="warning",
                message="Certains caractères sont illisibles (police mal intégrée au PDF).",
                evidence=broken[:5],
            )
        )
    icons = [line.id for line in lines if PRIVATE_USE.search(line.text)]
    if icons:
        checks.append(
            ParsingCheck(
                id="icones",
                status="warning",
                message="Des icônes (police d'icônes) sont lues comme des caractères inconnus. "
                "Préférez des libellés texte : « E-mail : », « Téléphone : ».",
                evidence=icons[:5],
            )
        )
    columns = any(line.column == 1 for line in lines)
    checks.append(
        ParsingCheck(
            id="mise_en_page",
            status="warning" if columns else "ok",
            message=(
                "Mise en page à deux colonnes : certains ATS lisent les colonnes dans le "
                "désordre. Une colonne unique est la forme la plus sûre."
                if columns
                else "Une seule colonne : ordre de lecture sans ambiguïté."
            ),
        )
    )
    pages = max((line.page for line in lines), default=0)
    checks.append(
        ParsingCheck(
            id="longueur",
            status="info" if pages > 1 else "ok",
            message=f"{pages} page(s)."
            + (" Pour un étudiant, une page est l'usage le plus courant." if pages > 1 else ""),
        )
    )
    kinds = {section.kind for section in profile.outline}
    expected = {
        "formation": "education" in kinds,
        "expérience ou projets": bool(kinds & {"experience", "projects"}),
        "compétences": "skills" in kinds,
    }
    missing = [name for name, present in expected.items() if not present]
    checks.append(
        ParsingCheck(
            id="sections_standard",
            status="warning" if missing else "ok",
            message=(
                "Sections standard non reconnues : " + ", ".join(missing) + ". Un ATS classe "
                "le contenu grâce à des titres usuels (Formation, Expériences, Projets, "
                "Compétences)."
                if missing
                else "Les sections standard sont reconnues."
            ),
        )
    )
    unusual = [s.heading for s in profile.outline if s.kind in {"unknown", "other"} and s.heading]
    if unusual:
        checks.append(
            ParsingCheck(
                id="titres_non_standard",
                status="info",
                message="Titres de section non usuels, qu'un ATS peut mal classer.",
                evidence=[h for h in unusual if h][:5],
            )
        )
    identity = profile.identity
    contacts = {"e-mail": identity.email, "téléphone": identity.phone}
    absent = [name for name, value in contacts.items() if not value]
    checks.append(
        ParsingCheck(
            id="contacts",
            status="warning" if absent else "ok",
            message=(
                "Contact introuvable : " + ", ".join(absent) + "."
                if absent
                else "E-mail et téléphone trouvés."
            ),
        )
    )
    entries = [*profile.experience, *profile.education]
    unreadable = [e.dates.raw for e in entries if e.dates and e.dates.start is None]
    undated = [e.title or "?" for e in profile.experience if e.dates is None]
    if unreadable or undated:
        checks.append(
            ParsingCheck(
                id="dates",
                status="warning",
                message="Dates illisibles ou absentes : un ATS ne peut pas calculer la durée. "
                "Format conseillé : « juin 2025 – août 2025 ».",
                evidence=(unreadable + undated)[:5],
            )
        )
    else:
        checks.append(ParsingCheck(id="dates", status="ok", message="Dates lisibles."))
    return checks


def _weighted(keywords: list[KeywordResult], found: str) -> int | None:
    keywords = [k for k in keywords if k.scored]  # same perimeter as the match score
    total = sum(KEYWORD_WEIGHT[k.strength] for k in keywords)
    if not total:
        return None
    if found == "lexical":
        earned = sum(KEYWORD_WEIGHT[k.strength] for k in keywords if k.lexical.found)
    else:
        earned = sum(KEYWORD_WEIGHT[k.strength] for k in keywords if k.normalized_match.found)
    return round(100 * earned / total)


def _recommendations(report: AtsReport) -> list[str]:
    tips: list[str] = []
    for hit in report.keywords or []:
        if hit.strength != "mandatory":
            continue
        if hit.status == "non_trouve":
            tips.append(
                f"« {hit.term} » est obligatoire et n'est pas trouvé dans le CV : si vous "
                "l'avez pratiqué, nommez-le dans le projet ou le stage concerné."
            )
        elif hit.status == "trouve_normalise":
            tips.append(
                f"L'offre écrit « {hit.term} », votre CV « {hit.normalized_match.cv_form} » : "
                "ajoutez aussi le terme exact de l'offre, un filtre ATS cherche souvent le mot "
                "littéral."
            )
        elif not hit.demonstrated:
            tips.append(
                f"« {hit.term} » n'apparaît que dans une liste : montrez-le dans un projet ou "
                "une expérience, avec ce que vous en avez fait."
            )
    for issue in report.technology_spelling[:10]:
        tips.append(f"Écrivez « {issue.correct} » au lieu de « {issue.found} ».")
    if report.language_issues:
        sample = ", ".join(f"{i.word} → {i.suggestion}" for i in report.language_issues[:6])
        tips.append(f"Corrigez les fautes de langue ({len(report.language_issues)}) : {sample}.")
    for check in report.parsing:
        if check.status in {"warning", "error"}:
            tips.append(check.message)
    return tips


LIMITS = [
    "Les algorithmes des ATS commerciaux ne sont pas publics : cette évaluation simule des "
    "pratiques documentées (lecture du texte, mots-clés, questions éliminatoires) sans "
    "reproduire un logiciel précis.",
    "Les mots-clés sont cherchés dans le résultat d'extraction du CV : une erreur "
    "d'extraction se répercute ici (voir /cv/{id}/details).",
    "Orthographe vérifiée mot à mot (dictionnaires français et anglais) ; la grammaire n'est "
    "pas vérifiée.",
    "Un mot-clé absent du CV signifie une absence de preuve écrite, pas une absence de "
    "compétence : jamais un rejet automatique.",
]


def evaluate_ats(
    extraction: LlmExtraction, lines: list[LayoutLine], offer: OfferProfile | None
) -> AtsReport:
    profile = extraction.profile
    parsing = parsing_checks(extraction, lines)
    tech, used = technology_spelling(lines)
    names = [profile.identity.full_name, profile.identity.location]
    for entry in (*profile.experience, *profile.education, *profile.projects,
                  *profile.associations):  # fmt: skip
        names += [entry.organization, entry.location]
    proper = {w.casefold() for name in names if name for w in re.findall(r"\w+", name)}
    cv_language = detect_language(lines)
    language = language_issues(lines, proper, used, cv_language)
    readability = max(0, 100 - sum(PENALTY[c.status] for c in parsing))
    keywords: list[KeywordResult] | None = None
    if offer is None:
        eligibility = Eligibility(
            status="cv_seul", reason="Évaluation du CV seul : lisibilité et orthographe."
        )
    elif not offer.requirements and offer.education is None and offer.experience is None:
        eligibility = Eligibility(
            status="offre_insuffisante",
            reason="Aucune exigence n'a été trouvée dans l'offre : rien à évaluer.",
        )
    else:
        items = cv_items(profile)
        keywords = keyword_results(offer.requirements, items)
        eligibility = screen(offer, profile, keywords, items)
    mandatory = [k for k in keywords or [] if k.strength == "mandatory" and k.scored]
    report = AtsReport(
        ats_version=ATS_VERSION,
        language="en" if cv_language == "en" else "fr",
        eligibility=eligibility,
        scores=AtsScores(
            readability=readability,
            lexical_match=_weighted(keywords, "lexical") if keywords else None,
            normalized_match=_weighted(keywords, "normalized") if keywords else None,
            mandatory_found=(
                sum(k.normalized_match.found for k in mandatory) if keywords else None
            ),
            mandatory_total=len(mandatory) if keywords else None,
            language_issues=len(language),
            technology_spelling_issues=len(tech),
        ),
        parsing=parsing,
        keywords=keywords,
        language_issues=language,
        technology_spelling=tech,
        recommendations=[],
        limits=LIMITS,
    )
    report.recommendations = _recommendations(report)
    return report
