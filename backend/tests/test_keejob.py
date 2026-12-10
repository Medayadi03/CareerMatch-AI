"""keejob.com source, applied offers excluded, replacement analysis (synthetic pages only)."""

import json
from datetime import date

from fastapi.testclient import TestClient
from test_ats import EXTRACTION, LINES
from test_search import OFFERS, FakeSource, cv, router

from app.core.config import Settings
from app.main import create_app
from app.search.agent import run_search
from app.search.keejob import Keejob, listing_url, parse_listing, parse_offer
from app.search.models import SourceOffer
from app.search.pfebooks import SourceError

TODAY = date(2026, 12, 10)

LISTING = """<html><body>
<article><a href="/offres-emploi/entreprises/1/exemple/"><img
 src="/media/recruiter/recruiter_1/logo-exemple.png.300x300.png"></a>
<h2><a href="/offres-emploi/101/stage-pfe-data/?source=search">Stage PFE Data</a></h2></article>
<article><a href="/offres-emploi/entreprises/2/autre/"><i class="fas fa-building"></i></a>
<h2><a href="/offres-emploi/102/stage-devops/?source=search">Stage DevOps</a></h2></article>
<article><p>Publicité sans offre</p></article>
<a href="?keywords=stage&amp;page=2">2</a>
</body></html>"""


def posting(**changes: object) -> str:
    data: dict[str, object] = {
        "@context": "https://schema.org/",
        "@type": "JobPosting",
        "title": "Stage PFE Data &amp; IA",
        "description": "<p>Missions</p><ul><li>Python</li><li>SQL</li></ul>",
        "employmentType": "INTERN",
        "datePosted": "2026-12-09",
        "validThrough": "2027-01-08T23:59:59",
        "hiringOrganization": {"@type": "Organization", "name": "Entreprise Exemple"},
        "jobLocation": {
            "@type": "Place",
            "address": {"addressLocality": "Tunis", "addressRegion": "Tunis"},
        },
        **changes,
    }
    return f'<script type="application/ld+json">{json.dumps(data)}</script>'


def test_search_page_gives_offer_links_logos_and_next_page() -> None:
    found, more = parse_listing(LISTING)
    assert found == [
        (
            "https://www.keejob.com/offres-emploi/101/stage-pfe-data/",
            "https://www.keejob.com/media/recruiter/recruiter_1/logo-exemple.png.300x300.png",
        ),
        ("https://www.keejob.com/offres-emploi/102/stage-devops/", None),
    ]
    assert more is True
    assert listing_url("stage", 2) == "https://www.keejob.com/offres-emploi/?keywords=stage&page=2"


def test_offer_comes_from_the_job_posting_data() -> None:
    url = "https://www.keejob.com/offres-emploi/101/stage-pfe-data/"
    logo = "https://www.keejob.com/media/recruiter/recruiter_1/logo.png"
    offer = parse_offer(posting(), url, logo, 20_000, TODAY)
    assert offer is not None and offer.source == "keejob"
    assert offer.title == "Stage PFE Data & IA" and offer.company == "Entreprise Exemple"
    assert offer.location == "Tunis" and offer.types == ["Stage"] and offer.logo == logo
    assert "- Python" in offer.text and "Entreprise : Entreprise Exemple" in offer.text


def test_expired_foreign_logo_and_non_internship_offers_are_handled() -> None:
    url = "https://www.keejob.com/offres-emploi/101/x/"
    assert parse_offer(posting(validThrough="2026-12-01"), url, None, 20_000, TODAY) is None
    job = posting(employmentType="FULL_TIME", title="Comptable confirmé")
    assert parse_offer(job, url, None, 20_000, TODAY) is None
    titled = parse_offer(posting(employmentType="FULL_TIME"), url, None, 20_000, TODAY)
    assert titled is not None  # 'Stage PFE' in the title is enough
    foreign = parse_offer(posting(), url, "https://ailleurs.example/logo.png", 20_000, TODAY)
    assert foreign is not None and foreign.logo is None
    assert parse_offer("<html>pas de données</html>", url, None, 20_000, TODAY) is None


class FakeKeejob(Keejob):
    def __init__(self, pages: dict[str, str]) -> None:
        super().__init__()
        self.pages = pages
        self.requested: list[str] = []

    def _fetch(self, url: str) -> str:
        self.requested.append(url)
        if url not in self.pages:
            raise SourceError("keejob_unreachable_or_timeout")
        return self.pages[url]


