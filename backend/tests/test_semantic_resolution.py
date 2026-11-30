import json

import pymupdf
import pytest

from app.core.config import Settings
from app.documents.hybrid import OllamaLlm, SpacyNer, extract_hybrid
from app.documents.hybrid_models import CandidateExtraction, CandidateRegion
from app.documents.models import ParsedDocument
from app.documents.parser import parse_pdf
from app.documents.pipeline import analyze_document
from app.documents.reconciliation import revise_hierarchy
from app.documents.structured import extract_structure


def document(text: str) -> ParsedDocument:
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 50), text, fontsize=10)
        return parse_pdf(pdf.tobytes())


def unknown_heading() -> ParsedDocument:
    return document(
        "Skills\nPython\nEngineering portfolio\nAtlas\nDescription : API Rust\nTechnologies : Rust"
    )


def revision() -> CandidateRegion:
    return CandidateRegion(
        section="projects",
        line_ids=[f"p1-l{i}" for i in range(3, 7)],
        heading_line_ids=["p1-l3"],
        entry_key="atlas",
    )


def test_weak_section_is_revised_without_changing_original_or_order() -> None:
    doc = unknown_heading()
    original = extract_structure(doc)
    before = original.model_dump()
    revised, decisions = revise_hierarchy(doc, original, [revision()])
    assert original.model_dump() == before
    assert decisions[0].status == "accepted"
    assert decisions[0].baseline == ["skills"]
    assert [p.section for p in revised.passages] == ["skills", "projects", "projects", "projects"]
    assert [p.evidence.quote for p in revised.passages] == [
        "Python",
        "Atlas",
        "Description : API Rust",
        "Technologies : Rust",
    ]
    assert len([s for s in revised.sections if s.section == "projects"]) == 1


@pytest.mark.parametrize(
    ("ids", "reason"),
    [
        (["p99-l1"], "unknown_line_id"),
        (["p1-l4", "p1-l3"], "noncontiguous_or_reordered_lines"),
        (["p1-l3", "p1-l5"], "noncontiguous_or_reordered_lines"),
    ],
)
def test_bad_memberships_preserve_baseline(ids: list[str], reason: str) -> None:
    doc = unknown_heading()
    baseline = extract_structure(doc)
    region = CandidateRegion(section="unclassified", line_ids=ids)
    selected, decisions = revise_hierarchy(doc, baseline, [region])
    assert selected == baseline
    assert decisions[0].reason == reason


def test_overlapping_proposals_do_not_last_write_win() -> None:
    doc = unknown_heading()
    baseline = extract_structure(doc)
    selected, decisions = revise_hierarchy(doc, baseline, [revision(), revision()])
    assert selected == baseline
    assert all(d.status == "unresolved" for d in decisions)


def test_explicit_section_conflict_is_visible() -> None:
    doc = document("Experience\nStage fictif\nDescription : API")
    baseline = extract_structure(doc)
    region = CandidateRegion(
        section="education",
        line_ids=["p1-l1", "p1-l2", "p1-l3"],
        heading_line_ids=["p1-l1"],
        entry_key="degree",
    )
    selected, decisions = revise_hierarchy(doc, baseline, [region])
    assert selected == baseline
    assert decisions[0].reason == "explicit_heading_disagreement"


def test_two_explicit_projects_cannot_be_merged() -> None:
    doc = document(
        "Projet : Atlas\nDescription : API Python\nProjet : Boreal\nDescription : Interface React"
    )
    baseline = extract_structure(doc)
    region = CandidateRegion(
        section="projects", line_ids=[f"p1-l{i}" for i in range(1, 5)], entry_key="one"
    )
    selected, decisions = revise_hierarchy(doc, baseline, [region])
    assert selected == baseline
    assert decisions[0].reason == "would_merge_explicit_entries"


