"""CV <-> offer matching on analyses already in memory (no re-extraction).

POST /api/v1/match                   {cv_id, offer_id} -> score, domains, coverage, review
GET  /api/v1/match/{match_id}/details -> fact sheet sent to the model, call trace, rejections
"""

from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.ats.engine import evaluate_ats
from app.ats.models import AtsReport
from app.auth.deps import owner
from app.extraction.models import LlmExtraction
from app.extraction.store import AnalysisStore
from app.llm.routing import CascadeRouter
from app.matching.matcher import match
from app.matching.models import (
    Adaptation,
    Coverage,
    DomainFit,
    ExperienceFit,
    LanguageMatch,
    MatchReport,
    RecruiterReview,
    RequirementMatch,
    SeniorSignals,
    Verdict,
)
from app.matching.recruiter import PROMPT_VERSION, review
from app.matching.senior import senior_signals
from app.offers.models import OfferExtraction

router = APIRouter(prefix="/api/v1/match", tags=["match"])


class MatchRequest(BaseModel):
    cv_id: Annotated[str, Field(description="`document_id` returned by /cv/extract")]
    offer_id: Annotated[str, Field(description="`offer_id` returned by /offers/extract")]
    review: bool = Field(default=True, description="Ask the senior-recruiter review (1 call)")
    language: Literal["fr", "en"] = "fr"


class SkillLine(BaseModel):
    skill: str
    status: str
    kind: str = Field(default="technology", description="technology, domain or unknown")
    assessed: bool = Field(default=True, description="False: shown, not in the score")
    via: list[str] | None = None
    evidence: list[str] | None = None


class Skills(BaseModel):
    mandatory: list[SkillLine] | None = None
    optional: list[SkillLine] | None = None
    mentioned: list[SkillLine] | None = None


class AtsSummary(BaseModel):
    """The ATS screen the review relies on (full report: POST /api/v1/ats or details)."""

    eligibility: str
    reason: str
    lexical_match: int | None = None
    normalized_match: int | None = None
    mandatory_found: int | None = None
    mandatory_total: int | None = None
    readability: int


class Review(BaseModel):
    eligibility: str | None = Field(
        default=None, description="ATS eligibility, copied by code: the model cannot change it"
    )
    summary: str
    strengths: list[str] | None = None
    gaps: list[str] | None = None
    advice: list[str] | None = None
    interview_questions: list[str] | None = None


class MatchResult(BaseModel):
    match_id: str
    details_url: str
    offer: str
    score: int
    assessable: bool = True
    main_domain: str | None = None
    generic_terms: list[str] | None = None
    requirement_score: int
    domain_alignment: int
    bonus_points: int = 0
    bonus_terms: list[str] | None = None
    verdict: Verdict
    mandatory: Coverage
    optional: Coverage
    domains: list[DomainFit]
    candidate_other_domains: list[str] | None = None
    skills: Skills
    languages: list[LanguageMatch] | None = None
    experience: ExperienceFit
    education: dict[str, str | None]
    soft_skills_to_check: list[str] | None = None
    adaptation: Adaptation | None = None
    ats: AtsSummary
    senior: SeniorSignals
    review: Review | None = None
    warnings: list[str] | None = Field(
        default=None, description="Incomplete inputs: the score may be underestimated"
    )


class MatchDetails(BaseModel):
    match_id: str
    report: MatchReport
    ats: AtsReport
    signals: SeniorSignals
    review: RecruiterReview | None
    fact_sheet: str | None


@dataclass(frozen=True)
class MatchAnalysis:
    report: MatchReport
    ats: AtsReport
    signals: SeniorSignals
    review: RecruiterReview | None
    sheet: str | None
    offer: str
    warnings: tuple[str, ...] = ()


STATUS_FR = {
    "used": "pratiqué",
    "listed": "déclaré",
    "certified": "certifié",
    "learning": "en apprentissage",
    "via_domain": "pratiqué via le domaine",
    "transferable": "outil proche",
    "adaptable": "adaptable",
    "missing": "absent",
}


def _line(item: RequirementMatch) -> SkillLine:
    return SkillLine(
        skill=(
            f"{item.canonical} (ou {', '.join(item.alternatives)})"
            if item.alternatives
            else item.canonical
        ),
        status=(
            (
                "adaptable (même domaine)"
                if item.proximity == "same"
                else "adaptable (domaine proche)"
            )
            if item.status == "adaptable"
            else STATUS_FR[item.status]
        ),
        kind=item.kind,
        assessed=item.kind != "unknown",
        via=item.via or None,
        evidence=[e.label for e in item.evidence] or None,
    )


