"""Senior-recruiter review: ONE LLM call over a compact fact sheet, then verification.

Token budget: the model never sees the CV or the offer, only numbered facts computed by the
matcher (about 300-700 tokens instead of several thousand). The static system prompt is
shared by every review (KV prefix reuse) and identical fact sheets hit the response cache.

Solidity: the score and verdict are computed by code; the model explains them. Every point
must cite fact ids (F1, F2...), and a point naming a technology that none of its cited facts
contains is rejected (no invented skill can reach the user). If the call fails, a
deterministic review is returned instead.
"""

import re
import unicodedata
from collections.abc import Callable
from typing import Literal

from app.ats.models import AtsReport
from app.documents.structured import EXTENDED_CANONICAL, EXTENDED_PATTERN
from app.extraction.grounding import norm
from app.extraction.models import CandidateProfile
from app.llm.gateway import LlmGateway
from app.llm.routing import CascadeRouter
from app.llm.types import ChatMessage
from app.matching.matcher import TEXT_PATTERNS
from app.matching.models import (
    MatchReport,
    Point,
    PointDraft,
    RecruiterReview,
    RejectedPoint,
    RequirementMatch,
    ReviewDraft,
    SeniorSignals,
)
from app.matching.taxonomy import CONCEPTS, DOMAINS
from app.offers.models import OfferProfile

PROMPT_VERSION = "recruiter-v3"
LIMITS = {"strengths": 4, "gaps": 4, "advice": 4, "interview_questions": 3}
STRENGTH_FR = {"mandatory": "obligatoire", "optional": "facultatif", "mentioned": "cité"}

SYSTEM = (
    "You are a senior technical recruiter reviewing a student's application for a job or "
    "internship. You receive FACTS already computed from the candidate's CV and the offer, "
    "numbered F1, F2... and a computed score and verdict.\n"
    "Rules: use ONLY these facts. Never add a skill, tool, experience, degree, company or "
    "number that is not written in the facts. Every point cites the ids of the facts it "
    "relies on. Do not change the score or the verdict: explain them. 'pratiqué' (used in a "
    "project or job) is stronger evidence than 'déclaré' (only listed in skills). A "
    "'proche' tool is transferable, not equivalent. Write in the language given by LANGUE. "
    "Short, concrete sentences, no generic praise.\n"
    "Output: summary = 2 or 3 short sentences (one per item): overall fit, main strength, "
    "main gap. strengths = what matches the mandatory requirements, practised evidence "
    "first. gaps = only facts marked absent, en cours d'apprentissage, déclaré or outil "
    "proche, mandatory first; never call missing a skill the facts mark 'pratiqué'. "
    "advice = concrete actions for the candidate linked to the gaps (what to learn or "
    "build, how to present an existing project). interview_questions = what a recruiter "
    "would ask to verify transferable skills, soft skills or weak evidence.\n"
    "ATS facts: ÉLIGIBILITÉ ATS is computed by code; never contradict it. 'à vérifier' "
    "means information is missing from the CV, not a failure. Constraints (availability, "
    "licence, internship agreement) are questions for the candidate, never gaps. [preuve] "
    "facts describe each experience or project: contribution verb, depth (deployment, "
    "tests, CI/CD, evaluation), figures. A missing figure or verb is advice on how to "
    "write the CV, not a missing skill."
)


# Fields ('IA générative', 'NLP') are themes a recruiter may name freely; tools are checked.
FIELDS = {norm(name) for name in CONCEPTS} | {norm(name) for name in DOMAINS}
# 'non éligible' / 'éligible' claims, checked against the ATS status (norm(): no accents).
# Only the adjective: 'son éligibilité est remise en cause' is not a claim either way.
NOT_ELIGIBLE = re.compile(r"\b(?:non|pas|not)[ -]eligible\b|\bineligible\b")
ELIGIBLE = re.compile(r"\beligible\b|\b(?:remplit|satisfait|repond a|meets) (?:tous|all)\b")
CRITERION_FR = {
    "education_level": "niveau d'études",
    "experience": "expérience",
    "languages": "langues",
}
STATUS_ATS_FR = {
    "satisfait": "satisfait",
    "non_satisfait": "non satisfait",
    "a_verifier": "à vérifier",
    "eligible": "éligible",
    "non_eligible": "non éligible",
    "cv_seul": "CV seul",
    "offre_insuffisante": "offre insuffisante",
}
NEGATIVE = re.compile(
    r"\b(?:absen\w*|aucun\w*|manqu\w*|pas de|sans|lack\w*|missing|no|faible\w*|limite\w*)\b"
)


