import pytest

from app.documents.hybrid_models import GroundedEntry, GroundedSection, HybridReport
from app.documents.parser import parse_pdf
from app.documents.pipeline import analyze_document
from scripts.validate_extraction import PROBES, Probe, compare, create_pdf, observations
from scripts.validate_hybrid import semantic_checks


@pytest.mark.parametrize("probe", PROBES[:10], ids=lambda p: p.name)
def test_supported_acceptance_cases(probe: Probe) -> None:
    result = analyze_document(parse_pdf(create_pdf(probe)))
    checks = compare(probe.expected, observations(result))
    assert all(c["passed"] for c in checks), checks


def test_acceptance_comparison_does_not_hide_missing_fields_or_extra_values() -> None:
    assert not compare({"name": None}, {})[0]["passed"]
    assert not compare({"phones": []}, {"phones": ["12345678"]})[0]["passed"]


def test_semantic_acceptance_rejects_missing_and_wrong_groupings() -> None:
    report = HybridReport(status="unavailable", model="synthetic", ner_model="synthetic")
    assert not any(semantic_checks("intent", report).values())
    assert not all(semantic_checks("grouping", report).values())
    report.status = "review_required"
    report.sections = [
        GroundedSection(
            section="projects",
            facts=[],
            entries=[
                GroundedEntry(id="a", facts=[], grouping_method="model_proposed"),
                GroundedEntry(id="b", facts=[], grouping_method="model_proposed"),
            ],
        )
    ]
    checks = semantic_checks("grouping", report)
    assert checks["two_projects"]
    assert not checks["available"] and not checks["Atlas"] and not checks["Boreal"]


@pytest.mark.parametrize(
    "text",
    [
        "Contact\n12345678",
        "Contact\nIdentifiant : 20 123 456",
        "Projects\nNumero de serie : 20 123 456",
        "Contact\n2020-2024",
    ],
)
def test_numbers_are_not_implicitly_contacts(text: str) -> None:
    result = analyze_document(parse_pdf(create_pdf(Probe("numeric", (text,), {}))))
    assert observations(result)["phones"] == []


def test_negative_and_desired_mentions_keep_context_without_claiming_use() -> None:
    text = "Projects\nAtlas\nJe ne maitrise pas Python. Je souhaite apprendre Docker."
    result = analyze_document(parse_pdf(create_pdf(Probe("intent", (text,), {}))))
    assert result.profile is not None
    mentions = result.profile.projects[0].technologies
    assert [m.value for m in mentions] == ["Python", "Docker"]
    assert all(m.interpretation == "mention_only" and m.review_required for m in mentions)
    assert all("ne maitrise pas" in m.context.quote for m in mentions)
    assert result.extraction_status == "review_required"
    assert result.quality.status == "ready"  # Text readability is not semantic correctness.


def test_compound_job_heading_keeps_exact_sources_and_does_not_split_bullet() -> None:
    text = (
        "Experience\nDeveloper - Exemple Alpha\n"
        "- Analyst - assistance de l'equipe\nDescription : API Python"
    )
    result = analyze_document(parse_pdf(create_pdf(Probe("job", (text,), {}))))
    assert result.profile is not None
    assert len(result.profile.experience) == 1
    entry = result.profile.experience[0]
    assert entry.title is not None and entry.title.value == "Developer"
    assert entry.organization is not None and entry.organization.value == "Exemple Alpha"
    assert entry.organization.sources[0].quote == entry.organization.value
    assert entry.organization.method == "heuristic"
