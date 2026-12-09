"""Sectioned extraction: segment (rules) -> route -> draft (LLM) -> verify (rules) -> assemble.

Design choices, each measurable in `scripts/evaluate_extraction.py`:
- one small call per section instead of one monolithic call: shorter prompts, smaller
  outputs, a constant context window, independent failures and per-section caching;
- sections that rules handle well (contacts, summary, interests...) never reach the model;
- the model decides *where items start* and *what values are*; code decides whether each
  value is present in the source and which lines belong to which item.
"""

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from time import perf_counter
from typing import Literal

from pydantic import BaseModel

from app.documents.layout import LayoutLine, inspect_layout
from app.documents.models import ParsedDocument
from app.documents.profile import extract_contacts
from app.documents.structured import extract_structure
from app.extraction.entries import DATE_SPAN, verify_entries
from app.extraction.grounding import (
    cefr_level,
    find_lines,
    is_common_word_use,
    join_lines,
    norm,
    parse_dates,
)
from app.extraction.models import (
    ENTRY_KINDS,
    CandidateProfile,
    Certification,
    CertificationsDraft,
    EntriesDraft,
    ExtractionTotals,
    IdentityDraft,
    IdentityProfile,
    Language,
    LanguagesDraft,
    LlmExtraction,
    RawSection,
    Rejection,
    SectionKindDraft,
    SectionOutline,
    SectionTrace,
    Skill,
    SkillsDraft,
    Subsection,
)
from app.extraction.prompts import PROMPT_VERSIONS, PromptStyle, build_messages, output_budget
from app.extraction.segmenter import Section, segment
from app.llm.gateway import LlmGateway
from app.llm.routing import CascadeRouter
from app.llm.types import CallRecord

RULE_KINDS = {"summary", "contact", "interests", "publications", "references"}
TASK_FOR_KIND: dict[str, tuple[str, type[BaseModel]]] = {
    "header": ("identity", IdentityDraft),
    "education": ("entries", EntriesDraft),
    "experience": ("entries", EntriesDraft),
    "projects": ("entries", EntriesDraft),
    "associations": ("entries", EntriesDraft),
    "skills": ("skills", SkillsDraft),
    "languages": ("languages", LanguagesDraft),
    "certifications": ("certifications", CertificationsDraft),
    "awards": ("certifications", CertificationsDraft),
}
LEARNING_CUE = re.compile(
    r"\b(?:en cours|apprentissage|en formation|notions? de|currently learning)\b"
)


@dataclass
class SectionResult:
    trace: SectionTrace
    resolved_kind: str
    draft: BaseModel | None = None


def _account(trace: SectionTrace, record: CallRecord, first: bool) -> None:
    # A section counts as a cache hit only if every call it needed was served from cache.
    trace.cache_hit = record.cache_hit if first else trace.cache_hit and record.cache_hit
    trace.prompt_tokens += record.prompt_tokens
    trace.completion_tokens += record.completion_tokens
    trace.latency_ms = round(trace.latency_ms + record.latency_ms, 3)
    if record.status != "ok":
        trace.error = record.error or record.status


