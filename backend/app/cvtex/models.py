"""Contracts of the LaTeX CV improvement agent (docs/CV_LATEX.md)."""

from typing import Literal

from pydantic import BaseModel, Field

ProposalKind = Literal["orthographe", "competence", "reformulation"]
NoteStatus = Literal["transferable", "adaptable", "missing", "listed"]


class Proposal(BaseModel):
    """One change of one line, shown to the candidate who accepts or refuses it."""

    id: str
    kind: ProposalKind
    line: int = Field(ge=1, description="Line number in the .tex file")
    section: str
    before: str = Field(max_length=4000, description="The LaTeX line as it is")
    after: str = Field(max_length=4000, description="The LaTeX line proposed")
    before_text: str = Field(description="What a reader sees today")
    after_text: str = Field(description="What a reader would see")
    reason: str
    requirements: list[str] = Field(default_factory=list, description="Offer terms concerned")
    evidence: list[str] = Field(
        default_factory=list, description="CV items proving the technologies used"
    )


class Note(BaseModel):
    """An offer requirement the agent does not write into the CV, and why."""

    requirement: str
    status: NoteStatus
    message: str


class Rejected(BaseModel):
    line: int
    reason: str


class AgentStep(BaseModel):
    name: str
    detail: str
    elapsed_ms: float


class TexReview(BaseModel):
    offer: str
    score: int | None = Field(description="The CV x offer score the proposals are built on")
    proposals: list[Proposal]
    notes: list[Note]
    rejected: list[Rejected] = Field(
        description="Model proposals refused by the checks (never shown as proposals)"
    )
    steps: list[AgentStep]
    limits: list[str]


class ApplyRequest(BaseModel):
    tex: str = Field(min_length=1, max_length=300_000)
    accepted: list[Proposal] = Field(max_length=200)


class Refusal(BaseModel):
    id: str
    reason: str


class ApplyResult(BaseModel):
    tex: str
    applied: list[str]
    refused: list[Refusal]


class RewriteItem(BaseModel):
    line: int = Field(ge=1)
    text: str = Field(max_length=600)
    reason: str = Field(default="", max_length=200)


class RewriteDraft(BaseModel):
    items: list[RewriteItem] = Field(default_factory=list, max_length=6)
