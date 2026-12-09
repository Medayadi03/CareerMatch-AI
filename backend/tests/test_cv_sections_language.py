"""Composite CV sections, one-line roles, bilingual spelling, AI domain and certifications.

Synthetic data only (layout reproduced from a user report, 2026-12-06).
"""

import pymupdf

from app.ats.spelling import language_issues, line_language, technology_spelling
from app.documents.layout import inspect_layout
from app.documents.parser import parse_pdf
from app.extraction.entries import _add_parallel_items
from app.extraction.models import CandidateProfile, Certification, Entry, LineLabel, Skill
from app.extraction.segmenter import heading_kinds, segment
from app.matching.matcher import COVERAGE, match
from app.matching.taxonomy import canonical, normalize_skill
from app.offers.models import OfferProfile, Requirement
from app.offers.sections import text_lines

LINES = [
    ("Candidat Synthetique", 16, True, None),
    ("Etudiant ingenieur en IA", 10, False, None),
    ("contact@example.com", 9, False, None),
    ("Projects", 12, True, None),
    ("Assistant RAG", 10, True, "2026"),
    ("- Pipeline avec LangGraph", 10, False, None),
    ("Certifications and Languages", 12, True, None),
    ("Courses and Certifications: Deep Learning with PyTorch (DataCamp)", 10, False, None),
    ("Languages: Arabic, French, English", 10, False, None),
    ("Leadership and Activities", 12, True, None),
    ("Treasurer : IEEE Student Branch", 10, True, "Jan 2026 - Present"),
    ("Treasurer : Annual Meeting 3.0", 10, True, "Nov 2026"),
]


def _layout() -> list:  # type: ignore[type-arg]
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        y = 50.0
        for text, size, bold, right in LINES:
            page.insert_text((50, y), text, fontsize=size, fontname="hebo" if bold else "helv")
            if right:
                page.insert_text((460, y), right, fontsize=size, fontname="helv")
            y += size + 6
        return segment(inspect_layout(parse_pdf(pdf.tobytes())))


def test_composite_headings_name_every_part_or_nothing() -> None:
    assert heading_kinds("Certifications and Languages") == ["certifications", "languages"]
    assert heading_kinds("Leadership and Activities") == ["associations"]
    assert heading_kinds("Langues et loisirs") == ["languages", "interests"]
    assert heading_kinds("Research and Development") == []  # not two known headings
    assert heading_kinds("Python, SQL") == []


def test_composite_section_is_read_and_split_by_its_labels() -> None:
    sections = _layout()
    kinds = [s.kind for s in sections]
    assert kinds == ["header", "projects", "certifications", "languages", "associations"]
    languages = sections[3]
    assert languages.heading == "Languages"
    assert languages.lines[0].text.startswith("Languages:")


def test_one_line_roles_with_their_own_dates_are_separate_items() -> None:
    activities = _layout()[-1]
    lines = activities.lines
    first = next(i for i, line in enumerate(lines) if "IEEE" in line.text)
    label = LineLabel(
        line=first + 1, type="new_item", title="Treasurer", organization="IEEE Student Branch",
        location=None, dates=None, technologies=[],
    )  # fmt: skip
    items = _add_parallel_items([(first, label, [])], lines, {})
    assert [item[1].organization for item in items] == [
        "IEEE Student Branch",
        "Annual Meeting 3.0",
    ]


def test_spelling_understands_french_english_and_derived_words() -> None:
    lines = text_lines(
        "CI/CD et observabilité des LLM.\n"
        "Classification de documents et l’apprentissage par transfert.\n"
        "Developed a pipeline detecting defects on images with pretrained CNNs.\n"
        "Applied image preprocessing, data augmentation and fine-tuning."
    )
    tech, used = technology_spelling(lines)
    assert [issue.correct for issue in tech] == []  # 'et l' is French, not 'ETL'
    assert language_issues(lines, set(), used, "fr") == []
    assert line_language("Developed a pipeline with pretrained CNNs.", "fr") == "en"
    assert line_language("CI/CD et observabilité des LLM.", "en") == "fr"
    # Real typos are still found, in the right language.
    typos = text_lines("Amelioration des performences du modele")
    found = {i.word: i.suggestion for i in language_issues(typos, set(), set(), "fr")}
    assert found.get("performences") == "performances"


def _requirement(name: str) -> Requirement:
    return Requirement(
        name=name, category="technical", strength="mandatory", reason="t", source=name,
        evidence=["o-l1"],
    )  # fmt: skip


