"""Technologies read on a blurred offer capture: corrected or flagged (synthetic data)."""

from app.documents.ocr import OcrInfo, fix_ocr_text
from app.extraction.models import CandidateProfile, Entry
from app.matching.matcher import match
from app.offers.models import OfferProfile, Requirement
from app.offers.verification import closest_technology, technology_lexicon, verify_requirements
from app.offers.view import ocr_warnings


def _req(name: str, strength: str = "mandatory") -> Requirement:
    return Requirement(
        name=name, category="technical", strength=strength, reason="model", source=name,
        evidence=["o-l1"],
    )  # fmt: skip


def test_misread_technologies_are_corrected_in_the_ocr_text() -> None:
    text = "Compétences : FastAPt, Kubemetes, Dockr, LangChian et PostgreSOL avec Pyt0rch."
    fixed, corrections = fix_ocr_text(text, technology_lexicon(), closest_technology)
    assert fixed == (
        "Compétences : FastAPI, Kubernetes, Docker, LangChain et PostgreSQL avec PyTorch."
    )
    assert "FastAPt -> FastAPI" in corrections


def test_ordinary_words_and_unknown_names_are_never_changed() -> None:
    for word in ("Stage", "Missions", "Profil", "Compétences", "Docket", "Flash", "Datanova"):
        assert closest_technology(word) is None, word
    text = "Stage PFE à Sfax : missions de recherche, profil curieux et rigoureux."
    assert fix_ocr_text(text, technology_lexicon(), closest_technology) == (text, [])


def test_numbers_are_never_turned_into_a_technology() -> None:
    text = "Sujet 53 : 35 heures, 10 places, budget 5000 et S3."
    assert fix_ocr_text(text, technology_lexicon(), closest_technology) == (text, [])


def test_extracted_requirements_are_checked_again() -> None:
    profile = OfferProfile(
        requirements=[
            _req("FastAPI"),
            _req("FastAPt", "optional"),  # same skill misread: merged, not duplicated
            _req("Kubemetes"),
            _req("Snowpark2"),  # tool-shaped, in no lexicon: flagged
            _req("Stakeholder management", "optional"),  # plain phrase: left as is
        ]
    )
    corrections, unverified = verify_requirements(profile)
    names = [r.name for r in profile.requirements]
    assert names == ["FastAPI", "Kubernetes", "Snowpark2", "Stakeholder management"]
    assert "FastAPt" in profile.requirements[0].aliases
    assert "Kubemetes" in profile.requirements[1].aliases
    assert corrections == ["FastAPt -> FastAPI", "Kubemetes -> Kubernetes"]
    assert unverified == ["Snowpark2"]
    assert profile.requirements[2].unverified


def test_unverified_technology_is_shown_but_not_scored() -> None:
    cv = CandidateProfile(
        document_sha256="0" * 64,
        projects=[Entry(kind="projects", title="API", technologies=["FastAPI"], evidence=["e"])],
    )
    flagged = _req("Snowpark2").model_copy(update={"unverified": True})
    with_flag = match(OfferProfile(requirements=[_req("FastAPI"), flagged]), cv)
    without = match(OfferProfile(requirements=[_req("FastAPI")]), cv)
    assert with_flag.score == without.score
    assert next(r for r in with_flag.requirements if r.name == "Snowpark2").kind == "unknown"


def test_unverified_names_are_reported_to_the_user() -> None:
    info = OcrInfo(
        engine="tesseract", languages="fra+eng", image_format="png", width=800, height=600,
        upscaled=False, lines=10, characters=400, mean_confidence=88.0,
        low_confidence_lines=[], unverified=["Snowpark2"], wall_ms=10.0,
    )  # fmt: skip
    warnings = ocr_warnings(info) or []
    assert any("Snowpark2" in w and "mal lue" in w for w in warnings)
