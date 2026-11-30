"""Evidence-first local CV extraction. No statistical NLP or LLM is implied."""

import re
from collections import defaultdict
from typing import Literal
from urllib.parse import unquote, urlsplit

from app.documents.models import ParsedDocument
from app.documents.profile_models import (
    Contact,
    ContactKind,
    ProfileFact,
    ProfileSource,
    ResumeEntry,
    ResumeProfile,
    TechnologyFact,
)
from app.documents.structured import (
    Evidence,
    SectionPassage,
    StructuredResume,
    TechnologyMention,
    normalize_heading,
)

EMAIL = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
PHONE = re.compile(r"(?<!\w)(?:\+\d{1,3}[ .()-]*)?(?:\d[ .()-]*){7,14}\d(?!\w)")
URL = re.compile(r"(?:https?://|www\.)[^\s<>()]+|(?:linkedin\.com|github\.com)/[^\s<>()]+", re.I)
YEAR_RANGE = re.compile(
    r"\b(?:19|20)\d{2}\s*(?:[-–—/]|à|to)\s*(?:(?:19|20)\d{2}|present|présent|actuel|aujourd'hui)\b",
    re.I,
)
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
STUDY_LEVEL = re.compile(
    r"\b(?:[1-9](?:ere|ère|er|e|eme|ème|st|nd|rd|th)?\s*(?:année|annee|year)|(?:first|second|third|final)\s+year|[ML][12])\b",
    re.I,
)
DEGREE = re.compile(
    r"\b(?:master|licence|bachelor|baccalaur[eé]at|dipl[oô]me|doctorat|phd|ing[eé]nieur|msc|bsc)\b",
    re.I,
)
ROLE = re.compile(
    r"\b(?:stage|stagiaire|intern|internship|engineer|ing[eé]nieur|d[eé]veloppeur|developer|consultant|analyst|analyste|pr[eé]sident|president|membre|member|b[eé]n[eé]vole|volunteer)\b",
    re.I,
)
ORG = re.compile(
    r"\b(?:universit[eéy]|university|institut|institute|[eé]cole|school|college|association|club)\b",
    re.I,
)
DETAIL_LABELS = {
    "description",
    "missions",
    "responsabilites",
    "responsibilities",
    "technologies",
    "stack",
    "outils",
    "tools",
    "resultats",
    "results",
}
ORG_LABELS = {
    "entreprise",
    "employeur",
    "company",
    "employer",
    "etablissement",
    "institution",
    "ecole",
    "universite",
    "organisation",
    "organization",
    "association",
    "club",
}
TITLE_LABELS = {"intitule", "titre", "title", "poste", "role", "diplome", "degree", "nom du projet"}
LOCATION_LABELS = {"ville", "adresse", "localisation", "location", "address"}


def source(evidence: Evidence, start: int = 0, end: int | None = None) -> ProfileSource:
    end = len(evidence.quote) if end is None else end
    return ProfileSource(
        kind="text",
        page=evidence.page,
        reference_id=evidence.block_id,
        start=evidence.start + start,
        end=evidence.start + end,
        quote=evidence.quote[start:end],
    )


def fact(
    evidence: Evidence, method: Literal["section_context", "heuristic"] = "section_context"
) -> ProfileFact:
    return ProfileFact(value=evidence.quote, sources=[source(evidence)], method=method)


def labeled_value(evidence: Evidence) -> tuple[str, ProfileFact] | None:
    title, separator, remainder = evidence.quote.partition(":")
    if not separator or not remainder.strip():
        return None
    start = len(title) + 1 + len(remainder) - len(remainder.lstrip())
    end = len(evidence.quote.rstrip())
    return normalize_heading(title), ProfileFact(
        value=evidence.quote[start:end],
        sources=[source(evidence, start, end)],
        method="explicit_label",
    )


def link_kind(uri: str) -> ContactKind:
    host = (urlsplit(uri).hostname or "").lower()
    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        return "linkedin"
    if host == "github.com" or host.endswith(".github.com"):
        return "github"
    return "website"


