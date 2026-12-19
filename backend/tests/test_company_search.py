"""Company search (ADR-056): a company's subjects on pfebooks.com, analysed for the CV.
Synthetic offers, fake source and verdicts; no network, no model."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_ats import EXTRACTION, LINES
from test_search import FakeSource, cv, router

from app.core.config import Settings
from app.main import create_app
from app.search import company as company_search
from app.search.company import same_company, search_company
from app.search.models import OfferVerdict, SourceOffer


def offer(title: str, company: str | None, body: str) -> SourceOffer:
    return SourceOffer(
        source="pfebooks", url=f"https://pfebooks.com/stages/{title}/", title=title,
        company=company, text=f"{title}\nEntreprise : {company}\nCompétences requises\n{body}",
    )  # fmt: skip


OFFERS = [
    offer("assistant-rag", "DATANOVA SARL", "- Python\n- FastAPI\n- Docker"),
    offer("tableau-de-bord", "Data Nova", "- Power BI\n- SQL"),
    offer("comptabilite", "Datanova Tunisie", "- Comptabilité générale"),
    offer("mobile", "Novatech", "- Kotlin"),
    offer("partenariat", "Autre Société", "- Python\nEn partenariat avec Datanova."),
]
SCORES = {"assistant-rag": 82, "tableau-de-bord": 30, "comptabilite": 5}


def test_company_names_match_beyond_legal_form_case_and_spacing() -> None:
    for written in ("DATANOVA SARL", "Data Nova", "datanova tunisie", "Datanova"):
        assert same_company("Datanova", written), written
    assert not same_company("Datanova", "Novatech")
    assert not same_company("Datanova", None)


@pytest.fixture
def verdicts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    analysed: list[str] = []

    def fake(text: str, *_: Any) -> OfferVerdict:
        title = text.split("\n", 1)[0]
        analysed.append(title)
        return OfferVerdict(status="completed", score=SCORES.get(title), assessable=True)

    monkeypatch.setattr(company_search, "summarise", fake)
    return analysed


def test_subjects_of_the_company_are_split_into_relevant_and_others(verdicts: list[str]) -> None:
    result = search_company(cv(), "Datanova", FakeSource(OFFERS), router(), None)
    assert result.found == 3 and set(result.matched) == {
        "DATANOVA SARL",
        "Data Nova",
        "Datanova Tunisie",
    }
    assert [h.offer.title for h in result.relevant] == ["assistant-rag"]
    assert [o.offer.title for o in result.others] == ["tableau-de-bord", "comptabilite"]
    assert [o.offer.title for o in result.cited] == ["partenariat"]  # cites it, not mixed in
    assert "mobile" not in verdicts and "partenariat" not in verdicts
    assert [s.node for s in result.steps] == ["find", "match", "rank", "analyse", "logo", "split"]


def test_only_the_best_n_are_analysed_and_excluded_offers_stay_out(verdicts: list[str]) -> None:
    applied = frozenset({OFFERS[0].url})
    result = search_company(
        cv(), "Datanova", FakeSource(OFFERS), router(), None, analyse_top=1, exclude=applied
    )
    assert result.analysed == 1 and len(verdicts) == 1
    assert all(h.offer.url != OFFERS[0].url for h in result.relevant)
    assert any(o.score is None for o in result.others)  # listed, analysable on demand


def test_an_unreachable_site_gives_an_empty_answer_not_an_error(verdicts: list[str]) -> None:
    result = search_company(cv(), "Datanova", FakeSource(OFFERS, fail=True), router(), None)
    assert result.found == 0 and result.steps[0].node == "find" and verdicts == []


def test_company_search_api(verdicts: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api import search as search_api

    good = OfferVerdict(status="completed", score=70, assessable=True)
    monkeypatch.setattr(search_api, "summarise", lambda *_: good)
    app = create_app(Settings(web_dir=None, database_url=None))
    with TestClient(app) as client:
        app.state.pfebooks = FakeSource(OFFERS)
        cv_id = app.state.analyses.put(EXTRACTION, {line.id: line for line in LINES})
        answer = client.post("/api/v1/search/company", json={"cv_id": cv_id, "company": "Datanova"})
        assert answer.status_code == 200, answer.text
        assert answer.json()["relevant"][0]["analysis"]["score"] == 82
        missing = client.post(
            "/api/v1/search/company", json={"cv_id": "absent", "company": "Datanova"}
        )
        assert missing.status_code == 404
        short = client.post("/api/v1/search/company", json={"cv_id": cv_id, "company": "D"})
        assert short.status_code == 422
        # kept with the account: the page shows it again after another page or a reload
        last = client.get("/api/v1/me/last-company").json()
        assert last["cv_id"] == cv_id and last["result"]["company"] == "Datanova"
        assert [o["offer"]["title"] for o in last["result"]["others"]][0] == "tableau-de-bord"
        # a subject analysed on demand joins the relevant ones in the kept results
        other = last["result"]["others"][0]["offer"]
        analysed = client.post("/api/v1/search/offer", json={"cv_id": cv_id, "offer": other})
        assert analysed.status_code == 200, analysed.text
        kept = client.get("/api/v1/me/last-company").json()["result"]
        titles = [h["offer"]["title"] for h in kept["relevant"]]
        assert titles == ["assistant-rag", "tableau-de-bord"]
        assert all(o["offer"]["title"] != "tableau-de-bord" for o in kept["others"])


class LogoSource(FakeSource):
    def logo(self, offer_url: str) -> str | None:
        self.logo_pages.append(offer_url)
        return "https://pfebooks.com/wp-content/uploads/2026/12/datanova.png"


def test_one_logo_read_once_is_given_to_every_subject_of_the_company(
    verdicts: list[str],
) -> None:
    source = LogoSource(OFFERS)
    result = search_company(cv(), "Datanova", source, router(), None)
    assert len(source.logo_pages) == 1  # one offer page read, not one per subject
    logos = {h.offer.logo for h in result.relevant} | {o.offer.logo for o in result.others}
    assert logos == {"https://pfebooks.com/wp-content/uploads/2026/12/datanova.png"}


def test_the_sheet_classifies_missions_technologies_and_profile_and_checks_them() -> None:
    from app.offers.models import OfferProfile, Requirement
    from app.offers.sheet import sheet_of

    def need(name: str, category: str = "technical", group: str | None = None) -> Requirement:
        return Requirement(
            name=name, category=category, strength="mandatory", reason="test",
            source="- " + name, evidence=["o-l1"], group=group,
        )  # fmt: skip

    profile = OfferProfile(
        title="Assistant RAG",
        education="Bac+5 en informatique",
        requirements=[
            need("Python"),
            need("React", group="alt-1"),
            need("Angular", group="alt-1"),
            need("anglais", "language"),
            need("contact@datanova.example", "other"),
        ],  # fmt: skip
        responsibilities=["Concevoir le pipeline RAG", "Python", "écrire contact@x.example"],
        deliverables=["Rapport de stage"],
        duration="6 mois",
    )
    sheet = sheet_of(profile)
    assert sheet.technologies == ["Python", "React ou Angular"]  # one line for the group
    assert sheet.missions == ["Concevoir le pipeline RAG"]  # a bare skill, a contact: out
    assert sheet.profile == ["Bac+5 en informatique", "anglais"]
    assert sheet.deliverables == ["Rapport de stage"] and sheet.conditions == ["6 mois"]
    assert sheet.checked == 2
