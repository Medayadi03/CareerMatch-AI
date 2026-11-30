from pathlib import Path

import pymupdf
import pytest

from app.documents.__main__ import main
from app.documents.models import ParsedDocument, ParsedPage, TextBlock
from app.documents.parser import parse_pdf
from app.documents.pipeline import analyze_document
from app.documents.profile import extract_profile, validate_profile_sources
from app.documents.structured import extract_structure


def document(*blocks: str) -> ParsedDocument:
    return ParsedDocument(
        parser="fixture/1",
        document_sha256="a" * 64,
        page_count=1,
        character_count=sum(map(len, blocks)),
        warnings=[],
        pages=[
            ParsedPage(
                number=1,
                width=595,
                height=842,
                rotation=0,
                warnings=[],
                text="".join(blocks),
                blocks=[
                    TextBlock(id=f"p1-b{i}", bbox=(50, 50 + 60 * i, 500, 100 + 60 * i), text=text)
                    for i, text in enumerate(blocks, start=1)
                ],
            )
        ],
    )


def test_rich_profile_with_explicit_values_and_evidence() -> None:
    doc = document(
        "Nom : Alex Exemple\nTitre : Etudiant ingénieur\nVille : Tunis\n"
        "Email : alex@example.com\nTéléphone : +216 20 000 000\n"
        "https://linkedin.com/in/alex-example\nhttps://github.com/alex-example\n",
        "Présentation\nEtudiant en 3e année, intéressé par le traitement documentaire.\n",
        "Parcours académique\nDiplôme : Master informatique\n"
        "Etablissement : Université fictive\nAnnée universitaire : 2024/2025\n",
        "Expériences\nPoste : Développeur stagiaire\nEntreprise : Entreprise fictive\n"
        "2024 - 2025\nDescription : Développement d'une API.\n",
        "Projets\nTitre : Career Demo\nDescription : Analyse locale de documents.\n"
        "Technologies : Python, FastAPI\nhttps://github.com/alex-example/demo\n",
        "Vie associative\nRôle : Président\nAssociation : Club fictif\nOrganisation d'ateliers.\n",
        "Compétences\nPython, communication, Rust\nLangues\nFrançais B2\n"
        "Certifications\nCertification fictive\nLoisirs\nLecture\n",
    )
    result = analyze_document(doc)
    profile = result.profile
    assert profile is not None
    assert profile.identity.full_name is not None
    assert profile.identity.full_name.value == "Alex Exemple"
    assert profile.identity.full_name.method == "explicit_label"
    assert profile.identity.location is not None and profile.identity.location.value == "Tunis"
    assert profile.identity.study_level[0].value == "3e année"
    assert profile.identity.academic_years[0].value == "2024/2025"
    assert profile.identity.presentation
    assert {c.kind for c in profile.contacts} >= {"email", "phone", "linkedin", "github"}
    assert profile.education[0].organization is not None
    assert profile.education[0].organization.value == "Université fictive"
    assert profile.experience[0].organization is not None
    assert profile.experience[0].organization.value == "Entreprise fictive"
    assert profile.projects[0].title is not None
    assert profile.projects[0].title.value == "Career Demo"
    assert {t.value for t in profile.projects[0].technologies} == {"Python", "FastAPI"}
    assert profile.projects[0].links[0].value.endswith("/demo")
    assert profile.associations[0].organization is not None
    assert profile.associations[0].organization.value == "Club fictif"
    assert "Rust" in profile.skills[0].value  # Unknown skill names are preserved verbatim.
    assert profile.languages[0].value == "Français B2"
    assert profile.certifications and profile.interests
    validate_profile_sources(profile, doc)


def test_dates_are_not_phone_numbers_and_absence_is_not_invented() -> None:
    doc = document("Formation\nMaster 2020-2024\n")
    profile = extract_profile(doc, extract_structure(doc))
    assert profile.identity.full_name is None
    assert profile.identity.location is None
    assert profile.contacts == []
    assert profile.identity.study_level == []
    assert profile.identity.academic_years == []  # No current school year inferred from dates.
    assert profile.education[0].dates[0].value == "2020-2024"