def url_contact(uri: str, evidence: ProfileSource, candidate: bool) -> Contact | None:
    try:
        return _url_contact(uri, evidence, candidate)
    except ValueError:
        return None


def _url_contact(uri: str, evidence: ProfileSource, candidate: bool) -> Contact | None:
    kind: ContactKind
    if uri.lower().startswith("mailto:"):
        value = unquote(urlsplit(uri).path)
        if not EMAIL.fullmatch(value):
            return None
        kind = "email"
    elif uri.lower().startswith("tel:"):
        value = unquote(urlsplit(uri).path)
        if not PHONE.fullmatch(value):
            return None
        kind = "phone"
    else:
        value = uri if uri.lower().startswith(("http://", "https://")) else f"https://{uri}"
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username:
            return None
        kind = link_kind(value)
    return Contact(
        value=value,
        sources=[evidence],
        method="pattern",
        kind=kind,
        association="candidate_contact" if candidate else "document_mention",
    )


def extract_contacts(document: ParsedDocument, structure: StructuredResume) -> list[Contact]:
    contacts: list[Contact] = []
    for passage in structure.passages:
        evidence = passage.evidence
        text = evidence.quote
        candidate = passage.is_header or passage.section == "contact"
        association = "candidate_contact" if candidate else "document_mention"
        for match in EMAIL.finditer(text):
            contacts.append(
                Contact(
                    value=match.group(),
                    kind="email",
                    association=association,
                    sources=[source(evidence, match.start(), match.end())],
                    method="pattern",
                )
            )
        for match in PHONE.finditer(text):
            value = match.group()
            explicit = re.search(r"\b(tel|telephone|téléphone|phone|mobile)\b", text, re.I)
            # Only accept a standalone, grouped number in a contact section without a label.
            # Do not reinterpret arbitrary IDs, years or numbers in other sections as phones.
            grouped_contact = passage.section == "contact" and re.fullmatch(
                r"\d{2} \d{3} \d{3}", text
            )
            if YEAR_RANGE.search(value) or (
                not value.startswith("+") and not explicit and not grouped_contact
            ):
                continue
            contacts.append(
                Contact(
                    value=value,
                    kind="phone",
                    association=association,
                    sources=[source(evidence, match.start(), match.end())],
                    method="pattern",
                )
            )
        for match in URL.finditer(text):
            uri = match.group().rstrip(".,;]}")
            item = url_contact(
                uri, source(evidence, match.start(), match.start() + len(uri)), candidate
            )
            if item:
                label = labeled_value(evidence)
                if (
                    item.kind == "website"
                    and label
                    and label[0] in {"portfolio", "site personnel", "personal website"}
                ):
                    item.kind = "portfolio"
                contacts.append(item)
    for page in document.pages:
        for link in page.links:
            # Use line rectangles, because one block may contain header and reference links.
            nearby: list[SectionPassage] = []
            for block in page.blocks:
                rectangles = [(line.start, line.end, line.bbox) for line in block.lines]
                if not rectangles:
                    rectangles = [(0, len(block.text), block.bbox)]
                for start, end, bbox in rectangles:
                    if min(bbox[2], link.bbox[2]) > max(bbox[0], link.bbox[0]) and min(
                        bbox[3], link.bbox[3]
                    ) > max(bbox[1], link.bbox[1]):
                        nearby.extend(
                            p
                            for p in structure.passages
                            if p.evidence.page == page.number
                            and p.evidence.block_id == block.id
                            and p.evidence.start < end
                            and p.evidence.end > start
                        )
            candidate = bool(nearby) and all(p.is_header or p.section == "contact" for p in nearby)
            item = url_contact(
                link.uri,
                ProfileSource(
                    kind="pdf_link", page=page.number, reference_id=link.id, quote=link.uri
                ),
                candidate,
            )
            if item:
                contacts.append(item)
    # Exact deduplication, preserving all evidence. Do not merge different URLs or phone countries.
    unique: dict[tuple[str, str, str], Contact] = {}
    for item in contacts:
        key = (item.kind, item.value, item.association)
        if key in unique:
            unique[key].sources.extend(s for s in item.sources if s not in unique[key].sources)
        else:
            unique[key] = item
    return list(unique.values())


