"""Conservative FR/EN section baseline with exact, verifiable text spans."""

import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, Field

from app.documents.layout import DocumentLayout, LayoutLine, inspect_layout
from app.documents.models import ParsedDocument

Section = Literal[
    "identity",
    "skills",
    "experience",
    "education",
    "projects",
    "unclassified",
    "summary",
    "contact",
    "associations",
    "certifications",
    "languages",
    "interests",
    "awards",
    "publications",
    "references",
]
HEADINGS: dict[str, Section] = {
    "competences": "skills",
    "competences techniques": "skills",
    "skills": "skills",
    "technical skills": "skills",
    "technologies": "skills",
    "experience": "experience",
    "experiences": "experience",
    "experience professionnelle": "experience",
    "experiences professionnelles": "experience",
    "work experience": "experience",
    "professional experience": "experience",
    "formation": "education",
    "formations": "education",
    "education": "education",
    "projets": "projects",
    "projet": "projects",
    "projects": "projects",
    "langues": "languages",
    "languages": "languages",
    "interests": "interests",
    "loisirs": "interests",
    "centres d'interet": "interests",
    "profil": "summary",
    "profile": "summary",
    "summary": "summary",
    "presentation": "summary",
    "a propos": "summary",
    "about me": "summary",
    "resume professionnel": "summary",
    "professional summary": "summary",
    "certifications": "certifications",
    "certificats": "certifications",
    "contact": "contact",
    "contacts": "contact",
    "coordonnees": "contact",
    "parcours academique": "education",
    "academic background": "education",
    "parcours universitaire": "education",
    "etudes": "education",
    "academic projects": "projects",
    "projets academiques": "projects",
    "projets personnels": "projects",
    "selected projects": "projects",
    "selected work": "projects",
    "stages": "experience",
    "internships": "experience",
    "parcours professionnel": "experience",
    "vie associative": "associations",
    "vies associatives": "associations",
    "activites associatives": "associations",
    "engagement associatif": "associations",
    "benevolat": "associations",
    "volunteering": "associations",
    "community involvement": "associations",
    "associations": "associations",
    "prix": "awards",
    "awards": "awards",
    "distinctions": "awards",
    "publications": "publications",
    "references": "references",
}
# A deliberately small mention lexicon; not an ESCO ontology or proof of competence.
TECHNOLOGIES = (
    "Python",
    "SQL",
    "Java",
    "JavaScript",
    "TypeScript",
    "React",
    "FastAPI",
    "Docker",
    "Kubernetes",
    "Git",
    "AWS",
    "PostgreSQL",
    "Redis",
    "PyTorch",
    "TensorFlow",
    "pandas",
    "NumPy",
    "C++",
    "C#",
    ".NET",
    "Node.js",
)
TECH_PATTERN = re.compile(
    r"(?<![\w.+#-])(?:" + "|".join(re.escape(item) for item in TECHNOLOGIES) + r")(?![\w+#-])",
    re.IGNORECASE,
)
CANONICAL = {item.casefold(): item for item in TECHNOLOGIES}

# Wider list used by offer analysis only (the CV keeps the measured list above until a
# benchmark shows the wider one does not add false positives there). Ambiguous short
# names ('R', 'Go', 'C') are left to the model.
EXTENDED_TECHNOLOGIES = TECHNOLOGIES + (
    "MLflow", "LangChain", "LangGraph", "LlamaIndex", "Qdrant", "Ollama", "Hugging Face",
    "scikit-learn", "Keras", "XGBoost", "Spark", "PySpark", "Kafka", "Airflow", "dbt",
    "Azure", "GCP", "Terraform", "Ansible", "Jenkins", "GitLab CI", "GitHub Actions",
    "Django", "Flask", "Spring Boot", "Angular", "Vue.js", "Next.js", "MongoDB", "MySQL",
    "Elasticsearch", "Linux", "Kotlin", "Scala", "Rust", "Power BI", "Tableau", "Snowflake",
    "OpenCV", "YOLO", "Streamlit", "Gradio", "Prometheus", "Grafana", "Helm",
)  # fmt: skip
EXTENDED_PATTERN = re.compile(
    r"(?<![\w.+#-])(?:"
    + "|".join(re.escape(item) for item in sorted(EXTENDED_TECHNOLOGIES, key=len, reverse=True))
    + r")(?![\w+#-])",
    re.IGNORECASE,
)
EXTENDED_CANONICAL = {item.casefold(): item for item in EXTENDED_TECHNOLOGIES}


class Evidence(BaseModel):
    page: int = Field(ge=1)
    block_id: str
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    quote: str


class SectionPassage(BaseModel):
    section: Section
    evidence: Evidence
    heading: str | None = None
    section_id: str = ""
    entry_id: str | None = None
    is_header: bool = False


class SectionEntry(BaseModel):
    id: str
    content: list[Evidence] = Field(default_factory=list)
    boundary_method: str = "heuristic"


