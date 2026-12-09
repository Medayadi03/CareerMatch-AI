"""Apply the skill judge to what was extracted from an offer or a CV (text, PDF, image).

Only names outside the taxonomy are judged ('Bash', 'catalogue de services'); a known name
is never second-guessed. A term read as noise is removed and kept in `judged_out` with its
score; a term read as a skill keeps its score (`skill_score`) and is then scored by the
matcher as a technology. Embeddings unavailable: nothing changes (the rules decide).
"""

from app.extraction.models import CandidateProfile, JudgedTerm
from app.matching.skill_judge import SkillJudge, Verdict
from app.matching.taxonomy import is_known_name, requirement_kind
from app.offers.models import OfferProfile
from app.semantic.embeddings import EmbeddingError

JUDGED = {"juge", "regles", "contrainte"}  # verdicts that may remove or score a term


def _candidates(names: list[str]) -> list[str]:
    return list(
        dict.fromkeys(n for n in names if not is_known_name(n) and requirement_kind(n) != "generic")
    )


def _noise(term: str, verdict: Verdict) -> JudgedTerm:
    if verdict.reason == "contrainte":
        reason = "contrainte administrative (règle), pas une compétence"
    else:
        reason = f"bruit selon le juge ({verdict.reason})"
    return JudgedTerm(term=term, score=round(verdict.score, 3), reason=reason)


def _verdicts(judge: SkillJudge, names: list[str]) -> dict[str, Verdict] | None:
    if not names:
        return {}
    try:
        return {v.term: v for v in judge.judge(names)}
    except EmbeddingError:
        return None


def judge_offer(profile: OfferProfile, judge: SkillJudge) -> list[JudgedTerm] | None:
    """Technical requirements outside the taxonomy. None when the judge could not run."""
    names = _candidates(
        [r.name for r in profile.requirements if r.category == "technical" and not r.unverified]
    )
    verdicts = _verdicts(judge, names)
    if verdicts is None:
        return None
    removed: list[JudgedTerm] = []
    kept = []
    for requirement in profile.requirements:
        verdict = verdicts.get(requirement.name)
        if verdict is None or verdict.reason not in JUDGED:
            kept.append(requirement)
        elif verdict.kept:
            kept.append(requirement.model_copy(update={"skill_score": round(verdict.score, 3)}))
        else:
            removed.append(_noise(requirement.name, verdict))
    profile.requirements = kept
    return removed


def judge_cv(profile: CandidateProfile, judge: SkillJudge) -> list[JudgedTerm] | None:
    """Declared skills outside the taxonomy. None when the judge could not run."""
    verdicts = _verdicts(judge, _candidates([s.name for s in profile.skills]))
    if verdicts is None:
        return None
    removed: list[JudgedTerm] = []
    kept = []
    for skill in profile.skills:
        verdict = verdicts.get(skill.name)
        if verdict is None or verdict.reason not in JUDGED:
            kept.append(skill)
        elif verdict.kept:
            kept.append(skill.model_copy(update={"skill_score": round(verdict.score, 3)}))
        else:
            removed.append(_noise(skill.name, verdict))
    profile.skills = kept
    return removed