def date_facts(evidence: Evidence) -> list[ProfileFact]:
    matches = list(YEAR_RANGE.finditer(evidence.quote))
    matches.extend(
        match
        for match in YEAR.finditer(evidence.quote)
        if not any(other.start() <= match.start() < other.end() for other in matches)
    )
    return [
        ProfileFact(
            value=m.group(), method="pattern", sources=[source(evidence, m.start(), m.end())]
        )
        for m in matches
    ]


def build_entries(
    passages: list[SectionPassage],
    section: str,
    structure: StructuredResume,
    contacts: list[Contact],
) -> list[ResumeEntry]:
    entries: list[ResumeEntry] = []
    mentions_by_block: dict[tuple[int, str], list[TechnologyMention]] = defaultdict(list)
    contacts_by_block: dict[tuple[int, str], list[Contact]] = defaultdict(list)
    for mention in structure.technology_mentions:
        mentions_by_block[(mention.evidence.page, mention.evidence.block_id)].append(mention)
    for contact in contacts:
        for item in contact.sources:
            if item.kind == "text":
                contacts_by_block[(item.page, item.reference_id)].append(contact)
    current: ResumeEntry | None = None
    by_id: dict[str, ResumeEntry] = {}
    for passage in passages:
        if passage.section != section:
            continue
        evidence = passage.evidence
        text = evidence.quote
        labeled = labeled_value(evidence)
        label = labeled[0] if labeled else ""
        detail = (
            text.startswith(("-", "•", "*"))
            or label in DETAIL_LABELS | ORG_LABELS | LOCATION_LABELS
        )
        # A compact 'Role - Organization' heading can start an entry inside one PDF block.
        # Require a role at the beginning and a spaced separator; prose/bullets are excluded.
        compound_title = (
            re.fullmatch(r"(.{1,70}?)\s+(?:[-–—|])\s+(.{1,100})", text)
            if section == "experience" and not detail and ROLE.match(text)
            else None
        )
        # Membership is decided once by the document hierarchy, never by a newline here.
        entry_id = passage.entry_id
        if entry_id is None:
            continue
        if entry_id not in by_id:
            by_id[entry_id] = ResumeEntry(id=entry_id, sources=[source(evidence)])
            entries.append(by_id[entry_id])
        current = by_id[entry_id]
        assert current is not None
        if source(evidence) not in current.sources:
            current.sources.append(source(evidence))
        if compound_title:
            current.title = ProfileFact(
                value=compound_title.group(1),
                method="heuristic",
                sources=[source(evidence, *compound_title.span(1))],
            )
            current.organization = ProfileFact(
                value=compound_title.group(2),
                method="heuristic",
                sources=[source(evidence, *compound_title.span(2))],
            )
        elif labeled and label in TITLE_LABELS:
            current.title = labeled[1]
        elif labeled and label in ORG_LABELS:
            current.organization = labeled[1]
        elif labeled and label in LOCATION_LABELS:
            current.location = labeled[1]
        elif current.title is None and not detail:
            current.title = fact(evidence, "heuristic")
        elif (
            current.organization is None
            and section in {"education", "associations"}
            and ORG.search(text)
        ):
            current.organization = fact(evidence, "heuristic")
        else:
            current.description.append(fact(evidence))
        current.dates.extend(date_facts(evidence))
        for mention in mentions_by_block[(evidence.page, evidence.block_id)]:
            if (
                mention.evidence.page == evidence.page
                and mention.evidence.block_id == evidence.block_id
                and evidence.start <= mention.evidence.start < evidence.end
            ):
                current.technologies.append(
                    TechnologyFact(
                        value=mention.technology,
                        method="pattern",
                        sources=[source(mention.evidence)],
                        context=source(mention.context),
                    )
                )
        for contact in contacts_by_block[(evidence.page, evidence.block_id)]:
            if (
                contact.kind in {"linkedin", "github", "website", "portfolio"}
                and any(
                    s.kind == "text"
                    and s.page == evidence.page
                    and s.reference_id == evidence.block_id
                    and s.start is not None
                    and evidence.start <= s.start < evidence.end
                    for s in contact.sources
                )
                and contact not in current.links
            ):
                current.links.append(contact)
    return entries


