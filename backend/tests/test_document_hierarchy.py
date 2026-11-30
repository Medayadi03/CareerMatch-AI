import pymupdf
import pytest

from app.documents.hybrid import ground_candidates
from app.documents.hybrid_models import CandidateExtraction
from app.documents.parser import parse_pdf
from app.documents.pipeline import ResumeAnalysis, analyze_document
from app.documents.structured import validate_evidence


def analyze_lines(lines: list[tuple[float, float, str, bool]], *, pages: int = 1) -> ResumeAnalysis:
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for x, y, text, bold in lines:
            page.insert_text((x, y), text, fontname="hebo" if bold else "helv", fontsize=10)
        if pages == 2:
            page = pdf.new_page()
            page.insert_text((50, 50), "Description : Suite de la mission.\nTechnologies : Docker")
        return analyze_document(parse_pdf(pdf.tobytes()))


def test_two_columns_and_header_are_planned_before_project_extraction() -> None:
    result = analyze_lines(
        [
            (50, 40, "Nom : Alex Exemple", True),
            (50, 60, "Etudiant ingenieur", False),
            (50, 80, "Objectif : travailler dans le domaine IA avec Python", False),
            (50, 100, "https://github.com/alex-example", False),
            (50, 140, "Skills", True),
            (50, 160, "SQL", False),
            (50, 180, "Docker", False),
            (50, 240, "Languages", True),
            (50, 260, "Francais", False),
            (310, 140, "Projects", True),
            (310, 160, "Atlas", True),
            (310, 180, "Description : API", False),
            (310, 200, "Technologies : Python, FastAPI", False),
            (310, 240, "Boreal", True),
            (310, 260, "Description : Interface", False),
            (310, 280, "Technologies : React", False),
        ]
    )
    assert result.structure is not None and result.profile is not None
    structure, profile = result.structure, result.profile
    assert structure.layout.pages[0].columns == 2
    assert len([s for s in structure.sections if s.section == "projects"]) == 1
    assert [p.title.value for p in profile.projects if p.title] == ["Atlas", "Boreal"]
    assert [[t.value for t in p.technologies] for p in profile.projects] == [
        ["Python", "FastAPI"],
        ["React"],
    ]
    assert [s.value for s in profile.skills] == ["SQL", "Docker"]
    assert profile.identity.full_name and profile.identity.full_name.value == "Alex Exemple"
    assert profile.identity.headline and profile.identity.headline.value == "Etudiant ingenieur"
    assert [t.value for t in profile.identity.target_technologies] == ["Python"]
    assert len(profile.identity.objectives) == 1
    assert any(
        c.kind == "github" and c.association == "candidate_contact" for c in profile.contacts
    )
    validate_evidence(structure, result.document)


def test_line_and_block_breaks_do_not_split_project_or_duplicate_section() -> None:
    result = analyze_lines(
        [
            (50, 40, "Projects", True),
            (50, 60, "Atlas", True),
            (50, 90, "Description : Construction d'une API", False),
            (50, 108, "pour un projet pedagogique", False),
            (50, 126, "avec documentation et tests.", False),
            (50, 160, "Projects", True),
            (50, 180, "Technologies : Python", False),
            (50, 198, "FastAPI, Docker", False),
        ]
    )
    assert result.structure is not None and result.profile is not None
    assert len(result.structure.sections) == 1
    assert len(result.structure.sections[0].entries) == 1
    assert len(result.profile.projects) == 1
    assert [t.value for t in result.profile.projects[0].technologies] == [
        "Python",
        "FastAPI",
        "Docker",
    ]


def test_project_boundary_in_same_pdf_block_uses_title_detail_not_block_break() -> None:
    result = analyze_lines(
        [
            (
                50,
                50,
                "Projects\nAtlas\nDescription : API\nTechnologies : Python\n"
                "Boreal\nDescription : Interface\nTechnologies : React",
                False,
            )
        ]
    )
    assert result.profile is not None
    assert [p.title.value for p in result.profile.projects if p.title] == ["Atlas", "Boreal"]
    assert [[t.value for t in p.technologies] for p in result.profile.projects] == [
        ["Python"],
        ["React"],
    ]


def test_wrapped_heading_is_one_section() -> None:
    result = analyze_lines(
        [
            (
                50,
                50,
                "EXPERIENCES\nPROFESSIONNELLES\nPoste : Developer\n"
                "Entreprise : Exemple\nDescription : API Python",
                False,
            )
        ]
    )
    assert result.structure is not None and result.profile is not None
    assert [s.section for s in result.structure.sections] == ["experience"]
    assert len(result.structure.sections[0].headings) == 2
    assert len(result.profile.experience) == 1
    assert (
        result.profile.experience[0].title
        and result.profile.experience[0].title.value == "Developer"
    )


def test_single_column_page_continuation_keeps_same_entry() -> None:
    result = analyze_lines(
        [(50, 50, "Experience\nPoste : Developer\nEntreprise : Exemple", False)], pages=2
    )
    assert result.profile is not None and result.structure is not None
    assert len(result.profile.experience) == 1
    assert result.profile.experience[0].technologies[0].value == "Docker"
    assert result.profile.experience[0].technologies[0].sources[0].page == 2
    assert "single_column_page_continuation_inferred" in result.structure.warnings