def test_pool_reads_listing_then_offers_once_per_hour() -> None:
    pages = {
        listing_url("stage"): LISTING,
        listing_url("stage", 2): "<html></html>",
        listing_url("pfe"): LISTING,
        "https://www.keejob.com/offres-emploi/101/stage-pfe-data/": posting(),
        # 102 unreachable: skipped, the others are kept
    }
    source = FakeKeejob(pages)
    offers, cached = source.pool(TODAY)
    assert [o.url for o in offers] == ["https://www.keejob.com/offres-emploi/101/stage-pfe-data/"]
    assert cached is False and len(source.requested) == 6  # pfe page 2 fails: skipped
    again, cached = source.pool(TODAY)
    assert cached is True and again == offers and len(source.requested) == 6


def test_only_keejob_offer_pages_are_ever_requested() -> None:
    try:
        Keejob()._fetch("https://www.keejob.com/jobseeker/account/")
    except SourceError as error:
        assert str(error) == "keejob_unexpected_url"
    else:  # pragma: no cover
        raise AssertionError("a page outside /offres-emploi/ was requested")


class FixedPool(Keejob):
    def __init__(self, offers: list[SourceOffer], fail: bool = False) -> None:
        super().__init__()
        self.offers, self.fail = offers, fail

    def pool(self, today: date | None = None) -> tuple[list[SourceOffer], bool]:
        if self.fail:
            raise SourceError("keejob_unreachable_or_timeout")
        return self.offers, True


KEEJOB_OFFER = SourceOffer(
    source="keejob",
    url="https://www.keejob.com/offres-emploi/7/stage-python/",
    title="stage-python",
    location="Sousse",
    text="stage-python\nCompétences requises\n- Python\n- FastAPI\n- Docker\n- SQL",
    logo="https://www.keejob.com/media/recruiter/logo.png",
)


def test_both_sources_are_ranked_together_and_applied_offers_are_excluded() -> None:
    applied = frozenset({"https://pfebooks.com/stages/backend/"})
    result = run_search(
        cv(), "Python", "Tunisie", FakeSource(OFFERS), router(), None, 2, 1,
        [FixedPool([KEEJOB_OFFER])], applied,
    )  # fmt: skip
    urls = [h.offer.url for h in result.hits]
    assert KEEJOB_OFFER.url in urls and "https://pfebooks.com/stages/backend/" not in urls
    assert result.analysed == 2  # the applied offer is replaced, the count stays
    search, prefilter = result.steps[1].detail, result.steps[2].detail
    assert "keejob.com — 1 offres de stage (cache)" in search
    assert "1 déjà postulées écartées" in prefilter
    keejob = next(h for h in result.hits if h.offer.source == "keejob")
    assert keejob.offer.logo == KEEJOB_OFFER.logo  # from the search page, no extra request


def test_a_listed_offer_keeps_the_logo_of_its_search_page() -> None:
    result = run_search(
        cv(), "Python", "Tunisie", FakeSource(OFFERS), router(), None, 1, 1,
        [FixedPool([KEEJOB_OFFER])],
    )  # fmt: skip
    keejob = next(h for h in result.hits if h.offer.source == "keejob")
    assert keejob.analysis is None and keejob.offer.logo == KEEJOB_OFFER.logo


def test_place_filter_and_a_failing_site_do_not_stop_the_search() -> None:
    elsewhere = run_search(
        cv(), "Python", "Tunis", FakeSource(OFFERS), router(), None, 1, 1,
        [FixedPool([KEEJOB_OFFER])],
    )  # fmt: skip
    assert all(h.offer.source != "keejob" for h in elsewhere.hits)  # Sousse is not Tunis
    down = run_search(
        cv(), "Python", "Tunisie", FakeSource(OFFERS), router(), None, 1, 1,
        [FixedPool([], fail=True)],
    )  # fmt: skip
    assert down.found == 3 and "keejob.com indisponible" in down.steps[1].detail


def test_a_listed_offer_is_analysed_on_demand_only_from_known_sites() -> None:
    app = create_app(Settings(web_dir=None))
    with TestClient(app) as client:
        app.state.llm = router()
        cv_id = app.state.analyses.put(EXTRACTION, {line.id: line for line in LINES})
        body = {"cv_id": cv_id, "offer": KEEJOB_OFFER.model_dump()}
        response = client.post("/api/v1/search/offer", json=body)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["analysis"]["score"] is not None and result["logo"] == KEEJOB_OFFER.logo
        foreign = {**KEEJOB_OFFER.model_dump(), "url": "https://ailleurs.example/offre/"}
        refused = client.post("/api/v1/search/offer", json={**body, "offer": foreign})
        assert refused.status_code == 422
        linkedin = {**KEEJOB_OFFER.model_dump(), "source": "linkedin"}
        assert (
            client.post("/api/v1/search/offer", json={**body, "offer": linkedin}).status_code == 422
        )
        unknown = client.post("/api/v1/search/offer", json={**body, "cv_id": "absent"})
        assert unknown.status_code == 404