class SectionGroup(BaseModel):
    id: str
    section: Section
    headings: list[Evidence] = Field(default_factory=list)
    content: list[Evidence] = Field(default_factory=list)
    entries: list[SectionEntry] = Field(default_factory=list)


class TechnologyMention(BaseModel):
    technology: str
    section: Section
    evidence: Evidence
    context: Evidence
    interpretation: Literal["mention_only"] = "mention_only"


class StructuredResume(BaseModel):
    schema_version: Literal["2.0"] = "2.0"
    extractor: Literal["layout-hierarchy-v1"] = "layout-hierarchy-v1"
    document_sha256: str
    parser: str
    passages: list[SectionPassage]
    technology_mentions: list[TechnologyMention]
    warnings: list[str]
    layout: DocumentLayout
    sections: list[SectionGroup]


def normalize_heading(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold().replace("’", "'"))
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


ENTRY_SECTIONS = {"projects", "experience", "education", "associations"}
ENTRY_LABELS = {"titre", "title", "poste", "role", "intitule", "diplome", "degree", "nom du projet"}
DETAIL_PREFIX = re.compile(
    r"^(?:[-•*]|description\s*:|technologies\s*:|stack\s*:|outils\s*:|tools\s*:|"
    r"missions\s*:|entreprise\s*:|employeur\s*:|company\s*:|etablissement\s*:|"
    r"organisation\s*:|association\s*:|club\s*:|ville\s*:|https?://|www\.)",
    re.I,
)
ROLE_START = re.compile(
    r"^(?:developer|developpeur|développeur|analyst|analyste|engineer|ingénieur|ingenieur|"
    r"stagiaire|intern|consultant|président|president|membre|member)\b",
    re.I,
)
DEGREE_START = re.compile(r"^(?:master|licence|bachelor|diplôme|diplome|doctorat|msc|bsc)\b", re.I)


def line_evidence(line: LayoutLine, start: int = 0) -> Evidence:
    value = line.text[start:]
    leading = len(value) - len(value.lstrip())
    end = len(line.text.rstrip())
    begin = start + leading
    return Evidence(
        page=line.page,
        block_id=line.block_id,
        start=line.start + begin,
        end=line.start + end,
        quote=line.text[begin:end],
    )


def entry_signal(
    line: LayoutLine, section: Section, following: LayoutLine | None, body_size: float
) -> str | None:
    text = line.text.strip()
    label, sep, _ = text.partition(":")
    if sep and normalize_heading(label) in ENTRY_LABELS:
        return "explicit_title"
    if DETAIL_PREFIX.search(text):
        return None
    if re.fullmatch(r"[\d\s/–—-]+", text) or TECH_PATTERN.fullmatch(text):
        return None
    if section == "experience" and ROLE_START.match(text) and re.search(r"\s[-–—|]\s", text):
        return "role_organization_heading"
    if section == "education" and DEGREE_START.match(text):
        return "degree_heading"
    if (
        (section == "projects" or ROLE_START.match(text))
        and len(text) <= 90
        and (line.bold or (body_size > 0 and line.font_size >= body_size * 1.15))
    ):
        return "typographic_title"
    # A short project name immediately followed by a labelled detail is evidence
    # of a title, unlike a bare line/block break. Avoid sentences and technology lists.
    if section == "projects" and following and len(text.split()) <= 6 and len(text) < 65:
        if (
            not re.search(r"[.,;:!?]", text)
            and not TECH_PATTERN.search(text)
            and not re.search(r"\b(?:19|20)\d{2}\b", text)
            and DETAIL_PREFIX.search(following.text.strip())
        ):
            return "title_followed_by_detail"
    return None