def test_unknown_bold_heading_does_not_pollute_skills() -> None:
    result = analyze_lines(
        [
            (50, 50, "Skills", True),
            (50, 70, "Python", False),
            (50, 110, "Engineering portfolio", True),
            (50, 130, "Atlas", False),
        ]
    )
    assert result.profile is not None and result.structure is not None
    assert [s.value for s in result.profile.skills] == ["Python"]
    assert "unknown_emphasized_heading" in result.structure.warnings


def test_hybrid_cannot_mix_technologies_when_plan_has_two_projects() -> None:
    result = analyze_lines(
        [
            (
                50,
                50,
                "Projet : Atlas\nDescription : API Python\n"
                "Projet : Boreal\nDescription : Interface React",
                False,
            )
        ]
    )
    assert result.structure is not None
    block = result.document.pages[0].blocks[0]
    # A simulated model wrongly merges both projects into one section object.
    candidate = CandidateExtraction.model_validate(
        {
            "sections": [
                {
                    "section": "projects",
                    "facts": [
                        {
                            "field": "technology",
                            "value": tech,
                            "quote": tech,
                            "block_id": block.id,
                            "assertion": "used",
                        }
                        for tech in ("Python", "React")
                    ],
                }
            ]
        }
    )
    sections, rejected = ground_candidates(result.document, candidate, result.structure)
    assert rejected == 0 and len(sections) == 1
    assert [(e.id, [f.value for f in e.facts]) for e in sections[0].entries] == [
        ("projects-1", ["Python"]),
        ("projects-2", ["React"]),
    ]


def test_hierarchy_sources_are_validated() -> None:
    result = analyze_lines([(50, 50, "Projects\nAtlas\nDescription : API Python", False)])
    assert result.structure is not None
    result.structure.sections[0].headings[0].quote = "invented heading"
    with pytest.raises(ValueError, match="Evidence"):
        validate_evidence(result.structure, result.document)


def test_header_objective_wraps_without_becoming_demonstrated_skills() -> None:
    result = analyze_lines(
        [
            (
                50,
                50,
                "Nom : Alex Exemple\nEtudiant ingenieur\n"
                "Objectif : travailler avec\nPython et Docker\nProfil\nPassion pour les systemes.\n"
                "Skills\nSQL",
                False,
            )
        ]
    )
    assert result.profile is not None
    identity = result.profile.identity
    assert len(identity.objectives) == 1
    assert identity.objectives[0].value == "travailler avec\nPython et Docker"
    assert len(identity.objectives[0].sources) == 2
    assert [t.value for t in identity.target_technologies] == ["Python", "Docker"]
    assert [t.value for t in result.profile.skills] == ["SQL"]


def test_bold_organization_and_dates_do_not_create_experiences() -> None:
    result = analyze_lines(
        [
            (50, 50, "Experience", True),
            (50, 70, "Poste : Developer", True),
            (50, 90, "Entreprise : Exemple", True),
            (50, 110, "2024 - 2025", True),
            (50, 130, "Technologies : Python", True),
        ]
    )
    assert result.profile is not None
    assert len(result.profile.experience) == 1


def test_header_and_referee_hidden_links_in_same_block_are_distinguished() -> None:
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((50, 50), "Contact\nLinkedIn\nReferences\nProfil du referent", fontsize=10)
        page.insert_link(
            {
                "kind": pymupdf.LINK_URI,
                "from": pymupdf.Rect(50, 54, 100, 65),
                "uri": "https://linkedin.com/in/synthetic-candidate",
            }
        )
        page.insert_link(
            {
                "kind": pymupdf.LINK_URI,
                "from": pymupdf.Rect(50, 81, 140, 93),
                "uri": "https://linkedin.com/in/synthetic-referee",
            }
        )
        result = analyze_document(parse_pdf(pdf.tobytes()))
    assert result.profile is not None
    contacts = {c.value: c.association for c in result.profile.contacts}
    assert contacts["https://linkedin.com/in/synthetic-candidate"] == "candidate_contact"
    assert contacts["https://linkedin.com/in/synthetic-referee"] == "document_mention"


def test_hybrid_uses_header_zone_and_strips_only_explicit_label() -> None:
    result = analyze_lines(
        [(50, 50, "Nom : Alex Exemple\nReferences\nNom : Camille Temoin", False)]
    )
    assert result.structure is not None
    block = result.document.pages[0].blocks[0]
    candidate = CandidateExtraction.model_validate(
        {
            "sections": [
                {
                    "section": "identity",
                    "facts": [
                        {
                            "field": "full_name",
                            "value": quote,
                            "quote": quote,
                            "block_id": block.id,
                            "assertion": "mentioned",
                        }
                        for quote in ("Nom : Alex Exemple", "Nom : Camille Temoin")
                    ],
                }
            ]
        }
    )
    sections, _ = ground_candidates(result.document, candidate, result.structure)
    names = [f for s in sections if s.section == "identity" for f in s.facts]
    assert [f.value for f in names] == ["Alex Exemple"]
    assert names[0].value_method == "explicit_label_removed"
    assert names[0].source.quote == "Nom : Alex Exemple"
