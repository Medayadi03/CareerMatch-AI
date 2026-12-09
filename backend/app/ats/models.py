"""ATS evaluation contracts, version 2. Everything is computed by code (0 LLM token).

V2 separates what V1 mixed:
- lexical match (the offer's literal wording in the CV) and normalized match (the same
  skill under an alias, a translation or another spelling) are two independent indicators;
- eligibility (hard criteria: degree level, experience, languages) is distinct from keyword
  coverage: a keyword absent from the CV is 'not found', never a rejection on its own;
- every finding carries references to the CV items that prove it.
"""

from typing import Literal

from pydantic import BaseModel, Field

ATS_VERSION = "ats-v2"

CheckStatus = Literal["ok", "info", "warning", "error"]
Strength = Literal["mandatory", "optional", "mentioned"]


class ParsingCheck(BaseModel):
    id: str
    status: CheckStatus
    message: str
    evidence: list[str] = Field(default_factory=list, description="Line ids or values")


class EvidenceRef(BaseModel):
    """One CV item, from the verified result of /cv/extract."""

    section: str = Field(description="'compétences', 'expérience', 'projets'...")
    item: str = Field(description="Path in the CV result: 'skills[2]', 'experience[0]'")
    label: str | None = Field(default=None, description="Skill name or entry title")
    text: str = Field(description="The CV wording that matched")
    line_ids: list[str] = Field(default_factory=list, description="Source lines of the PDF")


class LexicalMatch(BaseModel):
    """What a literal keyword search finds: the offer's own words, case ignored."""

    found: bool
    cv_form: str | None = None
    evidence: list[EvidenceRef] = Field(default_factory=list)


class NormalizedMatch(BaseModel):
    """The same skill whatever the wording: 'K8s' = Kubernetes, 'English' = anglais."""

    found: bool
    via: Literal["identique", "alias_ou_traduction", "ecriture"] | None = Field(
        default=None,
        description="identique: same name; alias_ou_traduction: taxonomy alias or other "
        "language; ecriture: other spacing or punctuation ('Fast API')",
    )
    cv_form: str | None = None
    evidence: list[EvidenceRef] = Field(default_factory=list)


class KeywordResult(BaseModel):
    term: str = Field(description="The requirement as the offer writes it")
    normalized: str = Field(description="Normalized skill name")
    category: str
    strength: Strength
    status: Literal["trouve_litteral", "trouve_normalise", "non_trouve"]
    lexical: LexicalMatch
    normalized_match: NormalizedMatch
    demonstrated: bool = Field(
        description="Named in an experience, project or association (not only a list)"
    )
    scored: bool = Field(
        default=True,
        description="Counted in the match percentages: technologies, fields and languages; "
        "a phrase outside the taxonomy is searched and shown, not counted (as in matching)",
    )


class EligibilityCriterion(BaseModel):
    criterion: Literal[
        "education_level", "experience", "languages", "mandatory_skills", "constraints"
    ]
    status: Literal["satisfait", "non_satisfait", "a_verifier", "non_applicable"]
    blocking: bool = Field(
        description="Only degree level, experience and languages can make a CV ineligible"
    )
    required: str | None = None
    candidate: str | None = None
    message: str
    evidence: list[EvidenceRef] = Field(default_factory=list)


class Eligibility(BaseModel):
    status: Literal["eligible", "a_verifier", "non_eligible", "cv_seul", "offre_insuffisante"]
    reason: str
    criteria: list[EligibilityCriterion] = Field(default_factory=list)


class LanguageIssue(BaseModel):
    line_id: str
    word: str
    suggestion: str
    kind: Literal["accent", "orthographe"]
    context: str


class TechSpellingIssue(BaseModel):
    line_id: str
    found: str
    correct: str
    kind: Literal["casse", "forme", "faute_de_frappe"]
    context: str


class AtsScores(BaseModel):
    readability: int = Field(ge=0, le=100, description="How well an ATS can read the CV")
    lexical_match: int | None = Field(
        default=None, ge=0, le=100, description="Weighted share of offer terms found literally"
    )
    normalized_match: int | None = Field(
        default=None, ge=0, le=100, description="Weighted share found under any wording"
    )
    mandatory_found: int | None = Field(default=None, description="Mandatory skills found")
    mandatory_total: int | None = None
    language_issues: int
    technology_spelling_issues: int


class AtsReport(BaseModel):
    ats_version: str
    language: Literal["fr", "en"]
    eligibility: Eligibility
    scores: AtsScores
    parsing: list[ParsingCheck]
    keywords: list[KeywordResult] | None = None
    language_issues: list[LanguageIssue]
    technology_spelling: list[TechSpellingIssue]
    recommendations: list[str]
    limits: list[str]