def test_two_columns_are_read_left_then_right_and_not_merged() -> None:
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        # Deliberately insert the right column first, with interleaving vertical positions.
        page.insert_text((320, 60), "Projects\nAtlas\nDescription : API Python", fontsize=10)
        page.insert_text((50, 50), "Skills\nSQL\nDocker", fontsize=10)
        doc = parse_pdf(pdf.tobytes())
    baseline = extract_structure(doc)
    lines = baseline.layout.pages[0].lines
    assert [line.text for line in lines] == [
        "Skills",
        "SQL",
        "Docker",
        "Projects",
        "Atlas",
        "Description : API Python",
    ]
    assert [line.column for line in lines] == [0, 0, 0, 1, 1, 1]
    # Use a category with no heading to make the column-crossing refusal observable.
    region = CandidateRegion(section="skills", line_ids=["p1-l2", "p1-l3", "p1-l4"])
    _, decisions = revise_hierarchy(doc, baseline, [region])
    assert decisions[0].status == "unresolved"


def test_real_provider_receives_line_order_not_raw_block_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from io import BytesIO
    from urllib.request import Request

    class Opener:
        def open(self, request: Request, timeout: float) -> BytesIO:
            assert isinstance(request.data, bytes)
            body = json.loads(request.data)
            content = json.loads(body["messages"][1]["content"])
            assert [line["id"] for line in content["ordered_lines"]] == ["p1-l1", "p1-l2"]
            assert "blocks" not in content
            return BytesIO(
                json.dumps(
                    {
                        "done": True,
                        "done_reason": "stop",
                        "message": {"content": '{"sections":[],"regions":[]}'},
                        "prompt_eval_count": 123,
                        "eval_count": 12,
                        "total_duration": 1000,
                    }
                ).encode()
            )

    monkeypatch.setattr("app.documents.hybrid.build_opener", lambda *args: Opener())
    provider = OllamaLlm(Settings())
    provider.extract(document("Skills\nPython"), [])
    assert provider.usage and provider.usage.prompt_eval_count == 123


def test_pipeline_exposes_consolidated_profile_and_original_baseline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doc = unknown_heading()
    proposal = CandidateExtraction(regions=[revision()], sections=[])
    payload = proposal.model_dump()
    payload["sections"] = [
        {
            "section": "projects",
            "facts": [
                {
                    "field": "technology",
                    "value": "Rust",
                    "block_id": "p1-b1",
                    "quote": "Technologies : Rust",
                    "assertion": "learning",
                }
            ],
        }
    ]
    proposal = CandidateExtraction.model_validate(payload)
    monkeypatch.setattr(SpacyNer, "extract", lambda self, doc: [])
    monkeypatch.setattr(OllamaLlm, "extract", lambda self, doc, entities: proposal)
    result = analyze_document(doc, hybrid_settings=Settings())
    assert result.baseline_profile is not None and result.baseline_profile.projects == []
    assert result.profile is not None and len(result.profile.projects) == 1
    assert result.profile.projects[0].title and result.profile.projects[0].title.value == "Atlas"
    tech = result.profile.projects[0].technologies[0]
    assert tech.value == "Rust" and tech.assertion == "learning" and tech.method == "local_llm"
    assert tech.context.quote == doc.pages[0].blocks[0].text
    assert result.hybrid is not None and result.hybrid.decisions[0].status == "accepted"
    assert "resolved_structure" not in result.hybrid.model_dump()
    assert result.extraction_status == "review_required"


def test_missing_regions_and_failure_keep_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(SpacyNer, "extract", lambda self, doc: [])
    monkeypatch.setattr(
        OllamaLlm, "extract", lambda self, doc, entities: CandidateExtraction(sections=[])
    )
    doc = unknown_heading()
    report = extract_hybrid(doc, Settings())
    assert "no_semantic_regions_baseline_hierarchy_preserved" in report.warnings
    assert report.resolved_structure == extract_structure(doc)