def test_header_name_is_only_a_candidate() -> None:
    doc = document("ALEX EXEMPLE\n", "Profil\nEtudiant en informatique.\n")
    profile = extract_profile(doc, extract_structure(doc))
    assert profile.identity.full_name is not None
    assert profile.identity.full_name.method == "heuristic"
    assert profile.identity.full_name.review_required


def test_reference_email_is_not_assigned_to_candidate() -> None:
    doc = document("Contacts\nalex@example.com\nRéférences\nmanager@example.org\n")
    profile = extract_profile(doc, extract_structure(doc))
    assert profile.contacts[0].association == "candidate_contact"
    assert profile.contacts[1].association == "document_mention"


def test_repeated_projects_are_separated_even_in_one_block() -> None:
    doc = document(
        "Projet : Alpha\nDescription : API Python\nProjet : Beta\nDescription : Interface React\n"
    )
    profile = extract_profile(doc, extract_structure(doc))
    assert [p.title.value for p in profile.projects if p.title] == ["Alpha", "Beta"]
    assert {t.value for t in profile.projects[0].technologies} == {"Python"}
    assert {t.value for t in profile.projects[1].technologies} == {"React"}


def test_uppercase_organizations_remain_in_section() -> None:
    doc = document("FORMATION\nMaster informatique\nUNIVERSITE FICTIVE\n")
    profile = extract_profile(doc, extract_structure(doc))
    assert profile.education[0].organization is not None
    assert profile.education[0].organization.value == "UNIVERSITE FICTIVE"


def test_pdf_annotation_link_with_no_visible_url() -> None:
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 72), "Contact\nMon profil")
        page.insert_link(
            {
                "kind": pymupdf.LINK_URI,
                "from": pymupdf.Rect(70, 75, 150, 95),
                "uri": "https://www.linkedin.com/in/synthetic-example",
            }
        )
        parsed = parse_pdf(pdf.tobytes())
    assert parsed.pages[0].links[0].uri.endswith("/synthetic-example")
    assert "https" not in parsed.pages[0].text
    profile = extract_profile(parsed, extract_structure(parsed))
    contact = profile.contacts[0]
    assert contact.kind == "linkedin"
    assert contact.sources[0].kind == "pdf_link"
    validate_profile_sources(profile, parsed)
    contact.sources[0].quote = "https://wrong.example"
    with pytest.raises(ValueError, match="evidence"):
        validate_profile_sources(profile, parsed)


def test_link_domain_is_not_classified_by_substring() -> None:
    doc = document("Contacts\nhttps://github.com.attacker.example/user\n")
    profile = extract_profile(doc, extract_structure(doc))
    assert profile.contacts[0].kind == "website"


def test_unsafe_pdf_links_are_not_exposed() -> None:
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((72, 72), "Contacts")
        page.insert_link(
            {
                "kind": pymupdf.LINK_URI,
                "from": pymupdf.Rect(70, 60, 150, 80),
                "uri": "javascript:alert(1)",
            }
        )
        parsed = parse_pdf(pdf.tobytes())
    assert parsed.pages[0].links == []


def test_explicit_export_and_overwrite_protection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    input_path, output = tmp_path / "input.pdf", tmp_path / "profile.json"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((72, 72), "Nom : Alex Exemple\nSkills\nPython")
        input_path.write_bytes(pdf.tobytes())
    monkeypatch.setattr(
        "sys.argv", ["parser", str(input_path), "--analyze", "--output", str(output)]
    )
    assert main() == 0
    before = output.read_bytes()
    assert b'"profile"' in before
    assert capsys.readouterr().out == ""
    assert main() == 2
    assert output.read_bytes() == before


def test_unclassified_text_is_retained() -> None:
    doc = document("Information sans rubrique : contenu spécial non reconnu.\n")
    profile = extract_profile(doc, extract_structure(doc))
    assert profile.unclassified[0].value == doc.pages[0].text.strip()


def test_portfolio_label_and_contact_deduplication() -> None:
    doc = document(
        "Contacts\nPortfolio : https://portfolio.example\nalex@example.com\nalex@example.com\n"
    )
    profile = extract_profile(doc, extract_structure(doc))
    # Contacts are gathered per line; preserve two independent citations for the same address.
    emails = [contact for contact in profile.contacts if contact.kind == "email"]
    assert len(emails) == 1 and len(emails[0].sources) == 2
    assert any(contact.kind == "portfolio" for contact in profile.contacts)
