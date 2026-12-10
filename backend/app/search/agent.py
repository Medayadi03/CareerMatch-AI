"""Internship search agent, a LangGraph state graph (user's choice 2026-12-09: LangGraph only).

    plan -> search -> prefilter -> analyse (loop, one offer per step) -> rank -> END

Two modes: a query ('Python', 'data science') or none, the spontaneous search for the CV
profile: the agent reads the CV (app/search/profile.py: fields worked in, presentation,
target role), searches the latest offers plus a few keywords drawn from it, and ranks
them by the CV fields and skills they name. The candidate chooses how many offers are
analysed in detail (5 to 30).
- plan: the query's wordings (taxonomy, ESCO, field tools) and the source keywords;
- search: pfebooks.com RSS feed (one request, 1 h cache); a second request with the
  canonical name only when the first finds fewer than MIN_FOUND offers. Meanwhile, the
  internship pool of keejob.com (app/search/keejob.py, read once per hour), filtered by
  place; both sources are ranked together;
- offers the candidate already applied to are removed before the ranking, so the N
  analysed offers are all new;
- prefilter: 0-token ranking by query wordings and CV skills named in the text;
- analyse: for the top N, the SAME pipeline as the Offer page: sectioned LLM extraction
  (verified against the text), skill judge, deterministic matching against the CV. The
  LLM never sees the CV here and never decides the score. The company logo is read too;
- rank: analysed offers by score (assessable first), then the others by quick ranking.
Every node writes a step (what it did, how long). Offers are untrusted data: their text
only goes through the verified extraction, never into a prompt as an instruction.
"""

from collections.abc import Iterator, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from operator import add
from time import perf_counter
from typing import Annotated, Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from app.extraction.models import CandidateProfile
from app.llm.routing import CascadeRouter
from app.matching.judging import judge_offer
from app.matching.matcher import match
from app.matching.skill_judge import SkillJudge
from app.matching.taxonomy import canonical, normalize_skill
from app.offers.extractor import extract_offer
from app.offers.sections import text_lines
from app.search.keejob import Keejob
from app.search.linkedin import search_link
from app.search.models import (
    AgentStep,
    OfferVerdict,
    Prefiltered,
    SearchHit,
    SearchResponse,
    SourceOffer,
)
from app.search.pfebooks import PfeBooks, SourceError
from app.search.prefilter import prefilter, query_wordings
from app.search.profile import CvInterests, read_cv

MIN_FOUND = 5
PROFILE_FETCH = 50  # no query: a wider pool of the latest offers, still one request
LIMITS = [
    "Sources automatiques : pfebooks.com (flux RSS public, plus la page de chaque offre "
    "analysée pour le logo) et keejob.com (pages de recherche « stage » et « pfe », puis les "
    "données JobPosting de chaque offre) ; 1 requête/s par site, cache 1 h, robots.txt "
    "respecté. LinkedIn n'est pas lu automatiquement : importez une offre en un clic.",
    "Le tri rapide (mots de la recherche et compétences du CV présents dans le texte) choisit "
    "seulement les offres analysées ; seul le score de correspondance compare l'offre au CV.",
    "Le score mesure l'adéquation du CV aux exigences écrites de l'offre ; ce n'est pas une "
    "probabilité d'être recruté.",
]


class State(TypedDict, total=False):
    query: str
    location: str
    wordings: list[str]
    keywords: list[str]
    offers: list[SourceOffer]
    ranked: list[Prefiltered]
    queue: list[Prefiltered]
    verdicts: dict[str, OfferVerdict]
    logos: dict[str, str]
    interests: CvInterests
    hits: list[SearchHit]
    steps: Annotated[list[AgentStep], add]


def _step(node: str, started: float, detail: str) -> list[AgentStep]:
    return [
        AgentStep(node=node, detail=detail, elapsed_ms=round((perf_counter() - started) * 1000, 1))
    ]


def summarise(
    text: str, cv: CandidateProfile, llm: CascadeRouter, judge: SkillJudge | None, parallel: int
) -> OfferVerdict:
    started = perf_counter()
    try:
        extraction = extract_offer(text_lines(text), llm, max_parallel=parallel)
        if judge is not None:
            judge_offer(extraction.profile, judge)
        report = match(extraction.profile, cv)
    except Exception as error:  # noqa: BLE001 - one bad offer must not stop the search
        return OfferVerdict(
            status="error",
            error=type(error).__name__,
            elapsed_ms=round((perf_counter() - started) * 1000, 1),
        )
    proven = {"used", "via_domain", "listed", "certified"}
    scored = [r for r in report.requirements if r.kind != "unknown"]
    return OfferVerdict(
        status=extraction.status,
        score=report.score if report.assessable else None,
        verdict=report.verdict,
        assessable=report.assessable,
        mandatory=f"{report.mandatory.covered:g}/{report.mandatory.total}",
        strengths=[r.canonical for r in scored if r.status in proven][:8],
        gaps=[r.canonical for r in scored if r.strength == "mandatory" and r.status == "missing"][
            :8
        ],
        elapsed_ms=round((perf_counter() - started) * 1000, 1),
    )