def mentions(text: str) -> set[str]:
    """Tool names in a text (taxonomy + extended lexicon), normalized; fields excluded."""
    normalized = norm(text)
    found = {name for pattern, name in TEXT_PATTERNS if pattern.search(normalized)}
    found |= {EXTENDED_CANONICAL[m.group().casefold()] for m in EXTENDED_PATTERN.finditer(text)}
    return {norm(name) for name in found} - FIELDS


def practised_tools(report: MatchReport) -> set[str]:
    """Tools the facts show as practised: calling one of them a gap contradicts the facts."""
    tools: set[str] = set()
    for item in report.requirements:
        if item.status == "used":
            tools.add(norm(item.canonical))
        if item.status == "via_domain":
            tools |= {norm(name) for name in item.via}
    return tools - FIELDS


def _negated_part(text: str) -> str | None:
    """The text from the first negation on, or None without negation. Only tools named
    there are claimed missing: in 'Docker pratiqué, mais aucun résultat chiffré' Docker is
    a strength (observed: such sentences were rejected before recruiter-v3's fix)."""
    # One accent-free character per character: positions stay aligned with the text.
    plain = "".join((unicodedata.normalize("NFKD", c.casefold()) or c)[0] for c in text)
    found = NEGATIVE.search(plain)
    return text[found.start() :] if found else None


def contradiction_check(report: MatchReport) -> Callable[[str], bool]:
    """A gap naming a practised tool contradicts the facts, unless that tool is cited as
    the close substitute of a missing skill named alongside ('Mistral absent, outil
    proche : Llama 3' is right; 'absence de projet avec Docker' is wrong when Docker is
    practised)."""
    practised = practised_tools(report)
    close = {
        norm(item.canonical): {norm(name) for name in item.via}
        for item in report.requirements
        if item.status in {"transferable", "adaptable"}  # 'Keras absent, base : PyTorch'
    }

    def contradicts(text: str) -> bool:
        named = mentions(text)
        negated = _negated_part(text)
        claimed = mentions(negated) if negated is not None else named
        excused = set().union(*(close[t] for t in named if t in close)) if named else set()
        return bool((claimed & practised) - excused)

    return contradicts


def _requirement_fact(item: RequirementMatch) -> str:
    where = " ; ".join(e.label for e in item.evidence[:2])
    head = f"[{STRENGTH_FR[item.strength]}] {item.canonical}"
    if item.kind == "unknown":
        found = f"trouvé : {where}" if where else "non trouvé dans le CV"
        return f"{head} — terme non évalué (ni technologie ni domaine connus), {found}"
    if item.status == "used":
        return f"{head} — pratiqué : {where}"
    if item.status == "listed":
        studied = item.evidence and item.evidence[0].ref.startswith("education")
        return f"{head} — {'étudié en formation' if studied else 'déclaré'} : {where}"
    if item.status == "certified":
        return f"{head} — suivi en certification ou cours en ligne, non pratiqué : {where}"
    if item.status == "learning":
        return f"{head} — en cours d'apprentissage : {where}"
    if item.status == "via_domain":
        return f"{head} — domaine pratiqué via {', '.join(item.via)} : {where}"
    if item.status == "adaptable":
        field = "même domaine" if item.proximity == "same" else "domaine proche"
        return (
            f"{head} — absent ; adaptable : {field} pratiqué avec {', '.join(item.via)} ({where})"
        )
    if item.status == "transferable":
        return f"{head} — absent ; outil proche : {', '.join(item.via)} ({where})"
    return f"{head} — absent du CV"


