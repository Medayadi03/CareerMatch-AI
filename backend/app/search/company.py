"""Company search (ADR-056): a company name -> its internship subjects on pfebooks.com, each
analysed against the CV, the relevant ones first, the others with their title and domains.

Pipeline, one step per function (each shown in `steps`):
1. find      the official RSS feed of pfebooks.com, searched with the company name (same
             polite client as the offer search: 1 request/s, cached 1 h, nothing from the CV)
2. match     only offers whose `company` field is that company (legal form, accents and
             case aside); offers that merely cite the name are kept apart, never mixed in
3. rank      quick deterministic ranking for the CV (no model)
4. analyse   the full analysis (shared extraction pipeline: reader, roles, spaCy, review
             agent) for the best N; an offer already in the catalogue (PostgreSQL) is scored
             at once without any model call, a new one is extracted once and kept there
5. split     relevant (score >= RELEVANT) and the others, shown with title and domains
6. logo      the company logo, read once on an offer page (JobPosting data, cached 1 h) and
             given to all its subjects (ADR-059)

Applied or dismissed offers of the account stay out, as in every search.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from time import perf_counter

from pydantic import BaseModel, Field

from app.extraction.grounding import norm
from app.extraction.models import CandidateProfile
from app.llm.routing import CascadeRouter
from app.matching.skill_judge import SkillJudge
from app.search.agent import summarise
from app.search.catalog import Catalog
from app.search.models import AgentStep, SearchHit, SourceOffer
from app.search.pfebooks import PfeBooks, SourceError
from app.subjects.ranking import domains, known_terms, quick_scores

RELEVANT = 45  # same threshold as a good offer in the search page
FEED_COUNT = 100
SAME_NAME = 0.86  # 'Datanova' / 'Data Nova': spelling close enough
_LEGAL = {
    "sarl", "suarl", "sa", "sas", "sasu", "inc", "ltd", "llc", "gmbh", "group", "groupe",
    "tunisie", "tunisia", "tn", "international", "the", "societe", "company", "co",
}  # fmt: skip


class OtherSubject(BaseModel):
    offer: SourceOffer = Field(description="Kept whole: it can be analysed on demand")
    domains: list[str] = Field(default_factory=list)
    score: int | None = Field(default=None, description="None: listed, not analysed")


class CompanySearchResponse(BaseModel):
    company: str
    matched: list[str] = Field(description="Company names as the site writes them")
    found: int = Field(description="Offers of that company on the site")
    analysed: int
    relevant: list[SearchHit] = Field(description=f"Analysed, score >= {RELEVANT} %")
    others: list[OtherSubject] = Field(description="Lower score or not analysed")
    cited: list[OtherSubject] = Field(
        default_factory=list, description="Offers of other companies that cite the name"
    )
    steps: list[AgentStep]
    limits: list[str]


class LastCompanySearch(BaseModel):
    """The account's last company search: shown again after another page or a reload."""

    cv_id: str = Field(max_length=100)
    at: int = Field(ge=0, description="End of the search, epoch milliseconds")
    result: CompanySearchResponse


LIMITS = [
    "Seules les offres publiées sur pfebooks.com par cette société (champ « entreprise ») "
    "sont analysées ; une offre déjà extraite est notée sans modèle (catalogue).",
    "Le pourcentage est une correspondance CV/offre déterministe, pas une probabilité d'embauche.",
]