def _result(match_id: str, analysis: MatchAnalysis) -> MatchResult:
    report, recruiter, ats = analysis.report, analysis.review, analysis.ats
    grouped: dict[str, list[SkillLine]] = {}
    for item in report.requirements:
        grouped.setdefault(item.strength, []).append(_line(item))
    return MatchResult(
        match_id=match_id,
        details_url=f"/api/v1/match/{match_id}/details",
        offer=analysis.offer,
        score=report.score,
        assessable=report.assessable,
        main_domain=report.main_domain,
        generic_terms=report.generic_terms or None,
        requirement_score=report.requirement_score,
        domain_alignment=report.domain_alignment,
        bonus_points=report.bonus_points,
        bonus_terms=report.bonus_terms or None,
        verdict=report.verdict,
        mandatory=report.mandatory,
        optional=report.optional,
        domains=report.domains,
        candidate_other_domains=report.candidate_other_domains or None,
        skills=Skills(**grouped),
        languages=report.languages or None,
        experience=report.experience,
        education={"required": report.education_required, "candidate": report.education_candidate},
        soft_skills_to_check=report.soft_skills_to_check or None,
        adaptation=report.adaptation if report.adaptation.gaps else None,
        ats=AtsSummary(
            eligibility=ats.eligibility.status,
            reason=ats.eligibility.reason,
            lexical_match=ats.scores.lexical_match,
            normalized_match=ats.scores.normalized_match,
            mandatory_found=ats.scores.mandatory_found,
            mandatory_total=ats.scores.mandatory_total,
            readability=ats.scores.readability,
        ),
        senior=analysis.signals,
        warnings=list(analysis.warnings) or None,
        review=(
            Review(
                eligibility=recruiter.eligibility,
                summary=recruiter.summary,
                strengths=[p.text for p in recruiter.strengths] or None,
                gaps=[p.text for p in recruiter.gaps] or None,
                advice=[p.text for p in recruiter.advice] or None,
                interview_questions=[p.text for p in recruiter.interview_questions] or None,
            )
            if recruiter
            else None
        ),
    )


def _not_found(code: str, message: str) -> HTTPException:
    return HTTPException(404, detail={"code": code, "message": message})


@router.post(
    "",
    response_model=MatchResult,
    response_model_exclude_none=True,
    summary="Comparer un CV et une offre déjà analysés",
    description=(
        "Couverture calculée par le code (taxonomie des compétences, domaines, preuves "
        "d'utilisation dans les expériences et projets), score déterministe, filtre ATS v2 "
        "(éligibilité, mots-clés et preuves, 0 token), signaux du recruteur senior "
        "(contribution, profondeur, résultats chiffrés, cohérence, liens), puis un seul "
        "appel LLM « recruteur senior » sur une fiche de faits (pas sur les textes). "
        "Chaque phrase de l'avis cite ses faits ; le score n'est pas une probabilité "
        "d'embauche."
    ),
    responses={404: {"description": "CV ou offre inconnu ou expiré : relancer l'extraction"}},
)
async def match_route(request: Request, response: Response, body: MatchRequest) -> MatchResult:
    cvs: AnalysisStore[LlmExtraction] = request.app.state.analyses
    offers: AnalysisStore[OfferExtraction] = request.app.state.offers
    cv, offer = cvs.get(body.cv_id, owner(request)), offers.get(body.offer_id, owner(request))
    if cv is None:
        raise _not_found("unknown_cv", "CV inconnu ou expiré : relancez /cv/extract.")
    if offer is None:
        raise _not_found("unknown_offer", "Offre inconnue ou expirée : relancez /offers/extract.")
    candidate, wanted = cv.value.profile, offer.value.profile
    report = match(wanted, candidate)
    # The ATS screen first (0 token), then the senior signals built on its evidence; the
    # review receives both and cannot contradict the eligibility.
    ats = await run_in_threadpool(evaluate_ats, cv.value, list(cv.lines.values()), wanted)
    signals = senior_signals(candidate, ats, report)
    recruiter, sheet = None, None
    if body.review:
        llm: CascadeRouter = request.app.state.llm
        recruiter, sheet = await run_in_threadpool(
            review, report, wanted, candidate, llm, body.language, ats, signals
        )
    title = " — ".join(v for v in (wanted.title, wanted.company) if v) or "offre"
    warnings = tuple(
        f"{name} : extraction « {status} », score possiblement sous-estimé"
        for name, status in (("CV", cv.value.status), ("offre", offer.value.status))
        if status != "completed"
    ) + tuple(f"Désaccord matching / ATS — {issue}" for issue in signals.disagreements)
    analysis = MatchAnalysis(
        report=report,
        ats=ats,
        signals=signals,
        review=recruiter,
        sheet=sheet,
        offer=title,
        warnings=warnings,
    )
    store: AnalysisStore[MatchAnalysis] = request.app.state.matches
    match_id = store.put(analysis, {}, owner(request))
    response.headers["Cache-Control"] = "no-store"
    return _result(match_id, analysis)


@router.get(
    "/{match_id}/details",
    response_model=MatchDetails,
    summary="Détails d'une comparaison : faits envoyés au modèle et vérifications",
    description=(
        f"Rapport complet (preuves du CV par exigence), fiche de faits envoyée au modèle "
        f"({PROMPT_VERSION}), trace de l'appel (tokens, latence, cache) et phrases rejetées "
        f"(fait inconnu ou technologie non justifiée)."
    ),
    responses={404: {"description": "Comparaison inconnue ou expirée"}},
)
async def match_details(request: Request, response: Response, match_id: str) -> MatchDetails:
    store: AnalysisStore[MatchAnalysis] = request.app.state.matches
    stored = store.get(match_id, owner(request))
    if stored is None:
        raise _not_found("unknown_match", "Comparaison inconnue ou expirée.")
    response.headers["Cache-Control"] = "no-store"
    analysis = stored.value
    return MatchDetails(
        match_id=match_id,
        report=analysis.report,
        ats=analysis.ats,
        signals=analysis.signals,
        review=analysis.review,
        fact_sheet=analysis.sheet,
    )
