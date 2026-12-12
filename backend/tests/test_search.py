"""Internship search agent: feed parsing, quick ranking, LangGraph run (no network)."""

import json
from typing import Any

from fastapi.testclient import TestClient
from test_ats import EXTRACTION, LINES

from app.core.config import Settings
from app.extraction.models import CandidateProfile, Entry, Skill
from app.llm.gateway import LlmGateway
from app.llm.routing import CascadeRouter
from app.llm.types import Completion, CompletionRequest
from app.main import create_app
from app.matching.taxonomy import concept_domain
from app.search.agent import (
    PROFILE_FETCH,
    SOURCE_FETCH,
    build_graph,
    run_search,
    stream_search,
    warm_sources,
)
from app.search.linkedin import search_link
from app.search.models import SourceOffer
from app.search.pfebooks import (
    PfeBooks,
    SourceError,
    feed_url,
    html_to_text,
    parse_feed,
    parse_logo,
)
from app.search.prefilter import prefilter
from app.search.profile import KeywordChoice, apply_choice, compare, read_cv

FEED = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"
     xmlns:job_listing="https://pfebooks.com"><channel>
<item><title>Stage Data &amp; IA</title>
<link>https://pfebooks.com/stages/stage-data-ia-exemple-tunis/</link>
<pubDate>Fri, 20 Nov 2026 17:15:09 +0000</pubDate>
<content:encoded><![CDATA[<p>Societe Exemple propose un PFE.</p><h3>Missions</h3>
<ul><li>Construire un pipeline avec Python et FastAPI</li></ul>
<h3>Profil recherche</h3><ul><li>Python, Docker</li></ul>]]></content:encoded>
<job_listing:location>Tunis, Tunisie</job_listing:location>
<job_listing:job_type>PFE, Hybride</job_listing:job_type>
<job_listing:job_category>Informatique, IA &amp;amp; Donnees</job_listing:job_category>
<job_listing:company>Societe Exemple</job_listing:company></item>
<item><title>Ailleurs</title><link>https://example.com/other</link>
<content:encoded><![CDATA[<p>hors site</p>]]></content:encoded></item>
</channel></rss>"""


def test_feed_items_become_offers_with_readable_text() -> None:
    (offer,) = parse_feed(FEED.encode(), 20_000)  # the foreign link is dropped
    assert offer.title == "Stage Data & IA" and offer.company == "Societe Exemple"
    assert offer.category == "Informatique, IA & Donnees"
    assert offer.types == ["PFE", "Hybride"] and offer.location == "Tunis, Tunisie"
    assert "Missions\n- Construire un pipeline avec Python et FastAPI" in offer.text
    assert offer.text.startswith("Stage Data & IA\nEntreprise : Societe Exemple")
    assert html_to_text("<ul><li>a</li><li>b</li></ul>") == "- a\n- b"


def test_only_the_query_and_place_are_sent() -> None:
    url = feed_url("python & ia", "Tunisie", 30)
    assert url.startswith("https://pfebooks.com/?feed=job_feed&search_keywords=python+%26+ia")
    assert "search_location=Tunisie" in url and "posts_per_page=30" in url


def test_linkedin_is_a_link_never_a_read() -> None:
    link = search_link("Python", "Tunisie")
    assert link.url.startswith("https://www.linkedin.com/jobs/search/?keywords=stage+Python")
    assert "f_E=1" in link.url and "ne lit pas LinkedIn" in link.note


def cv() -> CandidateProfile:
    return CandidateProfile(
        document_sha256="0" * 64,
        projects=[
            Entry(
                kind="projects",
                title="API",
                highlights=["API FastAPI conteneurisée avec Docker"],
                technologies=["Python", "FastAPI", "Docker"],
                evidence=["p1-l5"],
            )  # fmt: skip
        ],
        skills=[Skill(name="Python", evidence=["p1-l9"])],
    )


def offer(title: str, body: str) -> SourceOffer:
    return SourceOffer(
        source="pfebooks", url=f"https://pfebooks.com/stages/{title}/", title=title,
        text=f"{title}\nCompétences requises\n{body}",
    )  # fmt: skip


OFFERS = [
    offer("comptable", "- Comptabilité générale\n- Excel"),
    offer("backend", "- Python\n- FastAPI\n- Docker"),
    offer("data", "- Python\n- Spark"),
]


def test_quick_ranking_uses_query_and_cv_skills() -> None:
    ranked = prefilter(OFFERS, "Python", cv())
    assert [r.offer.title for r in ranked] == ["backend", "data", "comptable"]
    assert ranked[0].query_terms and set(ranked[0].cv_skills) >= {"FastAPI", "Docker"}
    assert ranked[-1].score == 0


class FakeSource(PfeBooks):
    def __init__(self, offers: list[SourceOffer], fail: bool = False) -> None:
        super().__init__()
        self.offers, self.fail, self.calls = offers, fail, 0
        self.requests: list[tuple[str, int]] = []
        self.logo_pages: list[str] = []

    def search(
        self, keywords: str, location: str, count: int = 30
    ) -> tuple[list[SourceOffer], bool]:
        self.calls += 1
        self.requests.append((keywords, count))
        if self.fail:
            raise SourceError("pfebooks_unreachable_or_timeout")
        return self.offers, False

    def logo(self, offer_url: str) -> str | None:  # no network in tests
        self.logo_pages.append(offer_url)
        return (
            "https://pfebooks.com/wp-content/uploads/2026/12/backend-logo.png"
            if "backend" in offer_url
            else None
        )


class Model:
    """Extraction drafts read from the offer text itself: every '- X' line is a skill."""

    name = "fake"

    def complete(self, request: CompletionRequest) -> Completion:
        content = request.messages[1].content
        if content.startswith("TASK: header"):
            keys = ("title", "company", "location", "contract_type", "duration", "work_mode",
                    "experience", "education")  # fmt: skip
            return Completion(content=json.dumps(dict.fromkeys(keys)))
        names = [line[2:].strip() for line in content.splitlines() if line.startswith("- ")]
        items = [{"name": n, "category": "technical", "strength": "mandatory"} for n in names]
        return Completion(content=json.dumps({"items": items}))


def router() -> CascadeRouter:
    return CascadeRouter([LlmGateway(Model(), "fake")])


def test_agent_analyses_the_top_offers_and_ranks_them_by_score() -> None:
    result = run_search(cv(), "Python", "Tunisie", FakeSource(OFFERS), router(), None, 2)
    assert [s.node for s in result.steps] == [
        "plan", "search", "prefilter", "analyse", "analyse", "rank",
    ]  # fmt: skip
    assert result.found == 3 and result.analysed == 2
    first, second = result.hits  # 'comptable' names nothing of the CV: not listed
    assert first.offer.title == "backend" and first.analysis is not None
    assert first.analysis.score is not None and first.analysis.mandatory == "3/3"
    assert second.offer.title == "data" and second.analysis is not None
    assert "Spark" in second.analysis.gaps
    assert result.linkedin.url.startswith("https://www.linkedin.com/")


def test_source_down_gives_an_explained_empty_result() -> None:
    source = FakeSource([], fail=True)
    result = run_search(cv(), "Python", "Tunisie", source, router(), None, 2)
    assert result.hits == [] and "indisponible" in result.steps[1].detail
    assert source.calls == 1


def test_graph_compiles_with_the_expected_nodes() -> None:
    graph: Any = build_graph(cv(), FakeSource(OFFERS), router(), None)
    assert {"plan", "search", "prefilter", "analyse", "rank"} <= set(graph.get_graph().nodes)


def test_api_needs_an_analysed_cv() -> None:
    with TestClient(create_app(Settings(web_dir=None))) as client:
        response = client.post(
            "/api/v1/search/internships", json={"cv_id": "absent", "query": "Python"}
        )
        assert response.status_code == 404
        assert response.json()["detail"]["code"] == "unknown_cv"


def page(organisation: str) -> str:
    """A synthetic offer page with Yoast-like and JobPosting JSON-LD blocks."""
    return (
        '<script type="application/ld+json" class="yoast-schema-graph">{"@graph": [{"@type":'
        ' "Organization", "logo": {"url": "https://pfebooks.com/wp-content/uploads/pfebooks_logo.png"}}]}'
        '</script><script type="application/ld+json">{"@type": "JobPosting", '
        f'"hiringOrganization": {organisation}}}</script>'
    )


def test_company_logo_comes_from_the_job_posting_never_the_site() -> None:
    logo = "https://pfebooks.com/wp-content/uploads/2026/11/exemple-logo.jpeg"
    assert parse_logo(page(f'{{"name": "Exemple", "logo": "{logo}"}}')) == logo
    assert parse_logo(page(f'{{"logo": {{"url": "{logo}"}}}}')) == logo
    site = "https://pfebooks.com/wp-content/uploads/2026/11/pfebooks_logo_rgb.png"
    assert parse_logo(page(f'{{"logo": "{site}"}}')) is None  # the site's own logo
    assert parse_logo(page('{"logo": "https://tracker.example/pixel.png"}')) is None
    assert parse_logo(page('{"logo": "https://pfebooks.com/wp-content/uploads/x.php"}')) is None
    assert parse_logo('<script type="application/ld+json">{broken</script>') is None
    assert PfeBooks().logo("https://example.com/not-an-offer/") is None  # no request


def test_logos_are_read_for_the_analysed_offers_only() -> None:
    source = FakeSource(OFFERS)
    result = run_search(cv(), "Python", "Tunisie", source, router(), None, 2)
    assert len(source.logo_pages) == 2  # the 2 analysed offers, not the third
    backend = next(h for h in result.hits if h.offer.title == "backend")
    assert backend.offer.logo and backend.offer.logo.endswith("backend-logo.png")
    assert all(h.offer.logo is None for h in result.hits if h.offer.title != "backend")


def test_spontaneous_search_reads_the_cv_then_searches_its_fields_and_skills() -> None:
    source = FakeSource(OFFERS)
    result = run_search(cv(), None, "Tunisie", source, router(), None, 2)
    assert result.mode == "profile" and result.query == "" and result.expanded == []
    assert result.interests is not None
    keywords = result.interests.keywords
    assert {"DevOps", "Backend", "Docker", "FastAPI"} <= set(keywords) and len(keywords) <= 6
    # latest offers first, then one request per keyword drawn from the CV (1 req/s)
    assert source.requests == [("", PROFILE_FETCH), *((k, SOURCE_FETCH) for k in keywords)]
    assert result.hits[0].offer.title == "backend" and not result.hits[0].query_terms
    assert set(result.hits[0].cv_fields) >= {"Backend", "DevOps & Cloud"}
    assert "comptable" not in [h.offer.title for h in result.hits]  # names nothing of the CV
    assert f"keywords=stage+{keywords[0]}" in result.linkedin.url


def test_reading_the_cv_counts_proofs_and_stated_intent() -> None:
    profile = cv()
    profile.identity.presentation = "Je souhaite un stage en NLP et LLM."
    read = read_cv(profile)
    fields = {f.field: f for f in read.fields}
    assert fields["NLP"].stated and fields["IA générative & LLM"].stated  # intent, no project
    assert fields["Backend"].skills == ["FastAPI"] and not fields["Backend"].stated
    assert "Intelligence artificielle" not in fields  # root dropped next to precise AI fields
    assert "Langages" not in fields  # 'Python' is a language, not a field of interest
    assert all(not concept_domain(k) for k in read.keywords if k in read.skills)


def test_the_candidate_chooses_how_many_offers_are_analysed() -> None:
    many = [offer(f"backend-{i}", "- Python\n- FastAPI") for i in range(6)]
    result = run_search(cv(), "Python", "Tunisie", FakeSource(many), router(), None, 5)
    assert result.analysed == 5 and len(result.hits) == 6
    with TestClient(create_app(Settings(web_dir=None))) as client:
        for analyse in (0, 31):
            body = {"cv_id": "absent", "query": "Python", "analyse": analyse}
            assert client.post("/api/v1/search/internships", json=body).status_code == 422


def test_stream_announces_candidates_then_each_analysis_then_the_result() -> None:
    events = list(stream_search(cv(), "Python", "Tunisie", FakeSource(OFFERS), router(), None, 2))
    kinds = [e["type"] for e in events if e["type"] != "step"]
    assert kinds == ["candidates", "analysed", "analysed", "done"]
    candidates = next(e for e in events if e["type"] == "candidates")
    assert candidates["found"] == 3 and len(candidates["queued"]) == 2
    assert all(hit["analysis"] is None for hit in candidates["hits"])
    first = next(e for e in events if e["type"] == "analysed")
    assert first["url"] == candidates["queued"][0] and first["analysis"]["score"] is not None
    assert sum(e["type"] == "step" for e in events) == 6
    assert events[-1]["result"].analysed == 2


def test_stream_api_needs_an_analysed_cv() -> None:
    with TestClient(create_app(Settings(web_dir=None))) as client:
        response = client.post("/api/v1/search/internships/stream", json={"cv_id": "absent"})
        assert response.status_code == 404
        short = client.post(
            "/api/v1/search/internships/stream", json={"cv_id": "absent", "query": "x"}
        )
        assert short.status_code == 422  # a query, when given, has 2 characters at least


def test_an_imported_linkedin_offer_gets_the_same_analysis() -> None:
    app = create_app(Settings(web_dir=None))
    with TestClient(app) as client:
        app.state.llm = router()
        cv_id = app.state.analyses.put(EXTRACTION, {line.id: line for line in LINES})
        text = "Stage PFE\nCompétences requises\n- Python\n- Docker\n- Kubernetes"
        body = {"cv_id": cv_id, "text": text, "title": "Stage DevOps", "company": "Exemple"}
        response = client.post("/api/v1/search/imported", json=body)
        assert response.status_code == 200, response.text
        verdict = response.json()
        assert verdict["status"] == "completed" and verdict["score"] is not None
        assert verdict["mandatory"] == "1.8/3"  # Docker, Kubernetes only listed in this CV
        short = client.post("/api/v1/search/imported", json={**body, "text": "trop court"})
        assert short.status_code == 422
        unknown = client.post("/api/v1/search/imported", json={**body, "cv_id": "absent"})
        assert unknown.status_code == 404


def test_warming_reads_exactly_what_the_next_search_reads() -> None:
    # The search after a warm-up is served from the 1 h cache: same keywords, same counts.
    warmed, searched = FakeSource(OFFERS), FakeSource(OFFERS)
    warm_sources(cv(), None, "Tunisie", warmed, analyse_top=10)
    run_search(cv(), None, "Tunisie", searched, router(), None, 10)
    assert warmed.requests == searched.requests and warmed.logo_pages == []
    query = FakeSource(OFFERS)
    warm_sources(cv(), "Python", "Tunisie", query, analyse_top=20)
    assert query.requests == [("Python", SOURCE_FETCH)]
    warm_sources(cv(), None, "Tunisie", FakeSource([], fail=True))  # a source down: no error


def test_warm_api_answers_at_once_for_an_analysed_cv_only() -> None:
    app = create_app(Settings(web_dir=None))
    with TestClient(app) as client:
        assert client.post("/api/v1/search/warm", json={"cv_id": "absent"}).status_code == 404
        app.state.pfebooks = FakeSource(OFFERS)
        app.state.keejob.pool = lambda: ([], True)  # no network in tests
        cv_id = app.state.analyses.put(EXTRACTION, {line.id: line for line in LINES})
        response = client.post("/api/v1/search/warm", json={"cv_id": cv_id})
        assert response.status_code == 202 and "started" in response.json()


def test_two_slots_analyse_two_offers_per_step_and_stream_each() -> None:
    many = [offer(f"backend-{i}", "- Python\n- FastAPI") for i in range(4)]
    events = list(stream_search(cv(), "Python", "Tunisie", FakeSource(many), router(), None, 3, 2))
    steps = [e["step"]["node"] for e in events if e["type"] == "step"]
    assert steps == ["plan", "search", "prefilter", "analyse", "analyse", "rank"]
    analysed = [e["url"] for e in events if e["type"] == "analysed"]
    assert len(analysed) == len(set(analysed)) == 3  # every offer once, as soon as ready
    assert events[-1]["result"].analysed == 3


def test_a_new_cv_version_is_a_large_change_only_when_the_search_would_differ() -> None:
    old = read_cv(cv())
    assert compare(None, old, "cv-1").first and compare(None, old, "cv-1").major
    same = compare(old, read_cv(cv()), "cv-2")
    assert not same.major and same.reasons == ["mêmes domaines et mêmes mots-clés de recherche"]

    richer = cv()  # one more listed skill of a field already there: a light change
    richer.skills.append(Skill(name="Flask", evidence=["p1-l10"]))
    light = compare(old, read_cv(richer), "cv-3")
    assert light.added_skills == ["Flask"] and not light.major

    moved = cv()  # a new target role, new skills: the agent would search other offers
    moved.identity.target_role = "Stage Data Science"
    moved.skills += [Skill(name=n, evidence=["p1-l11"]) for n in ("Pandas", "Spark", "Tableau")]
    large = compare(old, read_cv(moved), "cv-4")
    assert large.major and any(r.startswith("poste visé") for r in large.reasons)


def test_search_words_come_from_repeated_project_terms_and_the_presentation() -> None:
    profile = cv()
    profile.experience.append(
        Entry(
            kind="experience",
            title="Stage",
            highlights=["Conteneurs Docker en production"],
            technologies=["Docker"],
            evidence=["p1-l7"],
        )  # fmt: skip
    )
    profile.identity.presentation = "Je souhaite un stage en NLP et en cybersécurité."
    read = read_cv(profile)
    docker = next(t for t in read.summary if t.name == "Docker")
    assert (docker.entries, docker.count) == (2, 4)  # repeated: the right way
    assert read.summary[0].name == "Docker"
    assert read.intents == ["Cybersécurité", "NLP"]  # wanted, shown nowhere else in the CV
    assert {"Docker", "NLP", "Cybersécurité"} <= set(read.keywords) and len(read.keywords) <= 6


def test_an_offer_naming_a_presentation_intent_ranks_higher() -> None:
    nlp = offer("nlp", "- Traitement du langage NLP")
    plain = prefilter([nlp], "", cv())[0].score
    assert prefilter([nlp], "", cv(), intents=["NLP"])[0].score == plain + 0.5


def test_the_candidate_removes_and_adds_search_keywords() -> None:
    words = ["DevOps", "Backend", "Docker"]
    choice = KeywordChoice(added=["Kubernetes", "docker"], removed=["devops"])
    assert apply_choice(words, choice) == ["Backend", "Docker", "Kubernetes"]
    assert apply_choice(words, None) == words
    many = KeywordChoice(added=[f"Outil{i}" for i in range(8)])
    assert len(apply_choice(words, many)) == 8  # 9 requests at most with the latest offers


def test_a_spontaneous_search_uses_the_candidate_keywords() -> None:
    source = FakeSource([*OFFERS, offer("k8s", "- Kubernetes\n- Helm")])
    choice = KeywordChoice(added=["Kubernetes"], removed=["Docker"])
    result = run_search(cv(), None, "Tunisie", source, router(), None, 2, choice=choice)
    assert result.interests is not None
    keywords = result.interests.keywords
    assert "Kubernetes" in keywords and "Docker" not in keywords
    assert ("Kubernetes", SOURCE_FETCH) in source.requests
    assert ("Docker", SOURCE_FETCH) not in source.requests
    k8s = next(hit for hit in result.hits if hit.offer.title == "k8s")
    assert k8s.prefilter > 0  # the added word counts in the ranking, never as a CV skill