def build_graph(
    cv: CandidateProfile,
    source: PfeBooks,
    llm: CascadeRouter,
    judge: SkillJudge | None,
    analyse_top: int = 10,
    fetch_count: int = 30,
    parallel: int = 1,
    pools: Sequence[Keejob] = (),
    exclude: frozenset[str] = frozenset(),
) -> Any:
    def plan(state: State) -> State:
        started = perf_counter()
        query = state["query"].strip()
        if not query:
            interests = read_cv(cv)
            fields = ", ".join(f.field for f in interests.fields[:3]) or "aucun domaine reconnu"
            detail = (
                f"lecture du CV : {fields} ; mots-clés source : dernières offres, "
                + ", ".join(interests.keywords)
            )
            return {
                "wordings": [],
                "keywords": ["", *interests.keywords],
                "interests": interests,
                "steps": _step("plan", started, detail),
            }
        keywords = [query]
        named = canonical(normalize_skill(query))
        if named.casefold() != query.casefold():
            keywords.append(named)  # 'IA' -> 'Intelligence artificielle' as a fallback
        wordings = query_wordings(query)
        detail = f"{len(wordings)} formulations ; mots-clés source : {', '.join(keywords)}"
        return {"wordings": wordings, "keywords": keywords, "steps": _step("plan", started, detail)}

    def place_matches(offer: SourceOffer, location: str) -> bool:
        wanted = location.casefold().strip()
        if wanted in {"tunisie", "tunisia", "tunis, tunisie"} or not offer.location:
            return True  # keejob.com only lists offers in Tunisia
        return wanted in offer.location.casefold() or offer.location.casefold() in wanted

    def search(state: State) -> State:
        started = perf_counter()
        offers: dict[str, SourceOffer] = {}
        notes = []
        profile = not state["query"].strip()
        # The other sites are read alongside pfebooks.com (another host, its own pacing).
        executor = ThreadPoolExecutor(max_workers=max(1, len(pools)))
        pending: list[tuple[Keejob, Future[tuple[list[SourceOffer], bool]]]] = [
            (pool, executor.submit(pool.pool)) for pool in pools
        ]
        for keyword in state["keywords"]:
            if not profile and len(offers) >= MIN_FOUND:
                break  # a query: the fallback keyword only when the first finds too few
            try:
                count = fetch_count if keyword else PROFILE_FETCH
                found, cached = source.search(keyword, state["location"], count)
            except SourceError as error:
                notes.append(f"pfebooks indisponible ({error})")
                break
            label = f"« {keyword} »" if keyword else "dernières offres"
            notes.append(f"{label} : {len(found)} offres{' (cache)' if cached else ''}")
            for offer in found:
                offers.setdefault(offer.url, offer)
        details = ["pfebooks.com — " + " ; ".join(notes)]
        for pool, future in pending:
            try:
                found, cached = future.result()
            except SourceError as error:
                details.append(f"{pool.name} indisponible ({error})")
                continue
            kept = [o for o in found if place_matches(o, state["location"])]
            details.append(
                f"{pool.name} — {len(kept)} offres de stage{' (cache)' if cached else ''}"
            )
            for offer in kept:
                offers.setdefault(offer.url, offer)
        executor.shutdown(wait=False)
        return {
            "offers": list(offers.values()),
            "steps": _step("search", started, " | ".join(details)),
        }

    def rank_quickly(state: State) -> State:
        started = perf_counter()
        interests = state.get("interests")
        fields = interests.fields if interests else []
        fresh = [o for o in state["offers"] if o.url not in exclude]
        ranked = prefilter(fresh, state["query"], cv, fields)
        queue = [r for r in ranked if r.score > 0][:analyse_top]
        detail = f"{len(ranked)} offres triées, {len(queue)} retenues pour l'analyse détaillée"
        if len(fresh) < len(state["offers"]):
            detail += f" ; {len(state['offers']) - len(fresh)} déjà postulées écartées"
        return {
            "ranked": ranked,
            "queue": queue,
            "verdicts": {},
            "logos": {},
            "steps": _step("prefilter", started, detail),
        }

    def analyse(state: State) -> State:
        started = perf_counter()
        current, *rest = state["queue"]
        verdict = summarise(current.offer.text, cv, llm, judge, parallel)
        logo = current.offer.logo or source.logo(current.offer.url)
        detail = f"{current.offer.title[:60]} — " + (
            f"score {verdict.score}" if verdict.score is not None else verdict.status
        )
        return {
            "queue": rest,
            "verdicts": {**state["verdicts"], current.offer.url: verdict},
            "logos": {**state["logos"], current.offer.url: logo} if logo else state["logos"],
            "steps": _step("analyse", started, detail),
        }

    def next_after_prefilter(state: State) -> str:
        return "analyse" if state["queue"] else "rank"

    def rank(state: State) -> State:
        started = perf_counter()
        verdicts = state["verdicts"]
        logos = state.get("logos", {})

        def key(item: Prefiltered) -> tuple[int, float, float]:
            verdict = verdicts.get(item.offer.url)
            if verdict is None:
                return (2, 0.0, -item.score)
            score = verdict.score if verdict.score is not None else -1
            return (0 if verdict.assessable else 1, -score, -item.score)

        ordered = sorted(state["ranked"], key=key)
        hits = [
            SearchHit(
                rank=index + 1,
                offer=item.offer.model_copy(
                    update={"logo": logos.get(item.offer.url) or item.offer.logo}
                ),
                prefilter=item.score,
                query_terms=item.query_terms,
                cv_skills=item.cv_skills,
                cv_fields=item.cv_fields,
                analysis=verdicts.get(item.offer.url),
            )
            for index, item in enumerate(ordered)
        ]
        detail = f"{len(verdicts)} offres analysées classées par score, {len(hits)} au total"
        return {"hits": hits, "steps": _step("rank", started, detail)}

    graph = StateGraph(State)
    graph.add_node("plan", plan)
    graph.add_node("search", search)
    graph.add_node("prefilter", rank_quickly)
    graph.add_node("analyse", analyse)
    graph.add_node("rank", rank)
    graph.add_edge(START, "plan")
    graph.add_edge("plan", "search")
    graph.add_edge("search", "prefilter")
    graph.add_conditional_edges("prefilter", next_after_prefilter, ["analyse", "rank"])
    graph.add_conditional_edges("analyse", next_after_prefilter, ["analyse", "rank"])
    graph.add_edge("rank", END)
    return graph.compile()