def _acceptable(kind: str, draft: BaseModel, section: Section) -> bool:
    """Dry-run verification deciding whether to escalate to the next model tier."""
    lines = section.lines
    rejections: list[Rejection] = []
    layout = {i for i, line in enumerate(lines) if line.id in section.subheading_line_ids}
    if isinstance(draft, EntriesDraft):
        entries, _ = verify_entries(draft, lines, kind, rejections, layout)
        produced = len(entries) + sum(len(e.technologies) for e in entries)
        return bool(entries) and len(rejections) <= max(1, produced // 3)
    if isinstance(draft, SkillsDraft):
        skills = verify_skills(draft, lines, rejections, skill_subheadings(draft, lines, layout))
        return bool(skills) and len(rejections) <= max(1, len(skills) // 3)
    if isinstance(draft, IdentityDraft):
        return verify_identity(draft, lines, rejections).full_name is not None
    return True


def _process(
    section: Section, router: CascadeRouter, records: list[CallRecord], style: PromptStyle
) -> SectionResult:
    version = PROMPT_VERSIONS[style]
    trace = SectionTrace(
        section_index=section.index,
        kind=section.kind,
        resolved_kind=section.kind,
        heading=section.heading,
        line_count=len(section.lines),
        strategy="rules" if section.kind in RULE_KINDS else "llm",
        status="ok",
    )
    if not section.lines:
        trace.status = "skipped"
        return SectionResult(trace=trace, resolved_kind=section.kind)
    if section.kind in RULE_KINDS:
        return SectionResult(trace=trace, resolved_kind=section.kind)
    kind: str = section.kind
    if kind == "unknown":
        trace.strategy = "llm_classify_then_extract"
        # Heading + first lines are enough to classify; keeps this routing call cheap.
        decided, tier_records, _ = router.structured(
            task="classify_section",
            prompt_version=version,
            messages=build_messages("classify", section.lines[:6], section.heading, style=style),
            output=SectionKindDraft,
            max_tokens=output_budget("classify", 0),
        )
        records.extend(tier_records)
        for number, record in enumerate(tier_records):
            _account(trace, record, first=number == 0)
        if decided is None or decided.kind == "other":
            trace.resolved_kind = "other"
            trace.status = "fallback_raw" if decided is None else "ok"
            return SectionResult(trace=trace, resolved_kind="other")
        kind = decided.kind
        trace.resolved_kind = kind
        if kind in RULE_KINDS:
            return SectionResult(trace=trace, resolved_kind=kind)
    task, output = TASK_FOR_KIND[kind]
    draft, tier_records, model = router.structured(
        task=f"extract_{kind}",
        prompt_version=version,
        messages=build_messages(task, section.lines, section.heading, kind, style=style),
        output=output,
        max_tokens=output_budget(task, len(section.lines)),
        accept=lambda candidate: _acceptable(kind, candidate, section),
    )
    records.extend(tier_records)
    for number, record in enumerate(tier_records):
        _account(trace, record, first=number == 0 and trace.strategy == "llm")
    trace.model = model
    trace.escalated = len(tier_records) > 1
    if draft is None:
        trace.status = "fallback_raw"
    elif trace.error and model:
        trace.error = None  # an earlier tier failed, a later one succeeded
    return SectionResult(trace=trace, resolved_kind=kind, draft=draft)


# ---------- deterministic verification ----------


def _ids(lines: list[LayoutLine], indices: list[int] | range) -> list[str]:
    return [lines[i].id for i in indices]


def _grounded(
    value: str | None,
    lines: list[LayoutLine],
    field: str,
    rejections: list[Rejection],
    start: int = 0,
) -> tuple[str | None, list[int]]:
    if value is None or not value.strip():
        return None, []
    found = find_lines(value, lines[start:])
    if found:
        return value.strip(), [i + start for i in found]
    if start:
        found = find_lines(value, lines)
        if found:
            return value.strip(), found
    rejections.append(Rejection(field=field, reason="not_in_source"))
    return None, []


def skill_subheadings(
    draft: SkillsDraft, lines: list[LayoutLine], layout: set[int]
) -> dict[int, Literal["layout", "llm"]]:
    """Whole-line group titles: from layout, or from the model when the line has no list."""
    found: dict[int, Literal["layout", "llm"]] = dict.fromkeys(layout, "layout")
    for title in draft.subheadings:
        for index, line in enumerate(lines):
            text = line.text.strip().rstrip(":")
            if norm(text) == norm(title) and "," not in text and len(text.split()) <= 6:
                found.setdefault(index, "llm")
    return found


def _label_of(text: str) -> tuple[str | None, str]:
    label, separator, rest = text.partition(":")
    if separator and 0 < len(label.strip()) <= 40 and not label.strip().startswith("http"):
        return label.strip(), rest
    return None, text


def _skill_label(lines: list[LayoutLine], index: int) -> tuple[str | None, str]:
    """(category label, list text) of a skill line; wrapped lines inherit the label.

    'Agents et IA générative : LLM, LangGraph, RAG,' / 'ingénierie de prompts' -> the second
    line belongs to the same category (previous line ends with ',' or this one starts
    lower-case).
    """
    label, listed = _label_of(lines[index].text)
    if label is not None:
        return label, listed
    cursor = index
    while cursor > 0:
        previous, current = lines[cursor - 1].text.strip(), lines[cursor].text.strip()
        if not (previous.endswith((",", ";")) or current[:1].islower()):
            break
        cursor -= 1
        label, _ = _label_of(previous)
        if label is not None:
            return label, lines[index].text
    return None, lines[index].text


def verify_skills(
    draft: SkillsDraft,
    lines: list[LayoutLine],
    rejections: list[Rejection],
    subheadings: dict[int, Literal["layout", "llm"]] | None = None,
) -> list[Skill]:
    groups = subheadings or {}
    group_keys = {norm(lines[i].text.strip().rstrip(":")) for i in groups}
    skills: dict[str, Skill] = {}
    for item in draft.items:
        key = norm(item.name)
        if key in group_keys:
            rejections.append(Rejection(field="skill", reason="is_subheading"))
            continue
        found = [
            i
            for i, line in enumerate(lines)
            if i not in groups and find_lines(item.name, [line], whole_word=True)
        ][:1]
        if not found:
            rejections.append(Rejection(field="skill", reason="not_in_source"))
            continue
        if is_common_word_use(item.name, lines[found[0]].text):
            # 'tableaux de bord' or 'tableau croisé' in a skills list: the word, not Tableau.
            rejections.append(Rejection(field="skill", reason="common_word"))
            continue
        if key in skills:
            continue
        source = " ".join(lines[i].text for i in found)
        # Category (code-derived, never model-invented): the label before ':' on the
        # skill's line (or on the line it wraps from), else the nearest sub-heading line.
        label, listed = _skill_label(lines, found[0])
        if label is not None and norm(item.name) not in norm(listed):
            # Observed: 'Agents et IA générative : LLM, RAG' -> the label itself proposed as
            # a skill. A skill must sit in the list part, not in its category label.
            rejections.append(Rejection(field="skill", reason="is_subheading"))
            continue
        category = label
        if category is None:
            previous = [i for i in groups if i < found[0]]
            if previous:
                category = lines[max(previous)].text.strip().rstrip(":").strip()
        assertion = item.assertion
        # Learning cue must sit in the same list segment as the skill ("Docker (en cours)").
        segment_text = next(
            (part for part in re.split(r"[,;|]", norm(source)) if norm(item.name) in part), ""
        )
        if LEARNING_CUE.search(segment_text):
            assertion = "learning"
        skills[key] = Skill(
            name=item.name.strip(),
            category=category,
            assertion=assertion,
            evidence=_ids(lines, found),
        )
    return list(skills.values())


def verify_languages(
    draft: LanguagesDraft, lines: list[LayoutLine], rejections: list[Rejection]
) -> list[Language]:
    result: list[Language] = []
    for item in draft.items:
        found = find_lines(item.name, lines)
        if not found:
            rejections.append(Rejection(field="language", reason="not_in_source"))
            continue
        level, _ = _grounded(item.level, lines, "language_level", rejections)
        result.append(
            Language(
                name=item.name.strip(),
                level=level,
                cefr=cefr_level(level) if level else None,
                evidence=_ids(lines, found),
            )
        )
    return result


def verify_certifications(
    draft: CertificationsDraft, lines: list[LayoutLine], rejections: list[Rejection]
) -> list[Certification]:
    result: list[Certification] = []
    for item in draft.items:
        name, found = _grounded(item.name, lines, "certification", rejections)
        if name is None:
            continue
        issuer, _ = _grounded(item.issuer, lines, "issuer", rejections)
        date, _ = _grounded(item.date, lines, "certification_date", rejections)
        if date is None:
            # Recall safety net: a date written on the certification's own line.
            date = next((m.group() for i in found for m in DATE_SPAN.finditer(lines[i].text)), None)
        result.append(
            Certification(
                name=name,
                issuer=issuer,
                date=parse_dates(date) if date else None,
                evidence=_ids(lines, found),
            )
        )
    return result


CONTACT_LIKE = re.compile(
    r"@|https?://|www\.|linkedin|github|\+\d|\b\d{2}[ .]\d{2,3}[ .]\d{2,3}\b", re.IGNORECASE
)


def presentation_lines(start: int, lines: list[LayoutLine]) -> list[int]:
    """Expand the model's 'first words' to the whole paragraph, deterministically."""
    selected = [start]
    for index in range(start + 1, len(lines)):
        text = lines[index].text.strip()
        if CONTACT_LIKE.search(text) or len(text.split()) < 3 or lines[index].bold:
            break
        selected.append(index)
    return selected


def verify_identity(
    draft: IdentityDraft, lines: list[LayoutLine], rejections: list[Rejection]
) -> IdentityProfile:
    identity = IdentityProfile()
    evidence: set[int] = set()
    for field in ("full_name", "headline", "location", "target_role"):
        value, found = _grounded(getattr(draft, field), lines, field, rejections)
        setattr(identity, field, value)
        evidence.update(found)
    _, start = _grounded(draft.presentation_start, lines, "presentation", rejections)
    if start and not CONTACT_LIKE.search(lines[start[0]].text):
        paragraph = presentation_lines(start[0], lines)
        identity.presentation = join_lines([lines[i].text for i in paragraph])
        identity.presentation_evidence = _ids(lines, paragraph)
        # Headline/location must not be fragments of the presentation paragraph.
        for field in ("headline", "location"):
            value = getattr(identity, field)
            if value and norm(value) in norm(identity.presentation):
                setattr(identity, field, None)
    identity.evidence = _ids(lines, sorted(evidence))
    return identity


# ---------- orchestration ----------


def extract_with_llm(
    document: ParsedDocument,
    llm: LlmGateway | CascadeRouter,
    *,
    max_parallel: int = 1,
    prompt_style: PromptStyle = "static",
) -> LlmExtraction:
    started = perf_counter()
    router = llm if isinstance(llm, CascadeRouter) else CascadeRouter([llm])
    sections = segment(inspect_layout(document))
    records: list[CallRecord] = []
    with ThreadPoolExecutor(max_workers=max(1, max_parallel)) as pool:
        results = list(pool.map(lambda s: _process(s, router, records, prompt_style), sections))

    profile = CandidateProfile(
        document_sha256=document.document_sha256,
        contacts=[
            c
            for c in extract_contacts(document, extract_structure(document))
            if c.association == "candidate_contact"
        ],
    )
    for section, result in zip(sections, results, strict=True):
        trace, draft, kind = result.trace, result.draft, result.resolved_kind
        lines = section.lines
        rejections = trace.rejections
        layout_subs = {i for i, line in enumerate(lines) if line.id in section.subheading_line_ids}
        subs: dict[int, Literal["layout", "llm"]] = dict.fromkeys(layout_subs, "layout")
        if isinstance(draft, IdentityDraft):
            profile.identity = verify_identity(draft, lines, rejections)
        elif isinstance(draft, EntriesDraft) and kind in ENTRY_KINDS:
            entries, subs = verify_entries(draft, lines, kind, rejections, layout_subs)
            getattr(profile, kind).extend(entries)
        elif isinstance(draft, SkillsDraft):
            subs = skill_subheadings(draft, lines, layout_subs)
            profile.skills.extend(verify_skills(draft, lines, rejections, subs))
        elif isinstance(draft, LanguagesDraft):
            profile.languages.extend(verify_languages(draft, lines, rejections))
        elif isinstance(draft, CertificationsDraft):
            target = profile.awards if kind == "awards" else profile.certifications
            target.extend(verify_certifications(draft, lines, rejections))
        elif kind == "summary" and lines:
            profile.summary.extend(line.text.strip() for line in lines)
            if profile.identity.presentation is None:
                # A 'Profil' / 'À propos' section is the presentation (rules, no model call).
                profile.identity.presentation = join_lines([line.text for line in lines])
                profile.identity.presentation_evidence = [line.id for line in lines]
        elif lines and kind not in {"contact", "header"}:
            profile.other_sections.append(
                RawSection(
                    kind=kind if kind != "unknown" else "other",
                    heading=section.heading,
                    lines=[line.text.strip() for line in lines],
                    evidence=[line.id for line in lines],
                )
            )

        if section.kind != "header":
            profile.outline.append(
                SectionOutline(
                    kind=kind,
                    heading=section.heading,
                    subsections=[
                        Subsection(
                            title=lines[i].text.strip().rstrip(":").strip(),
                            origin=origin,
                            evidence=[lines[i].id],
                        )
                        for i, origin in sorted(subs.items())
                    ],
                    evidence=section.heading_line_ids + [line.id for line in lines],
                )
            )

    # Convenience view of candidate contacts on the identity (first one of each kind).
    for contact in profile.contacts:
        field = {"website": "portfolio"}.get(contact.kind, contact.kind)
        if hasattr(profile.identity, field) and getattr(profile.identity, field) is None:
            setattr(profile.identity, field, contact.value)

    traces = [r.trace for r in results]
    attempted = [t for t in traces if t.strategy != "rules" and t.status != "skipped"]
    failed = [t for t in attempted if t.status == "fallback_raw"]
    status = (
        "unavailable"
        if attempted and len(failed) == len(attempted)
        else "degraded"
        if failed
        else "completed"
    )
    totals = ExtractionTotals(
        sections=len(traces),
        llm_sections=len(attempted),
        rules_sections=sum(t.strategy == "rules" and t.status != "skipped" for t in traces),
        fallback_sections=len(failed),
        llm_calls=len(records),
        cache_hits=sum(r.cache_hit for r in records),
        provider_requests=sum(r.attempts for r in records),
        prompt_tokens=sum(r.prompt_tokens for r in records),
        completion_tokens=sum(r.completion_tokens for r in records),
        prefill_ms=round(sum(r.prompt_ms for r in records), 3),
        escalated_sections=sum(t.escalated for t in traces),
        rejected_values=sum(len(t.rejections) for t in traces),
        wall_ms=round((perf_counter() - started) * 1000, 3),
    )
    extraction = LlmExtraction(
        model=router.model,
        prompt_version=PROMPT_VERSIONS[prompt_style],
        status=status,
        profile=profile,
        sections=traces,
        totals=totals,
    )
    if failed:
        extraction.warnings.append("some_sections_kept_as_raw_text_after_llm_failure")
    return extraction