def contradicts_eligibility(text: str, status: str | None) -> bool:
    """'Le candidat est éligible' while the ATS says non_eligible, or the reverse."""
    if status is None:
        return False
    value = norm(text)
    if NOT_ELIGIBLE.search(value):
        return status != "non_eligible"
    return bool(ELIGIBLE.search(value)) and status == "non_eligible"


def _ats_facts(ats: AtsReport) -> list[str]:
    facts: list[str] = []
    for criterion in ats.eligibility.criteria:
        if criterion.criterion in CRITERION_FR and criterion.status != "non_applicable":
            facts.append(
                f"[critère bloquant] {CRITERION_FR[criterion.criterion]} : "
                f"{STATUS_ATS_FR[criterion.status]} — exigé : {criterion.required or '?'} ; "
                f"CV : {criterion.candidate or 'non trouvé'}"
            )
        elif criterion.criterion == "constraints" and criterion.status == "a_verifier":
            facts.append(f"[contraintes à confirmer, non bloquantes] {criterion.required}")
    scores = ats.scores
    if scores.mandatory_total:
        facts.append(
            f"[mots-clés ATS] obligatoires trouvés : {scores.mandatory_found}/"
            f"{scores.mandatory_total} ; correspondance littérale {scores.lexical_match}/100, "
            f"normalisée {scores.normalized_match}/100"
        )
    if scores.language_issues or scores.technology_spelling_issues:
        facts.append(
            f"[rédaction] {scores.language_issues} faute(s) de langue, "
            f"{scores.technology_spelling_issues} technologie(s) mal écrite(s)"
        )
    return facts


def _signal_facts(signals: SeniorSignals) -> list[str]:
    facts: list[str] = []
    relevant = sorted(
        (e for e in signals.entries if e.requirements), key=lambda e: -len(e.requirements)
    )
    for entry in relevant[:4]:
        parts = [
            f"[preuve] {entry.section} « {entry.label} » : {', '.join(entry.requirements[:5])}"
        ]
        parts.append(
            f"contribution : « {entry.contribution} »"
            if entry.contribution
            else "contribution personnelle non écrite"
        )
        parts.append(
            f"profondeur : {', '.join(entry.depth)}" if entry.depth else "profondeur non écrite"
        )
        parts.append(
            f"résultat chiffré : {', '.join(entry.metrics)}"
            if entry.metrics
            else "aucun résultat chiffré"
        )
        facts.append(" ; ".join(parts))
    if signals.wording:
        facts.append(
            "[écriture différente de l'offre, un ATS littéral peut la manquer] "
            + ", ".join(signals.wording[:4])
        )
    if signals.unused_skills:
        facts.append(
            "[cohérence] compétences déclarées sans usage dans une expérience ou un projet : "
            + ", ".join(signals.unused_skills[:6])
        )
    facts.append(
        "[liens vérifiables] "
        + (", ".join(signals.links) if signals.links else "aucun (GitHub, portfolio, LinkedIn)")
    )
    return facts


