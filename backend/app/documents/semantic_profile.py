"""Fill sourced fields after hierarchy reconciliation; never silently replace disagreements."""

from collections import defaultdict

from app.documents.hybrid_models import GroundedFact, HybridReport, ResolutionDecision
from app.documents.models import ParsedDocument
from app.documents.profile import validate_profile_sources
from app.documents.profile_models import (
    Identity,
    ProfileFact,
    ResumeEntry,
    ResumeProfile,
    TechnologyFact,
)


def fill_fields(
    target: Identity | ResumeEntry,
    facts: list[GroundedFact],
    allowed: set[str],
    report: HybridReport,
) -> None:
    fields: dict[str, list[GroundedFact]] = defaultdict(list)
    for fact in facts:
        if fact.field in allowed:
            fields[fact.field].append(fact)
    for field, candidates in fields.items():
        values = {fact.value for fact in candidates}
        existing: ProfileFact | None = getattr(target, field)
        if len(values) != 1 or (existing is not None and existing.value not in values):
            report.decisions.append(
                ResolutionDecision(
                    kind="value",
                    status="unresolved",
                    reason="field_value_disagreement_baseline_retained",
                    baseline=[existing.value] if existing else [],
                    proposed=" | ".join(sorted(values)),
                )
            )
            continue
        if existing is None:
            setattr(
                target,
                field,
                ProfileFact(
                    value=candidates[0].value,
                    sources=[fact.source for fact in candidates],
                    method="local_llm",
                ),
            )
            report.decisions.append(
                ResolutionDecision(
                    kind="value",
                    status="accepted",
                    reason="missing_field_filled_from_grounded_fact",
                    proposed=field,
                )
            )


def enrich_semantic_profile(
    profile: ResumeProfile,
    report: HybridReport,
    document: ParsedDocument,
) -> ResumeProfile:
    result = profile.model_copy(deep=True)
    entries = {
        entry.id: entry
        for name in ("education", "experience", "projects", "associations")
        for entry in getattr(result, name)
    }
    for section in report.sections:
        if section.section == "identity":
            fill_fields(
                result.identity, section.facts, {"full_name", "headline", "location"}, report
            )
        for semantic_entry in section.entries:
            entry = entries.get(semantic_entry.id)
            if entry is None:
                report.decisions.append(
                    ResolutionDecision(
                        kind="entry",
                        status="unresolved",
                        reason="model_entry_not_in_resolved_hierarchy",
                        proposed=semantic_entry.id,
                    )
                )
                continue
            fill_fields(entry, semantic_entry.facts, {"title", "organization", "location"}, report)
            technologies: dict[str, list[GroundedFact]] = defaultdict(list)
            for fact in semantic_entry.facts:
                if fact.field in {"technology", "skill"}:
                    technologies[fact.value.casefold()].append(fact)
            for key, facts in technologies.items():
                existing = next((t for t in entry.technologies if t.value.casefold() == key), None)
                fact = facts[0]
                if existing is None:
                    existing = TechnologyFact(
                        value=fact.value,
                        method="local_llm",
                        sources=[f.source for f in facts],
                        context=fact.source.model_copy(
                            update={"quote": fact.context, "start": 0, "end": len(fact.context)}
                        ),
                    )
                    entry.technologies.append(existing)
                assertions = {f.assertion for f in facts}
                if len(assertions) == 1:
                    existing.assertion = fact.assertion
                    existing.assertion_method = "local_llm"
                else:
                    report.decisions.append(
                        ResolutionDecision(
                            kind="value",
                            status="unresolved",
                            reason="conflicting_technology_intentions",
                            proposed=fact.value,
                        )
                    )
    result.warnings.append("semantic_facts_and_intentions_require_review")
    validate_profile_sources(result, document)
    return result