def enrich_header(profile: ResumeProfile, structure: StructuredResume) -> None:
    """Distinguish explicit career aims from job titles and skill evidence."""
    objective = re.compile(
        r"\b(?:objectif|ambition|souhaite|recherche|rechercher|interesse par|intéressé par|"
        r"interessee par|intéressée par|seeking|looking for|aspiring|interested in|career goal)\b",
        re.I,
    )
    previous_objective: Evidence | None = None
    for passage in structure.passages:
        if not passage.is_header and passage.section != "summary":
            previous_objective = None
            continue
        evidence = passage.evidence
        text = evidence.quote
        labeled = labeled_value(evidence)
        objective_match = objective.search(text)
        continuation = (
            previous_objective is not None
            and not passage.heading
            and not labeled
            and evidence.page == previous_objective.page
            and evidence.block_id == previous_objective.block_id
            and not EMAIL.search(text)
            and not URL.search(text)
            and not PHONE.search(text)
            and not re.match(
                r"(?:étudiant|etudiant|student|engineer|ingénieur|developer)\b", text, re.I
            )
        )
        if not objective_match and continuation:
            profile.identity.objectives[-1].value += "\n" + text
            profile.identity.objectives[-1].sources.append(source(evidence))
        if objective_match:
            begin = objective_match.start()
            profile.identity.objectives.append(
                labeled[1]
                if labeled
                else ProfileFact(
                    value=text[begin:], method="heuristic", sources=[source(evidence, begin)]
                )
            )
            prefix = text[:begin].rstrip(" ,;:-")
            if prefix and not labeled:
                profile.identity.presentation.append(
                    ProfileFact(
                        value=prefix, method="heuristic", sources=[source(evidence, 0, len(prefix))]
                    )
                )
        if objective_match or continuation:
            previous_objective = evidence
            for mention in structure.technology_mentions:
                if (
                    mention.evidence.page == evidence.page
                    and mention.evidence.block_id == evidence.block_id
                    and evidence.start <= mention.evidence.start < evidence.end
                ):
                    profile.identity.target_technologies.append(
                        TechnologyFact(
                            value=mention.technology,
                            method="pattern",
                            sources=[source(mention.evidence)],
                            context=source(mention.context),
                        )
                    )
        elif (
            profile.identity.headline is None
            and len(text) < 100
            and re.match(
                r"(?:étudiant|etudiant|student|ingénieur|ingenieur|engineer|"
                r"développeur|developpeur|developer|data scientist|data analyst)\b",
                text,
                re.I,
            )
            and not EMAIL.search(text)
            and not URL.search(text)
        ):
            profile.identity.headline = fact(evidence, "heuristic")
            previous_objective = None
        elif (
            passage.section != "contact"
            and not EMAIL.search(text)
            and not URL.search(text)
            and not PHONE.search(text)
            and not labeled
            and normalize_heading(text) not in {"linkedin", "github", "portfolio", "contact"}
            and (profile.identity.full_name is None or text != profile.identity.full_name.value)
            and (profile.identity.headline is None or text != profile.identity.headline.value)
        ):
            profile.identity.presentation.append(fact(evidence, "heuristic"))
            previous_objective = None
        else:
            previous_objective = None