def build_facts(
    report: MatchReport,
    offer: OfferProfile,
    cv: CandidateProfile,
    ats: AtsReport | None = None,
    signals: SeniorSignals | None = None,
) -> tuple[str, dict[str, str]]:
    """(fact sheet text, {fact id: fact text}). With the ATS report, its eligibility
    criteria replace the matcher's experience and education facts (one source per fact)."""
    facts: list[str] = []
    order = {"mandatory": 0, "optional": 1, "mentioned": 2}
    for item in sorted(report.requirements, key=lambda r: (order[r.strength], -r.coverage)):
        if item.strength == "mentioned" and item.status == "missing":
            continue  # a tool merely cited in the missions and absent: noise for the review
        facts.append(_requirement_fact(item))
    for lang in report.languages:
        asked = f" ({lang.required_level})" if lang.required_level else ""
        has = f"CV : {lang.cv_level}" if lang.cv_level else "absente du CV"
        facts.append(f"[langue {STRENGTH_FR[lang.strength]}] {lang.name}{asked} — {has}")
    exp = report.experience
    if ats is not None:
        facts += _ats_facts(ats)
    elif exp.required_years is not None:
        facts.append(
            f"[expérience] demandée : {exp.required_text} ; CV : environ "
            f"{exp.candidate_months} mois d'expérience (stages compris)"
        )
    if ats is None and exp.required_years is None and exp.candidate_months:
        facts.append(f"[expérience] CV : environ {exp.candidate_months} mois (stages compris)")
    if ats is None and (report.education_required or report.education_candidate):
        facts.append(
            f"[formation] demandée : {report.education_required or 'non précisée'} ; "
            f"CV : {report.education_candidate or 'non trouvée'}"
        )
    for fit in report.domains[:5]:
        skills = f" ({', '.join(fit.candidate_skills[:4])})" if fit.candidate_skills else ""
        facts.append(
            f"[domaine de l'offre] {fit.domain} : {', '.join(fit.offer_skills[:5])} — "
            f"candidat : {fit.candidate}{skills}"
        )
    if report.candidate_other_domains:
        facts.append(
            "[autres domaines pratiqués par le candidat] "
            + ", ".join(report.candidate_other_domains[:4])
        )
    if report.soft_skills_to_check:
        facts.append(
            "[savoir-être demandés, non vérifiables sur un CV] "
            + ", ".join(report.soft_skills_to_check[:5])
        )
    if signals is not None:
        facts += _signal_facts(signals)
    numbered = {f"F{i}": text for i, text in enumerate(facts, 1)}
    header = (
        f"OFFRE : {offer.title or 'poste'}"
        + (f" — {offer.company}" if offer.company else "")
        + (f" ({offer.contract_type})" if offer.contract_type else "")
        + (f"\nCANDIDAT : {cv.identity.headline}" if cv.identity.headline else "")
        + (
            f"\nSCORE CALCULÉ : {report.score}/100 (exigences {report.requirement_score}, "
            f"alignement des domaines {report.domain_alignment}"
            + (f", domaine principal {report.main_domain}" if report.main_domain else "")
            + ") ; "
            if report.assessable
            else "\nSCORE : non évaluable (l'offre ne nomme ni technologie ni domaine) ; "
        )
        + f"VERDICT CALCULÉ : {report.verdict} ; "
        f"obligatoires couvertes : {report.mandatory.covered}/{report.mandatory.total}"
        + (
            f"\nÉLIGIBILITÉ ATS : {STATUS_ATS_FR[ats.eligibility.status]}"
            if ats is not None
            else ""
        )
    )
    sheet = header + "\n" + "\n".join(f"{key} {text}" for key, text in numbered.items())
    return sheet, numbered


def _verify(
    section: str,
    drafts: list[PointDraft],
    facts: dict[str, str],
    known: set[str],
    contradicts: Callable[[str], bool],
    rejected: list[RejectedPoint],
    eligibility: str | None = None,
) -> list[Point]:
    """Keep a point only if its facts exist, its tools are in the facts and, for a gap,
    it does not call a practised tool missing."""
    kept: list[Point] = []
    for draft in drafts[: LIMITS[section]]:
        tools = mentions(draft.text)
        reason: (
            Literal[
                "unknown_fact", "unsupported_mention", "contradicts_facts",
                "contradicts_eligibility",
            ]
            | None
        ) = None  # fmt: skip
        if any(fact not in facts for fact in draft.facts):
            reason = "unknown_fact"
        elif not tools <= known:
            reason = "unsupported_mention"
        elif section == "gaps" and contradicts(draft.text):
            reason = "contradicts_facts"
        elif contradicts_eligibility(draft.text, eligibility):
            reason = "contradicts_eligibility"
        if reason:
            rejected.append(RejectedPoint(section=section, text=draft.text, reason=reason))
            continue
        kept.append(Point(text=draft.text.strip(), facts=list(dict.fromkeys(draft.facts))[:6]))
    return kept


