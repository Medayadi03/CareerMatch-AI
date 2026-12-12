"""Quick ranking before the LLM: 0 token, explainable, a few ms for 30 offers.

score = 2 x (query wording found in the offer) + CV skills named in the offer text
        (practised in an experience/project = 1, only listed = 0.5)
        + for the spontaneous search, up to 1.5 per CV field the offer names (one of the
        field's tools or its name), in proportion to the field's weight in the CV,
        + 0.5 per intent of the presentation the offer names (wanted, not shown in the CV).
Query wordings: the term, its taxonomy/ESCO spellings and, for a field ('IA'), the tools of
that field (same expansion as the semantic search). A whole word, case and accents ignored.
It only decides which offers get the full analysis; it is never shown as a match score.
"""

import re

from app.extraction.grounding import norm
from app.extraction.models import CandidateProfile
from app.matching.matcher import index_cv
from app.search.models import Prefiltered, SourceOffer
from app.search.profile import FieldInterest
from app.semantic.engine import expansions, field_members

QUERY_WEIGHT = 2.0
FIELD_WEIGHT = 1.5
LEVEL_CREDIT = {"used": 1.0, "certified": 0.5, "listed": 0.5, "learning": 0.25}
INTENT_CREDIT = 0.5  # named in the presentation only (wanted, not shown): like a listed skill


def query_wordings(query: str) -> list[str]:
    return list(dict.fromkeys([*expansions(query), *field_members(query)]))


def _present(term: str, text: str) -> bool:
    key = norm(term)
    return bool(key) and re.search(rf"(?<![\w+#]){re.escape(key)}(?![\w+#])", text) is not None


def prefilter(
    offers: list[SourceOffer],
    query: str,
    cv: CandidateProfile,
    fields: list[FieldInterest] | None = None,
    intents: list[str] | None = None,
    wordings: list[str] | None = None,
) -> list[Prefiltered]:
    # `wordings`: the query's, or the keywords the candidate added to the spontaneous search
    wordings = wordings or (query_wordings(query) if query.strip() else [])
    practices = index_cv(cv)
    top = max((f.weight for f in fields or []), default=1.0)
    field_words = {f.field: [f.field, *field_members(f.field)] for f in fields or []}
    ranked: list[Prefiltered] = []
    for offer in offers:
        text = norm(offer.text)
        terms = [w for w in wordings if _present(w, text)]
        skills = [p for p in practices.values() if _present(p.name, text)]
        named = [f for f in fields or [] if any(_present(w, text) for w in field_words[f.field])]
        wanted = [i for i in intents or [] if _present(i, text)]
        score = (
            QUERY_WEIGHT * bool(terms)
            + sum(LEVEL_CREDIT[p.level] for p in skills)
            + sum(FIELD_WEIGHT * f.weight / top for f in named)
            + INTENT_CREDIT * len(wanted)
        )
        ranked.append(
            Prefiltered(
                offer=offer,
                score=round(score, 2),
                query_terms=terms[:5],
                cv_skills=[p.name for p in skills][:12],
                cv_fields=[f.field for f in named][:4],
            )
        )
    return sorted(ranked, key=lambda r: -r.score)
