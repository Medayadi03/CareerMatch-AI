"""Internship search agent, a LangGraph state graph (user's choice 2026-12-09: LangGraph only).

    plan -> search -> prefilter -> analyse (loop, `parallel` offers per step) -> rank -> END

Two modes: a query ('Python', 'data science') or none, the spontaneous search for the CV
profile: the agent reads the CV (app/search/profile.py: fields worked in, presentation,
target role), searches the latest offers plus a few keywords drawn from it, and ranks
them by the CV fields and skills they name. The candidate chooses how many offers are
analysed in detail (5 to 30).
- plan: the query's wordings (taxonomy, ESCO, field tools) and the source keywords;
- search: pfebooks.com RSS feed, the site's own search (one request per keyword, up to
  SOURCE_FETCH offers each, 1 h cache); a keyword of the CV that finds fewer than MIN_YIELD
  offers is completed by a spare keyword; for a query, a second request with the canonical
  name only when the first finds fewer than MIN_FOUND offers. Meanwhile, the
  internship pool of keejob.com (app/search/keejob.py, read once per hour), filtered by
  place; both sources are ranked together;
- offers the candidate already applied to are removed before the ranking, so the N
  analysed offers are all new;
- prefilter: 0-token ranking by query wordings and CV skills named in the text; the
  relevant offers already in the local catalogue (app/search/catalog.py, extracted ahead by
  the ingestion worker) get their real score at once (deterministic matching, no LLM); the
  others are queued for the worker;
- analyse: for the top N not catalogued, the SAME pipeline as the Offer page: sectioned
  LLM extraction (verified against the text), skill judge, deterministic matching
  against the CV. The LLM never sees the CV here and never decides the score. The
  company logo is read too;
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

from app.extraction.grounding import norm
from app.extraction.models import CandidateProfile
from app.llm.routing import CascadeRouter
from app.matching.judging import judge_offer
from app.matching.matcher import match
from app.matching.skill_judge import SkillJudge
from app.matching.taxonomy import canonical, normalize_skill
from app.offers.extractor import extract_offer
from app.offers.models import OfferExtraction
from app.offers.sections import text_lines
from app.offers.sheet import sheet_of
from app.search.catalog import Catalog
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
from app.search.profile import CvInterests, KeywordChoice, apply_choice, read_cv

MIN_FOUND = 5
# pfebooks.com held 474 offers for the 5 keywords of a CV, of which 30 per keyword were read
# (measured 2026-12-12); one RSS request returns 200 offers in 1.5 s (0.6 MB): read them all.
SOURCE_FETCH = 200
PROFILE_FETCH = SOURCE_FETCH  # the latest offers, still one request
MIN_YIELD = 5  # a CV keyword finding fewer offers is completed by a spare keyword
MAX_SPARES = 3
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
    spares: list[str]
    offers: list[SourceOffer]
    ranked: list[Prefiltered]
    queue: list[Prefiltered]
    verdicts: dict[str, OfferVerdict]
    logos: dict[str, str]
    interests: CvInterests
    hits: list[SearchHit]
    steps: Annotated[list[AgentStep], add]


def fetch_count(analyse_top: int) -> int:
    """Offers asked per keyword: everything the source search returns (SOURCE_FETCH)."""
    del analyse_top  # kept for the callers: the pool no longer depends on it
    return SOURCE_FETCH


def profile_keywords(
    cv: CandidateProfile, choice: KeywordChoice | None
) -> tuple[CvInterests, list[str]]:
    """What the spontaneous search reads in the CV, the candidate's choice applied, and the
    spare keywords (never one the candidate removed or one already searched)."""
    interests = read_cv(cv)
    if choice is not None:
        interests = interests.model_copy(
            update={"keywords": apply_choice(interests.keywords, choice)}
        )
    removed = {norm(w) for w in (choice.removed if choice else [])}
    taken = {norm(w) for w in interests.keywords}
    spares = [w for w in interests.spares if norm(w) not in removed | taken]
    return interests, spares


def read_keywords(
    source: PfeBooks,
    keywords: list[str],
    spares: list[str],
    location: str,
    profile: bool,
) -> tuple[dict[str, SourceOffer], list[str], list[str]]:
    """Read pfebooks.com for each keyword -> (offers by URL, notes, keywords searched)."""
    offers: dict[str, SourceOffer] = {}
    notes: list[str] = []
    searched: list[str] = []
    queue, left = list(keywords), list(spares)
    while queue:
        keyword = queue.pop(0)
        if not profile and len(offers) >= MIN_FOUND:
            break  # a query: the fallback keyword only when the first finds too few
        try:
            found, cached = source.search(keyword, location, SOURCE_FETCH)
        except SourceError as error:
            notes.append(f"pfebooks indisponible ({error})")
            break
        searched.append(keyword)
        label = f"« {keyword} »" if keyword else "dernières offres"
        notes.append(f"{label} : {len(found)} offres{' (cache)' if cached else ''}")
        for offer in found:
            offers.setdefault(offer.url, offer)
        replaced = len(searched) - len(keywords)
        if profile and keyword and len(found) < MIN_YIELD and left and replaced < MAX_SPARES:
            spare = left.pop(0)
            queue.append(spare)
            notes[-1] += f", trop peu : « {spare} » cherché aussi"
    return offers, notes, searched


def warm_sources(
    cv: CandidateProfile,
    query: str | None,
    location: str,
    source: PfeBooks,
    pools: Sequence[Keejob] = (),
    analyse_top: int = 10,
    choice: KeywordChoice | None = None,
) -> None:
    """Read now what the next search will read, so its 'search' step comes from the 1 h cache.

    Measured 2026-12-11: 36 s of the first search went to reading the sources (keejob.com
    publishes no feed: one page per offer at 1 request/s). Network only: no LLM, the same
    requests, keywords and pacing as the search itself, nothing else from the CV.
    """
    del analyse_top
    text = (query or "").strip()
    keywords, spares = [text], list[str]()
    if not text:
        interests, spares = profile_keywords(cv, choice)
        keywords = ["", *interests.keywords]
    with ThreadPoolExecutor(max_workers=max(1, len(pools))) as executor:
        pending = [executor.submit(pool.pool) for pool in pools]
        read_keywords(source, keywords, spares, location, not text)
        for future in pending:
            try:
                future.result()
            except SourceError:
                continue


def _step(node: str, started: float, detail: str) -> list[AgentStep]:
    return [
        AgentStep(node=node, detail=detail, elapsed_ms=round((perf_counter() - started) * 1000, 1))
    ]


def prepare_offer(
    text: str,
    llm: CascadeRouter,
    judge: SkillJudge | None,
    parallel: int,
    roles: bool = True,
    review: bool = True,
) -> OfferExtraction:
    """Everything about an offer that does not depend on a CV: verified extraction, then
    the skill judge. Done once per offer text (catalogue), reused by every search."""
    extraction = extract_offer(
        text_lines(text), llm, max_parallel=parallel, roles=roles, review=review
    )
    if judge is not None:
        judged = judge_offer(extraction.profile, judge)
        if judged:
            extraction.judged_out = judged
    return extraction


def summarise(
    text: str,
    cv: CandidateProfile,
    llm: CascadeRouter,
    judge: SkillJudge | None,
    parallel: int,
    catalog: Catalog | None = None,
    offer: SourceOffer | None = None,
) -> OfferVerdict:
    """The offer's verdict for this CV; the extraction comes from the catalogue when the
    offer is already there (no LLM), and goes into it otherwise."""
    started = perf_counter()
    try:
        stored = _catalogued(catalog, offer)
        extraction = stored or prepare_offer(text, llm, judge, parallel)
        if stored is None and catalog is not None and offer is not None:
            if extraction.status != "unavailable":
                _keep(catalog, offer, extraction)
        return verdict_of(extraction, cv, started)
    except Exception as error:  # noqa: BLE001 - one bad offer must not stop the search
        return OfferVerdict(
            status="error",
            error=type(error).__name__,
            elapsed_ms=round((perf_counter() - started) * 1000, 1),
        )


def _catalogued(catalog: Catalog | None, offer: SourceOffer | None) -> OfferExtraction | None:
    if catalog is None or offer is None:
        return None
    try:
        found = catalog.ready([offer]).get(offer.url)
    except Exception:  # noqa: BLE001 - catalogue unreachable: extract as before
        return None
    return found.extraction if found else None


def _keep(catalog: Catalog, offer: SourceOffer, extraction: OfferExtraction) -> None:
    try:
        catalog.save(offer, extraction)
    except Exception:  # noqa: BLE001, S110 - best effort: the verdict is still returned
        pass


def verdict_of(
    extraction: OfferExtraction, cv: CandidateProfile, started: float | None = None
) -> OfferVerdict:
    """Deterministic matching of an extracted offer against the CV (no LLM)."""
    started = perf_counter() if started is None else started
    report = match(extraction.profile, cv)
    proven = {"used", "via_domain", "listed", "certified"}
    scored = [r for r in report.requirements if r.kind != "unknown"]
    return OfferVerdict(
        sheet=sheet_of(extraction.profile),
        status=extraction.status,
        score=report.score if report.assessable else None,
        verdict=report.verdict,
        assessable=report.assessable,
        mandatory=f"{report.mandatory.covered:g}/{report.mandatory.total}",
        strengths=[r.canonical for r in scored if r.status in proven][:8],
        gaps=[
            " ou ".join([r.canonical, *r.alternatives])
            for r in scored
            if r.strength == "mandatory" and r.status == "missing"
        ][:8],
        elapsed_ms=round((perf_counter() - started) * 1000, 1),
    )


def _ready(catalog: Catalog | None, offers: list[SourceOffer]) -> dict[str, Any]:
    if catalog is None:
        return {}
    try:
        return dict(catalog.ready(offers))
    except Exception:  # noqa: BLE001 - catalogue unreachable: every offer goes to the LLM
        return {}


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
    choice: KeywordChoice | None = None,
    catalog: Catalog | None = None,
) -> Any:
    def plan(state: State) -> State:
        started = perf_counter()
        query = state["query"].strip()
        if not query:
            # the candidate's removed or added keywords apply (kept by account)
            interests, spares = profile_keywords(cv, choice)
            added = [w for word in (choice.added if choice else []) for w in query_wordings(word)]
            fields = ", ".join(f.field for f in interests.fields[:3]) or "aucun domaine reconnu"
            detail = (
                f"lecture du CV : {fields} ; mots-clés source : dernières offres, "
                + ", ".join(interests.keywords)
            )
            return {
                "wordings": list(dict.fromkeys(added)),
                "keywords": ["", *interests.keywords],
                "spares": spares,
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
        profile = not state["query"].strip()
        # The other sites are read alongside pfebooks.com (another host, its own pacing).
        executor = ThreadPoolExecutor(max_workers=max(1, len(pools)))
        pending: list[tuple[Keejob, Future[tuple[list[SourceOffer], bool]]]] = [
            (pool, executor.submit(pool.pool)) for pool in pools
        ]
        offers, notes, searched = read_keywords(
            source, state["keywords"], state.get("spares", []), state["location"], profile
        )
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
        update: State = {
            "offers": list(offers.values()),
            "steps": _step("search", started, " | ".join(details)),
        }
        interests = state.get("interests")
        if profile and interests is not None:  # the keywords really searched, spares included
            update["interests"] = interests.model_copy(
                update={"keywords": [k for k in searched if k]}
            )
        return update

    def rank_quickly(state: State) -> State:
        started = perf_counter()
        interests = state.get("interests")
        fields = interests.fields if interests else []
        fresh = [o for o in state["offers"] if o.url not in exclude]
        intents = interests.intents if interests else []
        ranked = prefilter(fresh, state["query"], cv, fields, intents, state.get("wordings"))
        relevant = [r for r in ranked if r.score > 0]  # the others name nothing of the CV
        stored = _ready(catalog, [r.offer for r in relevant])
        # Offers extracted ahead: their real score now, deterministic, without the LLM.
        verdicts = {url: verdict_of(item.extraction, cv) for url, item in stored.items()}
        logos = {url: item.logo for url, item in stored.items() if item.logo}
        new = [r for r in relevant if r.offer.url not in stored]
        queue = new[:analyse_top]
        if catalog is not None:  # the worker extracts the others in the background
            try:
                catalog.enqueue([(r.offer, r.score) for r in new[analyse_top:]])
            except Exception:  # noqa: BLE001, S110 - best effort: the search goes on
                pass
        detail = (
            f"{len(ranked)} offres triées, {len(relevant)} pertinentes ; "
            f"{len(stored)} déjà au catalogue (score sans LLM) ; "
            f"{len(queue)} retenues pour l'analyse détaillée"
        )
        if len(fresh) < len(state["offers"]):
            detail += f" ; {len(state['offers']) - len(fresh)} déjà postulées écartées"
        return {
            "ranked": relevant,
            "queue": queue,
            "verdicts": verdicts,
            "logos": logos,
            "steps": _step("prefilter", started, detail),
        }

    def analyse(state: State) -> State:
        # `parallel` offers per step (= the local server's slots): measured 2026-12-11 with
        # 2 slots, 6 offers took 61-69 s two at a time against 87 s one by one; three at a
        # time gave nothing more. Each result is still streamed as soon as its step ends.
        # Never more requests in flight than slots: with 2 offers x 2 sections, requests
        # queued inside the server ran into the 60 s timeout and their section was lost.
        started = perf_counter()
        batch, rest = state["queue"][: max(1, parallel)], state["queue"][max(1, parallel) :]
        sections = max(1, parallel // len(batch))

        def one(item: Prefiltered) -> tuple[str, OfferVerdict, str | None]:
            logo = item.offer.logo or source.logo(item.offer.url)
            offer = item.offer.model_copy(update={"logo": logo})
            verdict = summarise(offer.text, cv, llm, judge, sections, catalog, offer)
            return item.offer.url, verdict, logo

        with ThreadPoolExecutor(max_workers=len(batch)) as executor:
            done = list(executor.map(one, batch))
        verdicts, logos = dict(state["verdicts"]), dict(state["logos"])
        for url, verdict, logo in done:
            verdicts[url] = verdict
            if logo:
                logos[url] = logo
        detail = " | ".join(
            f"{item.offer.title[:60]} — "
            + (f"score {verdict.score}" if verdict.score is not None else verdict.status)
            for item, (_, verdict, _) in zip(batch, done, strict=True)
        )
        return {
            "queue": rest,
            "verdicts": verdicts,
            "logos": logos,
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
    choice: KeywordChoice | None = None,
    catalog: Catalog | None = None,
) -> Iterator[Event]:
    """Run the graph and yield its progress, so the page shows each offer once analysed.

    Events: step (every node), candidates (after the quick ranking, offers not yet scored),
    analysed (one offer: verdict and logo), done (the final SearchResponse).
    """
    mode: Literal["query", "profile"] = "query" if query else "profile"
    text = (query or "").strip()
    fetch = fetch_count(analyse_top)
    graph = build_graph(
        cv, source, llm, judge, analyse_top, fetch, parallel, pools, exclude, choice, catalog
    )
    state: dict[str, Any] = {"steps": []}
    reported: set[str] = set()  # offers already streamed (a step may analyse several)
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
                known = change.get("verdicts", {})
                reported.update(known)  # catalogued offers come scored with the candidates
                logos = change.get("logos", {})
                yield {
                    "type": "candidates",
                    "interests": read.model_dump() if read else None,
                    "found": len(state.get("offers", [])),
                    "queued": [item.offer.url for item in change.get("queue", [])],
                    "hits": [
                        SearchHit(
                            rank=index + 1,
                            offer=item.offer.model_copy(
                                update={"logo": logos.get(item.offer.url) or item.offer.logo}
                            ),
                            prefilter=item.score,
                            query_terms=item.query_terms,
                            cv_skills=item.cv_skills,
                            cv_fields=item.cv_fields,
                            analysis=known.get(item.offer.url),
                        ).model_dump()
                        for index, item in enumerate(change.get("ranked", []))
                    ],
                }
            elif node == "analyse":
                for url in [u for u in change["verdicts"] if u not in reported]:
                    reported.add(url)
                    yield {
                        "type": "analysed",
                        "url": url,
                        "analysis": change["verdicts"][url].model_dump(),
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
    choice: KeywordChoice | None = None,
    catalog: Catalog | None = None,
) -> SearchResponse:
    events = stream_search(
        cv,
        query,
        location,
        source,
        llm,
        judge,
        analyse_top,
        parallel,
        pools,
        exclude,
        choice,
        catalog,
    )
    for event in events:
        if event["type"] == "done":
            result: SearchResponse = event["result"]
            return result
    raise RuntimeError("search graph ended without a result")  # pragma: no cover