def extract_structure(document: ParsedDocument) -> StructuredResume:
    layout = inspect_layout(document)
    passages: list[SectionPassage] = []
    mentions: list[TechnologyMention] = []
    groups: dict[Section, SectionGroup] = {}
    warnings = [
        "rule_based_partial_extraction",
        "mentions_are_not_mastery",
        "layout_and_entry_boundaries_require_review",
    ]
    recognized = False
    previous_page_section: Section = "unclassified"
    previous_page_entry: str | None = None
    previous_columns = 0
    for page in layout.pages:
        states: dict[tuple[int, int], tuple[Section, str | None]] = {}
        closed_headers: set[tuple[int, int]] = set()
        base: tuple[Section, str | None] = ("unclassified", None)
        if page.columns == previous_columns == 1 and previous_page_section in ENTRY_SECTIONS:
            base = (previous_page_section, previous_page_entry)
            warnings.append("single_column_page_continuation_inferred")
        pending_heading: str | None = None
        skip_next = False
        last_state = base
        for index, line in enumerate(page.lines):
            if skip_next:
                skip_next = False
                continue
            lane = (line.band, line.column)
            section, entry_id = states.get(lane, base)
            if section not in {"unclassified", "summary", "contact"}:
                closed_headers.add(lane)
            next_line = page.lines[index + 1] if index + 1 < len(page.lines) else None
            following = (
                next_line if next_line and (next_line.band, next_line.column) == lane else None
            )
            title, separator, remainder = line.text.strip().partition(":")
            heading = normalize_heading(title)
            heading_lines = [line]
            # A wrapped heading is one heading, with separate source spans retained.
            if (
                not separator
                and following
                and normalize_heading(line.text + " " + following.text) in HEADINGS
            ):
                heading = normalize_heading(line.text + " " + following.text)
                title = line.text.strip() + " " + following.text.strip()
                heading_lines.append(following)
                skip_next = True
            detail = separator and heading == "technologies" and section in ENTRY_SECTIONS
            is_heading = heading in HEADINGS and not detail
            force_entry = False
            start = 0
            if is_heading:
                target = HEADINGS[heading]
                if target != section:
                    entry_id = None
                section = target
                if section not in {"summary", "contact", "unclassified"}:
                    closed_headers.add(lane)
                recognized = True
                pending_heading = title
                group = groups.setdefault(section, SectionGroup(id=section, section=section))
                group.headings.extend(line_evidence(h) for h in heading_lines)
                # Repeated section titles alone never create another entry.
                force_entry = bool(separator and remainder.strip() and section in ENTRY_SECTIONS)
                if separator and remainder.strip():
                    start = line.text.index(":") + 1
                else:
                    states[lane] = (section, entry_id)
                    last_state = (section, entry_id)
                    if line.column == -1:
                        base = last_state
                    continue
            elif (
                section != "unclassified"
                and line.bold
                and 2 <= len(line.text.split()) <= 5
                and not TECH_PATTERN.search(line.text)
                and not separator
                and not DETAIL_PREFIX.search(line.text)
                and normalize_heading(line.text) not in HEADINGS
                and section not in ENTRY_SECTIONS
            ):
                # An unknown emphasized heading must not contaminate the previous section.
                section, entry_id = "unclassified", None
                warnings.append("unknown_emphasized_heading")
            group = groups.setdefault(section, SectionGroup(id=section, section=section))
            evidence = line_evidence(line, start)
            if section in ENTRY_SECTIONS:
                signal = entry_signal(line, section, following, page.body_font_size)
                if entry_id is None or force_entry or signal:
                    entry_id = f"{section}-{len(group.entries) + 1}"
                    group.entries.append(
                        SectionEntry(
                            id=entry_id,
                            boundary_method="inline_entry_heading"
                            if force_entry
                            else signal or "first_content",
                        )
                    )
                entry = next(e for e in group.entries if e.id == entry_id)
                entry.content.append(evidence)
            else:
                entry_id = None
                group.content.append(evidence)
            is_header = (
                page.page == 1
                and lane not in closed_headers
                and section in {"unclassified", "summary", "contact"}
            )
            passages.append(
                SectionPassage(
                    section=section,
                    evidence=evidence,
                    heading=pending_heading,
                    section_id=group.id,
                    entry_id=entry_id,
                    is_header=is_header,
                )
            )
            pending_heading = None
            for match in TECH_PATTERN.finditer(evidence.quote):
                mentions.append(
                    TechnologyMention(
                        technology=CANONICAL[match.group().casefold()],
                        section=section,
                        evidence=Evidence(
                            page=line.page,
                            block_id=line.block_id,
                            start=evidence.start + match.start(),
                            end=evidence.start + match.end(),
                            quote=match.group(),
                        ),
                        context=evidence,
                    )
                )
            states[lane] = (section, entry_id)
            last_state = (section, entry_id)
            if line.column == -1:
                base = last_state
        previous_page_section, previous_page_entry = last_state
        previous_columns = page.columns
    if not recognized:
        warnings.append("no_recognized_headings")
    if any(p.section == "unclassified" for p in passages):
        warnings.append("unclassified_passages")
    result = StructuredResume(
        document_sha256=document.document_sha256,
        parser=document.parser,
        passages=passages,
        technology_mentions=mentions,
        warnings=list(dict.fromkeys(warnings)),
        layout=layout,
        sections=list(groups.values()),
    )
    validate_evidence(result, document)
    return result


def validate_evidence(profile: StructuredResume, document: ParsedDocument) -> None:
    if profile.document_sha256 != document.document_sha256 or profile.parser != document.parser:
        raise ValueError("Evidence document identity mismatch")
    blocks = {
        (page.number, block.id): block.text for page in document.pages for block in page.blocks
    }
    evidence = [passage.evidence for passage in profile.passages]
    evidence.extend(item.evidence for item in profile.technology_mentions)
    evidence.extend(item.context for item in profile.technology_mentions)
    for group in profile.sections:
        evidence.extend(group.headings)
        evidence.extend(group.content)
        for entry in group.entries:
            evidence.extend(entry.content)
    for item in evidence:
        text = blocks.get((item.page, item.block_id))
        if (
            text is None
            or item.end <= item.start
            or item.end > len(text)
            or text[item.start : item.end] != item.quote
        ):
            raise ValueError("Evidence does not match source text")
