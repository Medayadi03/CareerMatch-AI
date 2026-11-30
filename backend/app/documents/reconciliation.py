"""Revise weak hierarchy guesses; preserve source order and surface unresolved conflicts."""

from collections import Counter
from typing import Literal

from app.documents.hybrid_models import CandidateRegion, ResolutionDecision
from app.documents.models import ParsedDocument
from app.documents.structured import (
    DETAIL_PREFIX,
    ENTRY_SECTIONS,
    HEADINGS,
    TECH_PATTERN,
    SectionEntry,
    SectionGroup,
    SectionPassage,
    StructuredResume,
    line_evidence,
    normalize_heading,
    validate_evidence,
)


def revise_hierarchy(
    document: ParsedDocument,
    baseline: StructuredResume,
    regions: list[CandidateRegion],
) -> tuple[StructuredResume, list[ResolutionDecision]]:
    result = baseline.model_copy(deep=True)
    lines = [line for page in baseline.layout.pages for line in page.lines]
    by_id = {line.id: line for line in lines}
    positions = {line.id: index for index, line in enumerate(lines)}
    counts = Counter(line_id for region in regions for line_id in region.line_ids)
    decisions: list[ResolutionDecision] = []
    assignments: dict[str, tuple[CandidateRegion, str | None]] = {}
    strong_entries = {
        entry.id
        for group in baseline.sections
        for entry in group.entries
        if entry.boundary_method
        in {"inline_entry_heading", "explicit_title", "role_organization_heading", "degree_heading"}
    }

    def passages_for(ids: list[str]) -> list[SectionPassage]:
        return [
            p
            for p in baseline.passages
            if any(
                p.evidence.block_id == by_id[key].block_id
                and p.evidence.page == by_id[key].page
                and p.evidence.start < by_id[key].end
                and p.evidence.end > by_id[key].start
                for key in ids
                if key in by_id
            )
        ]

    for number, region in enumerate(regions, 1):
        original = passages_for(region.line_ids)
        reason = "source_order_and_boundaries_checked_semantics_require_review"
        status: Literal["accepted", "rejected", "unresolved", "retained"] = "accepted"
        if any(key not in by_id for key in region.line_ids):
            status, reason = "rejected", "unknown_line_id"
        elif any(counts[key] > 1 for key in region.line_ids):
            status, reason = "unresolved", "overlapping_region_assignments"
        elif not set(region.heading_line_ids) <= set(region.line_ids):
            status, reason = "rejected", "heading_outside_region"
        else:
            indices = [positions[key] for key in region.line_ids]
            if indices != list(range(indices[0], indices[0] + len(indices))):
                status, reason = "unresolved", "noncontiguous_or_reordered_lines"
            selected = [by_id[key] for key in region.line_ids]
            for page in {line.page for line in selected}:
                if (
                    len(
                        {line.column for line in selected if line.page == page and line.column >= 0}
                    )
                    > 1
                ):
                    status, reason = "unresolved", "region_crosses_columns"
            for line in selected:
                title, separator, remainder = line.text.strip().partition(":")
                explicit = HEADINGS.get(normalize_heading(title))
                # Technologies inside an entry is a detail label, not a skills heading.
                if normalize_heading(title) == "technologies" and (
                    separator or region.section in ENTRY_SECTIONS
                ):
                    explicit = None
                if explicit and explicit != region.section:
                    status, reason = "unresolved", "explicit_heading_disagreement"
                if line.id in region.heading_line_ids and separator and remainder.strip():
                    status, reason = "unresolved", "heading_contains_extractable_content"
            if region.section in ENTRY_SECTIONS:
                content_lines = [
                    line
                    for line in selected
                    if line.id not in region.heading_line_ids
                    and HEADINGS.get(normalize_heading(line.text)) != region.section
                ]
                if content_lines and (
                    DETAIL_PREFIX.search(content_lines[0].text.strip())
                    or TECH_PATTERN.fullmatch(content_lines[0].text.strip())
                ):
                    status, reason = "unresolved", "entry_region_starts_with_detail_without_title"
                if not region.entry_key and set(region.line_ids) != set(region.heading_line_ids):
                    status, reason = "rejected", "entry_key_required"
                owners = {p.entry_id for p in original if p.entry_id in strong_entries}
                if len(owners) > 1:
                    status, reason = "unresolved", "would_merge_explicit_entries"
            elif region.entry_key:
                status, reason = "rejected", "entry_key_not_allowed_for_section"
            if any(p.entry_id in strong_entries and p.section != region.section for p in original):
                status, reason = "unresolved", "explicit_entry_category_disagreement"
            if region.section == "identity" and any(line.page != 1 for line in selected):
                status, reason = "unresolved", "identity_outside_first_page"
            if region.section == "identity" and any(p.section == "references" for p in original):
                status, reason = "unresolved", "reference_cannot_be_candidate_identity"
        decision = ResolutionDecision(
            kind="region",
            status=status,
            reason=reason,
            line_ids=region.line_ids,
            baseline=sorted({p.section for p in original}),
            proposed=region.section,
        )
        decisions.append(decision)
        if status == "accepted":
            # Region-local IDs prevent accidental merges through repeated model keys.
            entry_id = f"semantic-{region.section}-{number}" if region.entry_key else None
            for key in region.line_ids:
                assignments[key] = (region, entry_id)

    if not assignments:
        return result, decisions
    # Preserve an existing entry ID when one proposal revises only part of it.
    target_owners: dict[str, set[str]] = {}
    owner_targets: dict[str, set[str]] = {}
    for key, (region, target_id) in assignments.items():
        if target_id:
            for passage in passages_for([key]):
                if passage.entry_id and passage.section == region.section:
                    target_owners.setdefault(target_id, set()).add(passage.entry_id)
                    owner_targets.setdefault(passage.entry_id, set()).add(target_id)
    for key, (region, target_id) in list(assignments.items()):
        owners = target_owners.get(target_id or "", set())
        if len(owners) == 1:
            owner = next(iter(owners))
            if len(owner_targets[owner]) == 1:
                assignments[key] = (region, owner)
    passages: list[SectionPassage] = []
    groups: dict[str, SectionGroup] = {}
    for line in lines:
        original = passages_for([line.id])
        if line.id in assignments:
            region, entry_id = assignments[line.id]
            group = groups.setdefault(
                region.section, SectionGroup(id=region.section, section=region.section)
            )
            if (
                line.id in region.heading_line_ids
                or HEADINGS.get(normalize_heading(line.text)) == region.section
            ):
                group.headings.append(line_evidence(line))
                continue
            title, separator, remainder = line.text.strip().partition(":")
            content_start = (
                line.text.index(":") + 1
                if separator
                and remainder.strip()
                and HEADINGS.get(normalize_heading(title)) == region.section
                else 0
            )
            passage = SectionPassage(
                section=region.section,
                evidence=line_evidence(line, content_start),
                section_id=region.section,
                entry_id=entry_id,
                is_header=region.section == "identity"
                or (region.section in {"contact", "summary"} and line.page == 1),
            )
            current = [passage]
        else:
            current = [p.model_copy(deep=True) for p in original]
            for old_group in baseline.sections:
                for heading in old_group.headings:
                    if (
                        heading.block_id == line.block_id
                        and heading.start >= line.start
                        and heading.end <= line.end
                    ):
                        group = groups.setdefault(
                            old_group.section,
                            SectionGroup(id=old_group.id, section=old_group.section),
                        )
                        group.headings.append(heading.model_copy(deep=True))
        for passage in current:
            passages.append(passage)
            group = groups.setdefault(
                passage.section, SectionGroup(id=passage.section, section=passage.section)
            )
            if passage.entry_id:
                entry = next((e for e in group.entries if e.id == passage.entry_id), None)
                if entry is None:
                    entry = SectionEntry(
                        id=passage.entry_id,
                        boundary_method="semantic_proposal"
                        if line.id in assignments
                        else "baseline_preserved",
                    )
                    group.entries.append(entry)
                entry.content.append(passage.evidence)
            else:
                group.content.append(passage.evidence)
    result.passages, result.sections = passages, list(groups.values())
    for mention in result.technology_mentions:
        for passage in passages:
            if passage.evidence.block_id == mention.evidence.block_id and (
                passage.evidence.start <= mention.evidence.start < passage.evidence.end
            ):
                mention.section = passage.section
                break
    result.warnings.append("semantic_hierarchy_revised_requires_review")
    validate_evidence(result, document)
    return result, decisions