def extract_profile(document: ParsedDocument, structure: StructuredResume) -> ResumeProfile:
    profile = ResumeProfile(document_sha256=document.document_sha256, parser=document.parser)
    profile.contacts = extract_contacts(document, structure)
    collections = {
        "skills": profile.skills,
        "languages": profile.languages,
        "certifications": profile.certifications,
        "awards": profile.awards,
        "publications": profile.publications,
        "interests": profile.interests,
        "references": profile.references,
        "unclassified": profile.unclassified,
    }
    for passage in structure.passages:
        evidence = passage.evidence
        text = evidence.quote
        labeled = labeled_value(evidence)
        if passage.section in collections:
            collections[passage.section].append(fact(evidence))
        identity_scope = passage.is_header
        if labeled and identity_scope:
            label, value = labeled
            if (
                label in {"nom", "nom complet", "full name", "name"}
                and profile.identity.full_name is None
            ):
                profile.identity.full_name = value
            elif (
                label in {"titre", "poste recherche", "headline"}
                and profile.identity.headline is None
            ):
                profile.identity.headline = value
            elif label in LOCATION_LABELS and profile.identity.location is None:
                profile.identity.location = value
        if identity_scope or passage.section == "education":
            for match in STUDY_LEVEL.finditer(text):
                profile.identity.study_level.append(
                    ProfileFact(
                        value=match.group(),
                        method="pattern",
                        sources=[source(evidence, match.start(), match.end())],
                    )
                )
            if re.search(
                r"ann[eé]e\s+(?:universitaire|scolaire|acad[eé]mique)|academic year", text, re.I
            ):
                profile.identity.academic_years.extend(date_facts(evidence))
    # Only propose a name from the very first text line, and flag the inference.
    if profile.identity.full_name is None and structure.passages:
        first = structure.passages[0]
        words = first.evidence.quote.split()
        excluded = re.search(
            r"\b(cv|curriculum|profil|profile|engineer|ingenieur|ingénieur|student|etudiant|étudiant|developpeur|développeur)\b",
            first.evidence.quote,
            re.I,
        )
        if (
            first.is_header
            and first.section == "unclassified"
            and first.evidence.page == 1
            and 2 <= len(words) <= 4
            and all(word.replace("-", "").replace("'", "").isalpha() for word in words)
            and not excluded
        ):
            profile.identity.full_name = fact(first.evidence, "heuristic")
            profile.warnings.append("name_is_a_header_candidate")
    enrich_header(profile, structure)
    for section in ("education", "experience", "projects", "associations"):
        setattr(
            profile,
            section,
            build_entries(structure.passages, section, structure, profile.contacts),
        )
    if "unclassified_passages" in structure.warnings:
        profile.warnings.append("unclassified_content_preserved")
    if not profile.contacts:
        profile.warnings.append("no_contacts_detected")
    validate_profile_sources(profile, document)
    return profile


def validate_profile_sources(profile: ResumeProfile, document: ParsedDocument) -> None:
    if profile.document_sha256 != document.document_sha256 or profile.parser != document.parser:
        raise ValueError("Profile document identity mismatch")
    texts = {(p.number, b.id): b.text for p in document.pages for b in p.blocks}
    links = {(p.number, link.id): link.uri for p in document.pages for link in p.links}

    def inspect(value: object) -> None:
        if isinstance(value, dict):
            if value.get("kind") in {"text", "pdf_link"} and "reference_id" in value:
                item = ProfileSource.model_validate(value)
                if item.kind == "pdf_link":
                    valid = links.get((item.page, item.reference_id)) == item.quote
                else:
                    text = texts.get((item.page, item.reference_id))
                    valid = (
                        text is not None
                        and item.start is not None
                        and item.end is not None
                        and item.end <= len(text)
                        and text[item.start : item.end] == item.quote
                    )
                if not valid:
                    raise ValueError("Profile evidence does not match source")
            for child in value.values():
                inspect(child)
        elif isinstance(value, list):
            for child in value:
                inspect(child)

    inspect(profile.model_dump())