def test_ai_abbreviations_frameworks_and_certifications() -> None:
    for name in ("AI", "IA", "Artificial Intelligence", "intelligence artificielle"):
        assert normalize_skill(name) == "Intelligence artificielle"
    assert canonical("frameworks d'IA") == "AI frameworks"
    profile = CandidateProfile(
        document_sha256="0" * 64,
        projects=[
            Entry(
                kind="projects",
                title="Détection de défauts",
                highlights=["J'ai entraîné un modèle avec PyTorch"],
                technologies=["PyTorch"],
                evidence=["p1-l5"],
            )
        ],
        skills=[Skill(name="LangChain", category="AI Frameworks", evidence=["p1-l8"])],
        certifications=[Certification(name="Machine Learning A-Z", evidence=["p1-l9"])],
    )
    offer = OfferProfile(
        requirements=[
            _requirement("Artificial Intelligence"),
            _requirement("AI frameworks"),
            _requirement("Machine Learning"),
            _requirement("MLOps"),
        ]
    )
    status = {r.canonical: r for r in match(offer, profile).requirements}
    # PyTorch practised: Deep Learning -> Machine Learning -> Intelligence artificielle.
    assert status["Intelligence artificielle"].status == "via_domain"
    assert status["AI frameworks"].status == "via_domain"
    assert "PyTorch" in status["AI frameworks"].via
    # Practised via the field beats the certification (no cumulation).
    assert status["Machine Learning"].status == "via_domain"
    assert status["MLOps"].status == "missing"


def test_certification_alone_is_a_light_proof() -> None:
    profile = CandidateProfile(
        document_sha256="0" * 64,
        certifications=[Certification(name="Docker Fundamentals", evidence=["p1-l9"])],
    )
    offer = OfferProfile(requirements=[_requirement("Docker")])
    item = match(offer, profile).requirements[0]
    assert item.status == "certified"
    assert item.coverage == COVERAGE["certified"] == 0.4
    assert COVERAGE["learning"] < COVERAGE["certified"] < COVERAGE["listed"]


def test_french_j_ai_is_not_artificial_intelligence() -> None:
    profile = CandidateProfile(
        document_sha256="0" * 64,
        projects=[
            Entry(kind="projects", title="Site", highlights=["J'ai conçu le site"], evidence=["e"])
        ],
    )
    offer = OfferProfile(requirements=[_requirement("AI")])
    assert match(offer, profile).requirements[0].status == "missing"


def test_ats_reads_skill_group_titles() -> None:
    from app.ats.keywords import cv_items, lexical_match

    profile = CandidateProfile(
        document_sha256="0" * 64,
        skills=[
            Skill(name="PyTorch", category="AI Frameworks", evidence=["p1-l8"]),
            Skill(name="LangChain", category="AI Frameworks", evidence=["p1-l8"]),
        ],
    )
    items = cv_items(profile)
    assert sum(item.text == "AI Frameworks" for item in items) == 1  # one group, once
    assert lexical_match(_requirement("AI frameworks"), items).found


def _req(name: str, strength: str = "mandatory") -> Requirement:
    return Requirement(
        name=name, category="technical", strength=strength, reason="t", source=name,
        evidence=["o-l1"],
    )  # fmt: skip


NLP_CV = CandidateProfile(
    document_sha256="0" * 64,
    projects=[
        Entry(
            kind="projects",
            title="Chatbot",
            highlights=["Classification de textes avec spaCy et BERT"],
            technologies=["spaCy", "BERT"],
            evidence=["p1-l5"],
        )
    ],
)


def test_generic_and_field_words_of_an_offer_are_understood() -> None:
    offer = OfferProfile(
        requirements=[
            _req("Natural language"),
            _req("Privacy", "optional"),
            _req("Security", "optional"),
            _req("Engineering", "optional"),
            _req("Stakeholder management", "optional"),
        ]
    )
    report = match(offer, NLP_CV)
    by_name = {r.name: r for r in report.requirements}
    assert report.generic_terms == ["Engineering"]  # not a skill: listed, not scored
    assert by_name["Natural language"].canonical == "NLP"
    assert by_name["Natural language"].status == "via_domain"  # spaCy / BERT practised
    assert by_name["Security"].canonical == "Cybersécurité"
    assert by_name["Privacy"].canonical == "Protection des données"
    assert by_name["Stakeholder management"].kind == "unknown"
    assert by_name["Stakeholder management"].weight == 0  # shown, never scored
    assert report.main_domain == "NLP"


