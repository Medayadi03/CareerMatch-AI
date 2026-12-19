"""Shared document reader in 4 steps (ADR-054): page, line, lines, pages. Synthetic PDFs
built with PyMuPDF; no real offer or CV."""

import pymupdf

from app.documents.layout import LayoutLine, inspect_layout
from app.documents.parser import parse_pdf
from app.documents.reading import read
from app.offers.extractor import offer_reading
from app.offers.sections import segment, text_lines

# (x, text, size, bold); a new page starts at each list
Row = tuple[float, str, float, bool]


def pdf(*pages: list[Row], header: str = "", footer: bool = False) -> bytes:
    with pymupdf.open() as document:
        for number, rows in enumerate(pages, start=1):
            page, y = document.new_page(), 50.0
            if header:
                page.insert_text((50, 30), header, fontsize=8, fontname="helv")
            for x, text, size, bold in rows:
                page.insert_text((x, y), text, fontsize=size, fontname="hebo" if bold else "helv")
                y += size + 4
            if footer:
                page.insert_text((280, 820), f"Page {number}/{len(pages)}", fontsize=8)
        return bytes(document.tobytes())


def lines_of(content: bytes) -> list[LayoutLine]:
    layout = inspect_layout(parse_pdf(content))
    return [line for page in layout.pages for line in page.lines if line.text.strip()]


FILLER: list[Row] = [(50, f"Ligne de contexte numéro {i} de la page.", 10, False) for i in range(3)]


def test_headers_footers_and_page_numbers_are_set_aside() -> None:
    topics = ("le contexte du projet", "les outils utilisés", "le déroulement du stage")
    pages: list[list[Row]] = [
        [(50, "Missions", 12, True), (50, f"Cette page décrit {topic}.", 10, False)]
        for topic in topics
    ]
    content = pdf(*pages, header="Datanova - Offre de stage PFE", footer=True)
    reading = offer_reading(lines_of(content))
    texts = [line.text for line in reading.lines]
    assert not any("Datanova" in t or t.startswith("Page ") for t in texts)
    assert len(reading.removed) == 6  # 3 headers, 3 page numbers
    assert texts.count("Missions") == 3  # a section heading is never furniture


def test_a_wrapped_bullet_and_a_wrapped_sentence_become_one_line() -> None:
    content = pdf(
        [
            (50, "Missions", 12, True),
            (50, "- Construire un chatbot RAG avec LangChain et une", 10, False),
            (58, "base vectorielle interne", 10, False),
            (50, "- Exposer le service avec une API FastAPI", 10, False),
            (50, "Compétences requises", 12, True),
            (50, "- Python", 10, False),
        ]
    )
    reading = offer_reading(lines_of(content))
    texts = [line.text for line in reading.lines]
    assert "- Construire un chatbot RAG avec LangChain et une base vectorielle interne" in texts
    assert "- Exposer le service avec une API FastAPI" in texts
    assert "Compétences requises" in texts and "- Python" in texts  # titles never joined
    (kept, ids), *_ = reading.joined.items()
    assert ids[0] == kept and len(ids) == 2  # evidence: both source lines


def test_a_sentence_cut_by_the_page_break_is_whole_and_its_section_goes_on() -> None:
    content = pdf(
        [
            *FILLER,
            (50, "Missions", 12, True),
            (50, "- Développer le tableau de bord avec", 10, False),
        ],
        [(50, "Power BI et SQL Server", 10, False), (50, "- Rédiger la documentation", 10, False)],
    )
    reading = offer_reading(lines_of(content))
    texts = [line.text for line in reading.lines]
    assert "- Développer le tableau de bord avec Power BI et SQL Server" in texts
    missions = next(s for s in segment(reading.lines) if s.kind == "responsibilities")
    assert [line.text for line in missions.lines][-1] == "- Rédiger la documentation"


def test_lines_that_do_not_continue_stay_apart() -> None:
    content = pdf(
        [
            (50, "Le stage dure six mois.", 10, False),
            (50, "une convention est exigée", 10, False),  # after a full stop
            (50, "Durée : 6 mois", 10, False),
            (50, "Lieu : Sfax", 10, False),  # labels never continue a line
            (50, "Titre du projet", 16, True),
            (50, "suivi des commandes clients", 10, False),  # a title is not continued
        ]
    )
    texts = [line.text for line in offer_reading(lines_of(content)).lines]
    assert len(texts) == 6


def test_pasted_text_joins_only_clear_continuations() -> None:
    text = (
        "Missions :\n"
        "- Construire un chatbot RAG avec LangChain et une\n"
        "base vectorielle\n"
        "Développer des API REST performantes et sécurisées pour la plateforme\n"
        "participer aux revues de code\n"  # a list item without bullet (infinitive)
        "Python\n"
        "machine learning"  # a short line: maybe a list, kept apart
    )
    texts = [line.text for line in offer_reading(text_lines(text)).lines]
    assert "- Construire un chatbot RAG avec LangChain et une base vectorielle" in texts
    assert "participer aux revues de code" in texts
    assert "Python" in texts and "machine learning" in texts


def test_reading_twice_changes_nothing() -> None:
    lines = text_lines("Missions :\n- Construire un outil avec\nFastAPI et Docker\n- Tester")
    once = read(lines).lines
    assert [line.text for line in read(once).lines] == [line.text for line in once]


def test_a_two_page_offer_loses_its_small_running_header_not_its_title() -> None:
    first: list[Row] = [(50, "Stage PFE : assistant documentaire", 16, True), *FILLER]
    second: list[Row] = [(50, "Profil recherché", 12, True), (50, "- Python", 10, False)]
    content = pdf(first, second, header="Datanova - Offre de stage PFE 2027")
    reading = offer_reading(lines_of(content))
    assert [line.text for line in reading.removed] == ["Datanova - Offre de stage PFE 2027"] * 2
    assert reading.lines[0].text == "Stage PFE : assistant documentaire"


def test_the_large_first_line_of_a_pdf_is_the_title_when_the_model_gives_a_tool() -> None:
    from app.offers.extractor import _title_from_layout
    from app.offers.models import OfferProfile, OfferRejection

    content = pdf(
        [
            (50, "Application mobile de maintenance", 16, True),
            (50, "Profil recherché", 12, True),
            (50, "- Dart", 10, False),
        ]
    )
    reading = offer_reading(lines_of(content))
    profile, rejections = OfferProfile(title="Dart"), list[OfferRejection]()
    _title_from_layout(profile, reading, rejections, {"dart"})  # a line of the skills
    assert profile.title == "Application mobile de maintenance"
    assert rejections[0].reason == "not_the_title"
    named = OfferProfile(title="Ingénieur IA")  # a real title from the model is kept
    _title_from_layout(named, reading, [])
    assert named.title == "Ingénieur IA"


def test_a_line_wider_than_a_column_is_still_joined_to_its_end() -> None:
    from app.documents.reading import _same_paragraph

    def line(text: str, top: float, column: int) -> LayoutLine:
        return LayoutLine(
            start=0, end=len(text), bbox=(64, top, 300, top + 11), font_size=9.8,
            page=1, block_id="b", text=text, column=column,
        )  # fmt: skip

    wide = line("Backend : Node.js, Spring Boot ou", 476, -1)  # crosses the gutter
    assert _same_paragraph(wide, line("Laravel", 491, 0))
    assert not _same_paragraph(line("colonne gauche", 476, 0), line("droite", 491, 1))
