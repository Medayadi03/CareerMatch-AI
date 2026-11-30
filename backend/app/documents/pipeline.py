from typing import Literal

from pydantic import BaseModel

from app.core.config import Settings
from app.documents.hybrid import extract_hybrid
from app.documents.hybrid_models import HybridReport
from app.documents.models import ParsedDocument
from app.documents.profile import extract_profile
from app.documents.profile_models import ResumeProfile
from app.documents.quality import QualityPolicy, QualityReport, assess_quality
from app.documents.semantic_profile import enrich_semantic_profile
from app.documents.structured import StructuredResume, extract_structure
from app.extraction.extractor import extract_with_llm
from app.extraction.models import LlmExtraction
from app.extraction.prompts import PromptStyle
from app.llm.gateway import LlmGateway
from app.llm.routing import CascadeRouter


class ResumeAnalysis(BaseModel):
    document: ParsedDocument
    quality: QualityReport
    structure: StructuredResume | None
    profile: ResumeProfile | None = None
    hybrid: HybridReport | None = None
    baseline_structure: StructuredResume | None = None
    baseline_profile: ResumeProfile | None = None
    # Sectioned LLM extraction (mode=llm): the recommended semantic profile.
    extraction: LlmExtraction | None = None
    extraction_status: Literal["blocked", "review_required", "completed"]


def analyze_document(
    document: ParsedDocument,
    policy: QualityPolicy | None = None,
    *,
    hybrid_settings: Settings | None = None,
    gateway: LlmGateway | CascadeRouter | None = None,
    max_parallel: int = 1,
    prompt_style: PromptStyle = "static",
) -> ResumeAnalysis:
    quality = assess_quality(document, policy)
    if quality.status == "unusable":
        return ResumeAnalysis(
            document=document, quality=quality, structure=None, extraction_status="blocked"
        )
    structure = extract_structure(document)
    baseline_profile = extract_profile(document, structure)
    hybrid = (
        extract_hybrid(document, hybrid_settings, structure=structure) if hybrid_settings else None
    )
    selected_structure = (
        hybrid.resolved_structure if hybrid and hybrid.resolved_structure else structure
    )
    profile = (
        extract_profile(document, selected_structure)
        if selected_structure is not structure
        else baseline_profile
    )
    if hybrid and hybrid.status == "review_required":
        profile = enrich_semantic_profile(profile, hybrid, document)
    extraction = (
        extract_with_llm(document, gateway, max_parallel=max_parallel, prompt_style=prompt_style)
        if gateway
        else None
    )
    # Rules deliberately require review: no claim that this is a complete semantic profile.
    return ResumeAnalysis(
        extraction=extraction,
        document=document,
        quality=quality,
        structure=selected_structure,
        profile=profile,
        hybrid=hybrid,
        baseline_structure=structure if hybrid_settings else None,
        baseline_profile=baseline_profile if hybrid_settings else None,
        extraction_status="review_required",
    )