Event = dict[str, Any]


def stream_search(
    cv: CandidateProfile,
    query: str | None,
    location: str,
    source: PfeBooks,
    llm: CascadeRouter,
    judge: SkillJudge | None,
    analyse_top: int = 10,
    parallel: int = 1,
    pools: Sequence[Keejob] = (),
    exclude: frozenset[str] = frozenset(),
) -> Iterator[Event]:
    """Run the graph and yield its progress, so the page shows each offer once analysed.

    Events: step (every node), candidates (after the quick ranking, offers not yet scored),
    analysed (one offer: verdict and logo), done (the final SearchResponse).
    """
    mode: Literal["query", "profile"] = "query" if query else "profile"
    text = (query or "").strip()
    fetch = min(60, max(30, 2 * analyse_top))  # a pool wider than what gets analysed
    graph = build_graph(cv, source, llm, judge, analyse_top, fetch, parallel, pools, exclude)
    state: dict[str, Any] = {"steps": []}
    updates = graph.stream(
        {"query": text, "location": location, "steps": []},
        {"recursion_limit": analyse_top + 10},
        stream_mode="updates",
    )
    for update in updates:
        for node, change in update.items():
            change = change or {}
            for step in change.get("steps", []):
                yield {"type": "step", "step": step.model_dump()}
            state.update({k: v for k, v in change.items() if k != "steps"})
            state["steps"] = [*state["steps"], *change.get("steps", [])]
            if node == "prefilter":
                read = state.get("interests")
                yield {
                    "type": "candidates",
                    "interests": read.model_dump() if read else None,
                    "found": len(state.get("offers", [])),
                    "queued": [item.offer.url for item in change.get("queue", [])],
                    "hits": [
                        SearchHit(
                            rank=index + 1,
                            offer=item.offer,
                            prefilter=item.score,
                            query_terms=item.query_terms,
                            cv_skills=item.cv_skills,
                            cv_fields=item.cv_fields,
                        ).model_dump()
                        for index, item in enumerate(change.get("ranked", []))
                    ],
                }
            elif node == "analyse":
                url, verdict = list(change["verdicts"].items())[-1]
                yield {
                    "type": "analysed",
                    "url": url,
                    "analysis": verdict.model_dump(),
                    "logo": change.get("logos", {}).get(url),
                }
    hits: list[SearchHit] = state.get("hits", [])
    interests: CvInterests | None = state.get("interests")
    label = text or (interests.keywords[0] if interests and interests.keywords else "")
    yield {
        "type": "done",
        "result": SearchResponse(
            mode=mode,
            query=text,
            location=location,
            expanded=state.get("wordings", [])[:12],
            found=len(state.get("offers", [])),
            analysed=sum(1 for h in hits if h.analysis is not None),
            hits=hits,
            linkedin=search_link(label, location),
            interests=interests,
            steps=state["steps"],
            limits=LIMITS,
        ),
    }


def run_search(
    cv: CandidateProfile,
    query: str | None,
    location: str,
    source: PfeBooks,
    llm: CascadeRouter,
    judge: SkillJudge | None,
    analyse_top: int = 10,
    parallel: int = 1,
    pools: Sequence[Keejob] = (),
    exclude: frozenset[str] = frozenset(),
) -> SearchResponse:
    events = stream_search(
        cv, query, location, source, llm, judge, analyse_top, parallel, pools, exclude
    )
    for event in events:
        if event["type"] == "done":
            result: SearchResponse = event["result"]
            return result
    raise RuntimeError("search graph ended without a result")  # pragma: no cover