def company_key(name: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", norm(name))
    return [w for w in words if w not in _LEGAL] or words


def same_company(query: str, company: str | None) -> bool:
    """'Datanova' ~ 'DATANOVA SARL', 'Data Nova Tunisie'; not 'Novatech'."""
    if not company:
        return False
    asked, named = company_key(query), company_key(company)
    if not asked or not named:
        return False
    if set(asked) <= set(named) or set(named) <= set(asked):
        return True
    return SequenceMatcher(None, "".join(asked), "".join(named)).ratio() >= SAME_NAME


def _step(node: str, started: float, detail: str) -> AgentStep:
    return AgentStep(
        node=node, detail=detail, elapsed_ms=round((perf_counter() - started) * 1000, 1)
    )


def _other(offer: SourceOffer, score: int | None) -> OtherSubject:
    return OtherSubject(
        offer=offer,
        domains=domains(known_terms(f"{offer.title}\n{offer.text}")),
        score=score,
    )


LOGO_TRIES = 3


def company_logo(source: PfeBooks, offers: list[SourceOffer]) -> str | None:
    """One logo for the company: the first of its offer pages that publishes one."""
    for offer in offers[:LOGO_TRIES]:
        try:
            logo = offer.logo or source.logo(offer.url)
        except Exception:  # noqa: BLE001 - no logo is not an error
            logo = None
        if logo:
            return logo
    return None


def search_company(
    cv: CandidateProfile,
    company: str,
    source: PfeBooks,
    llm: CascadeRouter,
    judge: SkillJudge | None,
    parallel: int = 1,
    analyse_top: int = 10,
    catalog: Catalog | None = None,
    exclude: frozenset[str] = frozenset(),
    location: str = "",
) -> CompanySearchResponse:
    started = perf_counter()
    steps: list[AgentStep] = []
    # 1. find
    try:
        offers, cached = source.search(company, location, FEED_COUNT)
    except SourceError as error:
        steps.append(_step("find", started, f"pfebooks.com injoignable ({error})"))
        return CompanySearchResponse(
            company=company, matched=[], found=0, analysed=0, relevant=[], others=[],
            steps=steps, limits=LIMITS,
        )  # fmt: skip
    steps.append(
        _step(
            "find",
            started,
            f"{len(offers)} offres pour « {company} »" + (" (cache)" if cached else ""),
        )
    )
    # 2. match
    offers = [o for o in offers if o.url not in exclude]
    own = [o for o in offers if same_company(company, o.company)]
    key = " ".join(company_key(company))
    cited = [o for o in offers if o not in own and key and key in norm(f"{o.title} {o.text}")]
    matched = sorted({o.company for o in own if o.company})
    steps.append(
        _step("match", started, f"{len(own)} offres de la société, {len(cited)} la citent")
    )
    # 3. rank
    quick = quick_scores(own, cv) if own else {}
    ranked = sorted(own, key=lambda o: quick.get(o.url, (0.0, []))[0], reverse=True)
    steps.append(_step("rank", started, "classement rapide pour le CV (sans modèle)"))
    # 4. analyse
    top = ranked[:analyse_top]
    with ThreadPoolExecutor(max_workers=max(1, parallel)) as pool:
        verdicts = list(pool.map(lambda o: summarise(o.text, cv, llm, judge, 1, catalog, o), top))
    steps.append(_step("analyse", started, f"{len(top)} sujets analysés (catalogue réutilisé)"))
    # 5. split
    relevant: list[SearchHit] = []
    others: list[OtherSubject] = []
    for rank, (offer, verdict) in enumerate(zip(top, verdicts, strict=True), start=1):
        score, skills = quick.get(offer.url, (0.0, []))
        if verdict.score is not None and verdict.score >= RELEVANT:
            relevant.append(
                SearchHit(
                    rank=rank, offer=offer, prefilter=score, query_terms=[],
                    cv_skills=skills, analysis=verdict,
                )
            )  # fmt: skip
        else:
            others.append(_other(offer, verdict.score))
    others += [_other(offer, None) for offer in ranked[analyse_top:]]
    logo = company_logo(source, top or ranked)
    if logo:
        for hit in relevant:
            hit.offer = hit.offer.model_copy(update={"logo": logo})
        others = [
            o.model_copy(update={"offer": o.offer.model_copy(update={"logo": logo})})
            for o in others
        ]
    steps.append(
        _step("logo", started, "logo de la société trouvé" if logo else "pas de logo publié")
    )
    relevant.sort(key=lambda h: h.analysis.score or 0 if h.analysis else 0, reverse=True)
    others.sort(key=lambda o: o.score if o.score is not None else -1, reverse=True)
    steps.append(_step("split", started, f"{len(relevant)} pertinents, {len(others)} autres"))
    return CompanySearchResponse(
        company=company,
        matched=matched,
        found=len(own),
        analysed=len(top),
        relevant=relevant,
        others=others,
        cited=[_other(o, None) for o in cited[:20]],
        steps=steps,
        limits=LIMITS,
    )