def _verify_summary(
    sentences: list[str],
    known: set[str],
    contradicts: Callable[[str], bool],
    rejected: list[RejectedPoint],
    eligibility: str | None = None,
) -> list[str]:
    kept: list[str] = []
    for sentence in sentences[:3]:
        tools = mentions(sentence)
        if contradicts_eligibility(sentence, eligibility):
            rejected.append(
                RejectedPoint(section="summary", text=sentence, reason="contradicts_eligibility")
            )
        elif not tools <= known:
            rejected.append(
                RejectedPoint(section="summary", text=sentence, reason="unsupported_mention")
            )
        elif _negated_part(sentence) is not None and contradicts(sentence):
            # 'absence de projet intégrant Docker' while Docker is practised (observed).
            rejected.append(
                RejectedPoint(section="summary", text=sentence, reason="contradicts_facts")
            )
        else:
            kept.append(sentence.strip())
    return kept


def fallback_review(
    report: MatchReport, facts: dict[str, str], eligibility: str | None = None
) -> RecruiterReview:
    """Deterministic review when the model is unavailable (same facts, no prose)."""
    by_text = {text: key for key, text in facts.items()}
    strengths = [
        Point(text=text, facts=[key])
        for text, key in by_text.items()
        if text.startswith("[obligatoire]") and "— pratiqué" in text
    ][:4]
    gaps = [
        Point(text=text, facts=[key])
        for text, key in by_text.items()
        if text.startswith("[obligatoire]") and ("absent" in text or "apprentissage" in text)
    ][:4]
    return RecruiterReview(
        status="fallback",
        summary=(
            f"Score {report.score}/100, verdict « {report.verdict} » : obligatoires couvertes "
            f"{report.mandatory.covered}/{report.mandatory.total}."
            + (f" Éligibilité ATS : {STATUS_ATS_FR[eligibility]}." if eligibility else "")
        ),
        eligibility=eligibility,
        strengths=strengths,
        gaps=gaps,
        prompt_version=PROMPT_VERSION,
    )


def review(
    report: MatchReport,
    offer: OfferProfile,
    cv: CandidateProfile,
    llm: LlmGateway | CascadeRouter,
    language: Literal["fr", "en"] = "fr",
    ats: AtsReport | None = None,
    signals: SeniorSignals | None = None,
) -> tuple[RecruiterReview, str]:
    """(review, fact sheet sent to the model). The ATS report and the senior signals are
    optional: without them the review is the matcher-only review of recruiter-v2."""
    router = llm if isinstance(llm, CascadeRouter) else CascadeRouter([llm])
    sheet, facts = build_facts(report, offer, cv, ats, signals)
    eligibility = ats.eligibility.status if ats is not None else None
    draft, records, _ = router.structured(
        task="recruiter_review",
        prompt_version=PROMPT_VERSION,
        messages=[
            ChatMessage(role="system", content=SYSTEM),
            ChatMessage(role="user", content=f"LANGUE : {language}\n{sheet}"),
        ],
        output=ReviewDraft,
        max_tokens=900,
    )
    record = records[-1] if records else None
    if draft is None:
        fallback = fallback_review(report, facts, eligibility)
        fallback.record = record
        return fallback, sheet
    known = set().union(*(mentions(text) for text in facts.values())) if facts else set()
    known |= mentions(sheet.split("\nF1 ", 1)[0])
    contradicts = contradiction_check(report)
    rejected: list[RejectedPoint] = []
    summary = _verify_summary(draft.summary, known, contradicts, rejected, eligibility)
    sections = {
        name: _verify(name, getattr(draft, name), facts, known, contradicts, rejected, eligibility)
        for name in LIMITS
    }
    result = RecruiterReview(
        status="completed",
        eligibility=eligibility,
        summary=" ".join(summary) or fallback_review(report, facts, eligibility).summary,
        strengths=sections["strengths"],
        gaps=sections["gaps"],
        advice=sections["advice"],
        interview_questions=sections["interview_questions"],
        rejected=rejected,
        record=record,
        prompt_version=PROMPT_VERSION,
    )
    return result, sheet