def test_unknown_and_generic_terms_do_not_lower_the_score() -> None:
    base = OfferProfile(requirements=[_req("NLP"), _req("spaCy")])
    noisy = OfferProfile(
        requirements=[_req("NLP"), _req("spaCy"), _req("Engineering"), _req("Team spirit")]
    )
    assert match(noisy, NLP_CV).score == match(base, NLP_CV).score  # same score, noise ignored


def test_offer_without_technology_or_field_is_not_scored() -> None:
    offer = OfferProfile(requirements=[_req("Engineering"), _req("Stakeholder management")])
    report = match(offer, NLP_CV)
    assert not report.assessable
    assert report.score == 0 and report.verdict == "non_evaluable"


def test_main_domain_requirements_weigh_more() -> None:
    offer = OfferProfile(requirements=[_req("NLP"), _req("spaCy"), _req("BERT"), _req("Docker")])
    report = match(offer, NLP_CV)
    weights = {r.canonical: r.weight for r in report.requirements}
    assert weights["spaCy"] == weights["BERT"] == 4.5  # main domain NLP: 3 x 1.5
    assert weights["Docker"] == 3.0  # secondary domain


def test_main_domain_comes_from_the_project_not_the_longest_list() -> None:
    offer = OfferProfile(
        title="AI Engineer Intern",
        requirements=[
            _req("NLP"),
            _req("Privacy"),
            _req("Security"),
            _req("LangChain", "mentioned"),
            _req("RAG", "mentioned"),
        ],
    )
    report = match(offer, NLP_CV)
    assert report.main_domain == "Intelligence artificielle"
    weights = {r.canonical: r.weight for r in report.requirements}
    assert weights["NLP"] == 4.5 and weights["LangChain"] == 0.75
    assert weights["Cybersécurité"] == 3.0  # secondary field of this offer


ML_CV = CandidateProfile(
    document_sha256="0" * 64,
    projects=[
        Entry(
            kind="projects",
            title="Détection de défauts",
            highlights=["Classification d'images avec PyTorch"],
            technologies=["PyTorch", "OpenCV"],
            evidence=["p1-l5"],
        ),
        Entry(
            kind="projects",
            title="Assistant documentaire",
            highlights=["RAG avec LangChain"],
            technologies=["LangChain"],
            evidence=["p1-l9"],
        ),
    ],
)


def test_unknown_tool_of_a_practised_field_is_adaptable() -> None:
    offer = OfferProfile(
        title="Stage IA",
        requirements=[
            _req("YOLO"),  # Vision par ordinateur, never used: OpenCV practised -> same
            _req("Qdrant"),  # vector DB: close to the RAG practised (neighbours) -> near
            _req("Kafka", "optional"),  # data engineering: nothing close -> missing
        ],
    )
    report = match(offer, ML_CV)
    by = {r.canonical: r for r in report.requirements}
    assert (by["YOLO"].status, by["YOLO"].proximity, by["YOLO"].coverage) == (
        "adaptable",
        "same",
        0.35,
    )
    assert "OpenCV" in by["YOLO"].via
    assert (by["Qdrant"].status, by["Qdrant"].coverage) == ("adaptable", 0.2)
    assert by["Kafka"].status == "missing"
    plan = report.adaptation
    assert plan.gaps == 3 and plan.adaptable == 2
    yolo = next(t for t in plan.tips if t.skill == "YOLO")
    assert yolo.base_project and "YOLO" in yolo.actions[0]
    assert any("n'écrivez pas YOLO" in action for action in yolo.actions)  # honest
    # Credits ordered: transferable 0.5 > certified 0.4 > adaptable 0.35 > near 0.2.
    assert COVERAGE["transferable"] > COVERAGE["adaptable"] > 0.2


def test_nothing_missing_means_no_adaptation_plan() -> None:
    offer = OfferProfile(requirements=[_req("PyTorch")])
    plan = match(offer, ML_CV).adaptation
    assert plan.score is None and plan.tips == []


def test_only_close_fields_count_as_a_base() -> None:
    from app.matching.taxonomy import proximity

    assert proximity("Vision par ordinateur", "Deep Learning") == "near"  # broader field
    assert proximity("MLOps", "Deep Learning") == "near"  # siblings under Machine Learning
    assert proximity("Vision par ordinateur", "IA générative & LLM") is None  # too far
    assert proximity("Recherche & bases vectorielles", "IA générative & LLM") == "near"
    assert proximity("Deep Learning", "Vision par ordinateur") == "same"  # sub-field practised
