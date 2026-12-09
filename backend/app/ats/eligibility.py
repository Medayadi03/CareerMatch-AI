"""Eligibility screening: hard criteria only. 0 token.

V1 failed a CV as soon as one mandatory keyword was absent. V2 follows one principle: an
absence of written evidence is not a proof of absence.
- blocking criteria (can make a CV 'non_eligible'), only on positive evidence of a gap:
  degree level below the one required, dated experience below the minimum, a required
  language declared at a lower level;
- 'a_verifier' when the CV says nothing (language not listed, degree not comparable,
  mandatory skill not found): the candidate or the recruiter must check;
- constraints (availability, licence, agreement...) cannot be proved by a CV: shown as
  points to confirm, they never change the status.
"""

import re

from app.ats.keywords import CvItem
from app.ats.models import Eligibility, EligibilityCriterion, EvidenceRef, KeywordResult
from app.extraction.grounding import norm
from app.extraction.models import CandidateProfile
from app.matching.matcher import experience_months, match_language
from app.offers.models import OfferProfile

DEGREE_LEVELS = (
    (re.compile(r"bac\s*\+\s*(\d)"), None),
    (re.compile(r"\b(?:doctorat|phd|doctorate)\b"), 8),
    (
        re.compile(
            r"\b(?:master|mastere|msc|ingenieur|engineering degree|engineer(?:ing)? student|"
            r"cycle ingenieur|ecole d'ingenieur)"
        ),
        5,
    ),
    (re.compile(r"\b(?:licence|bachelor|bsc|but|bts|dut)\b"), 3),
    (re.compile(r"\b(?:prepa|preparatoire|classes preparatoires)\b"), 2),
)


def degree_level(text: str | None) -> int | None:
    if not text:
        return None
    value = norm(text)
    for pattern, level in DEGREE_LEVELS:
        found = pattern.search(value)
        if found:
            return int(found.group(1)) if level is None else level
    return None


def _education(offer: OfferProfile, profile: CandidateProfile) -> EligibilityCriterion:
    required = degree_level(offer.education)
    levels = [
        (level, index)
        for index, entry in enumerate(profile.education)
        if (level := degree_level(f"{entry.title} {entry.organization}"))
    ]
    best = max(levels, default=None)
    evidence = []
    if best is not None:
        entry = profile.education[best[1]]
        evidence = [
            EvidenceRef(
                section="formation",
                item=f"education[{best[1]}]",
                label=entry.title,
                text=entry.title or "",
                line_ids=entry.evidence,
            )
        ]
    candidate = f"Bac+{best[0]}" if best else None
    if offer.education is None or required is None:
        return EligibilityCriterion(
            criterion="education_level",
            status="non_applicable",
            blocking=True,
            required=offer.education,
            candidate=candidate,
            message="L'offre ne fixe pas de niveau d'études comparable : aucun filtre.",
            evidence=evidence,
        )
    if best is None:
        status, message = "a_verifier", "Niveau d'études du CV impossible à déduire des intitulés."
    elif best[0] >= required:
        status, message = "satisfait", "Niveau d'études compatible (formation en cours comprise)."
    else:
        status, message = "non_satisfait", "Niveau d'études inférieur à celui demandé."
    return EligibilityCriterion(
        criterion="education_level",
        status=status,
        blocking=True,
        required=offer.education,
        candidate=candidate,
        message=message,
        evidence=evidence,
    )


def _experience(offer: OfferProfile, profile: CandidateProfile) -> EligibilityCriterion:
    years = offer.experience_years_min
    if years is None:
        return EligibilityCriterion(
            criterion="experience",
            status="non_applicable",
            blocking=True,
            message="Aucune durée d'expérience exigée : critère non pénalisant.",
        )
    months = experience_months(profile)
    dated = [e for e in profile.experience if e.dates and e.dates.start]
    evidence = [
        EvidenceRef(
            section="expérience",
            item=f"experience[{profile.experience.index(e)}]",
            label=e.title,
            text=e.dates.raw if e.dates else "",
            line_ids=e.evidence,
        )
        for e in dated
    ]
    if months >= 12 * years:
        status, message = "satisfait", "Expérience datée suffisante."
    elif not dated and profile.experience:
        status, message = "a_verifier", "Expériences sans dates lisibles : durée inconnue."
    else:
        status, message = "non_satisfait", "Durée d'expérience datée inférieure au minimum."
    return EligibilityCriterion(
        criterion="experience",
        status=status,
        blocking=True,
        required=offer.experience,
        candidate=f"environ {months} mois (stages compris)",
        message=message,
        evidence=evidence,
    )