def test_missing_model_heading_flag_does_not_turn_section_title_into_project() -> None:
    doc = document("Projects\nAtlas\nDescription : API Python")
    region = CandidateRegion(
        section="projects", line_ids=["p1-l1", "p1-l2", "p1-l3"], entry_key="a"
    )
    revised, decisions = revise_hierarchy(doc, extract_structure(doc), [region])
    assert decisions[0].status == "accepted"
    assert [p.evidence.quote for p in revised.passages] == ["Atlas", "Description : API Python"]


def test_reference_identity_disagreement_cannot_replace_candidate() -> None:
    doc = document("Nom : Alex Exemple\nReferences\nNom : Camille Temoin")
    region = CandidateRegion(section="identity", line_ids=["p1-l3"])
    revised, decisions = revise_hierarchy(doc, extract_structure(doc), [region])
    assert revised == extract_structure(doc)
    assert decisions[0].reason == "reference_cannot_be_candidate_identity"


def test_conflicting_title_and_intentions_remain_visible(monkeypatch: pytest.MonkeyPatch) -> None:
    doc = document("Projet : Atlas\nDescription : Alias\nTechnologies : Python")
    payload = {
        "regions": [],
        "sections": [
            {
                "section": "projects",
                "facts": [
                    {
                        "field": "title",
                        "value": "Alias",
                        "quote": "Description : Alias",
                        "block_id": "p1-b1",
                        "assertion": "mentioned",
                    },
                    *[
                        {
                            "field": "technology",
                            "value": "Python",
                            "quote": "Technologies : Python",
                            "block_id": "p1-b1",
                            "assertion": assertion,
                        }
                        for assertion in ("used", "desired")
                    ],
                ],
            }
        ],
    }
    monkeypatch.setattr(SpacyNer, "extract", lambda self, doc: [])
    monkeypatch.setattr(
        OllamaLlm,
        "extract",
        lambda self, doc, entities: CandidateExtraction.model_validate(payload),
    )
    result = analyze_document(doc, hybrid_settings=Settings())
    assert result.profile is not None and result.hybrid is not None
    assert result.profile.projects[0].title and result.profile.projects[0].title.value == "Atlas"
    assert result.profile.projects[0].technologies[0].assertion_method == "not_interpreted"
    assert {d.reason for d in result.hybrid.decisions} >= {
        "field_value_disagreement_baseline_retained",
        "conflicting_technology_intentions",
    }


def test_no_live_model_keeps_canonical_profile_equal_to_baseline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.documents.hybrid import HybridUnavailable

    def unavailable(self: OllamaLlm, doc: ParsedDocument, entities: object) -> CandidateExtraction:
        raise HybridUnavailable("model_unavailable_or_invalid_output")

    monkeypatch.setattr(SpacyNer, "extract", lambda self, doc: [])
    monkeypatch.setattr(OllamaLlm, "extract", unavailable)
    result = analyze_document(unknown_heading(), hybrid_settings=Settings())
    assert result.profile == result.baseline_profile
    assert result.structure == result.baseline_structure
    assert result.hybrid and result.hybrid.status == "unavailable"


def test_revised_inline_project_title_keeps_value_without_label() -> None:
    from app.documents.profile import extract_profile

    doc = document("Projects\nProjet : Atlas\nDescription : API Python")
    region = CandidateRegion(section="projects", line_ids=["p1-l2", "p1-l3"], entry_key="a")
    revised, _ = revise_hierarchy(doc, extract_structure(doc), [region])
    profile = extract_profile(doc, revised)
    assert profile.projects[0].title and profile.projects[0].title.value == "Atlas"


def test_partial_region_does_not_split_the_remaining_entry() -> None:
    from app.documents.profile import extract_profile

    doc = document("Projet : Atlas\nDescription : API\nTechnologies : Python")
    region = CandidateRegion(section="projects", line_ids=["p1-l1", "p1-l2"], entry_key="a")
    revised, _ = revise_hierarchy(doc, extract_structure(doc), [region])
    profile = extract_profile(doc, revised)
    assert len(profile.projects) == 1
    assert profile.projects[0].technologies[0].value == "Python"