def _languages(offer: OfferProfile, profile: CandidateProfile) -> EligibilityCriterion:
    required = [
        r for r in offer.requirements if r.category == "language" and r.strength == "mandatory"
    ]
    if not required:
        return EligibilityCriterion(
            criterion="languages",
            status="non_applicable",
            blocking=True,
            message="Aucune langue exigée.",
        )
    results = [match_language(r, profile) for r in required]
    below = [r.name for r in results if r.status == "below"]
    unknown = [r.name for r in results if r.status in {"missing", "level_unknown"}]
    if below:
        status, message = "non_satisfait", "Niveau déclaré inférieur pour : " + ", ".join(below)
    elif unknown:
        status = "a_verifier"
        message = "Langue non mentionnée ou niveau non précisé pour : " + ", ".join(unknown)
    else:
        status, message = "satisfait", "Langues exigées : conformes."
    return EligibilityCriterion(
        criterion="languages",
        status=status,
        blocking=True,
        required=", ".join(f"{r.normalized or r.name} {r.level or ''}".strip() for r in required),
        candidate=", ".join(f"{r.name} : {r.cv_level or 'non mentionné'}" for r in results),
        message=message,
    )


def _mandatory_skills(keywords: list[KeywordResult]) -> EligibilityCriterion:
    mandatory = [
        k for k in keywords if k.strength == "mandatory" and k.category != "language" and k.scored
    ]
    if not mandatory:
        return EligibilityCriterion(
            criterion="mandatory_skills",
            status="non_applicable",
            blocking=False,
            message="Aucune compétence obligatoire dans l'offre.",
        )
    missing = [k.normalized for k in mandatory if k.status == "non_trouve"]
    return EligibilityCriterion(
        criterion="mandatory_skills",
        status="a_verifier" if missing else "satisfait",
        blocking=False,
        required=", ".join(k.normalized for k in mandatory),
        candidate=None if not missing else "non trouvées dans le CV : " + ", ".join(missing),
        message=(
            f"{len(mandatory) - len(missing)}/{len(mandatory)} compétences obligatoires "
            "trouvées. Une compétence absente du CV n'est pas une compétence absente : à "
            "vérifier, jamais un rejet automatique."
            if missing
            else "Toutes les compétences obligatoires sont trouvées dans le CV."
        ),
    )


def _constraints(offer: OfferProfile, items: list[CvItem]) -> EligibilityCriterion:
    if not offer.constraints:
        return EligibilityCriterion(
            criterion="constraints",
            status="non_applicable",
            blocking=False,
            message="Aucune contrainte (disponibilité, permis, convention...) dans l'offre.",
        )
    return EligibilityCriterion(
        criterion="constraints",
        status="a_verifier",
        blocking=False,
        required=" ; ".join(offer.constraints),
        message="Contraintes à confirmer par le candidat : un CV ne peut pas les prouver. "
        "Elles ne changent pas le statut d'éligibilité.",
    )


def screen(
    offer: OfferProfile,
    profile: CandidateProfile,
    keywords: list[KeywordResult],
    items: list[CvItem],
) -> Eligibility:
    criteria = [
        _education(offer, profile),
        _experience(offer, profile),
        _languages(offer, profile),
        _mandatory_skills(keywords),
        _constraints(offer, items),
    ]
    failed = [c for c in criteria if c.blocking and c.status == "non_satisfait"]
    unsure = [c for c in criteria if c.status == "a_verifier" and c.criterion != "constraints"]
    if failed:
        return Eligibility(
            status="non_eligible",
            reason="Critère bloquant non satisfait (preuve écrite d'un écart) : "
            + " ; ".join(c.message for c in failed),
            criteria=criteria,
        )
    if unsure:
        return Eligibility(
            status="a_verifier",
            reason="Aucun critère bloquant en échec ; à vérifier : "
            + " ; ".join(c.message.split(" Une ")[0] for c in unsure),
            criteria=criteria,
        )
    return Eligibility(
        status="eligible",
        reason="Tous les critères applicables sont satisfaits.",
        criteria=criteria,
    )
