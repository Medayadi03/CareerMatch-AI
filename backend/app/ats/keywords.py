"""Lexical and normalized keyword matching on the verified CV result. 0 token.

Two independent questions for each requirement of the offer:
1. lexical: does the CV contain the offer's own words (case ignored)? This is what a
   literal ATS keyword filter sees;
2. normalized: does the CV name the same skill under any wording (alias, translation,
   spacing)? This is what a careful reader sees.
The CV is read from the result of /cv/extract (skills, technologies, entries, languages),
never re-extracted.
"""

import re
from dataclasses import dataclass

from app.ats.models import EvidenceRef, KeywordResult, LexicalMatch, NormalizedMatch
from app.ats.spelling import tech_key
from app.extraction.grounding import is_common_word_use, norm
from app.extraction.models import CandidateProfile
from app.matching.taxonomy import LANGUAGES, normalize_skill, requirement_kind, spellings
from app.offers.models import Requirement

PRACTICE = {"expérience", "projets", "associations"}


@dataclass(frozen=True)
class CvItem:
    section: str
    ref: str
    label: str | None
    text: str
    line_ids: tuple[str, ...]
    names: tuple[str, ...]  # skill-like names of the item (skill, technologies, language)

    def evidence(self, matched: str) -> EvidenceRef:
        return EvidenceRef(
            section=self.section,
            item=self.ref,
            label=self.label,
            text=matched,
            line_ids=list(self.line_ids),
        )


def cv_items(profile: CandidateProfile) -> list[CvItem]:
    """Every item ALREADY extracted from the CV, with its path and source lines."""
    items: list[CvItem] = []
    identity = profile.identity
    summary = " | ".join(
        v for v in (identity.headline, identity.target_role, identity.presentation) if v
    )
    if summary:
        lines = tuple(identity.presentation_evidence or identity.evidence)
        items.append(CvItem("profil", "identity", None, summary, lines, ()))
    for index, line in enumerate(profile.summary):
        items.append(CvItem("profil", f"summary[{index}]", None, line, (), ()))
    for section, key, entries in (
        ("formation", "education", profile.education),
        ("expérience", "experience", profile.experience),
        ("projets", "projects", profile.projects),
        ("associations", "associations", profile.associations),
    ):
        for index, entry in enumerate(entries):
            parts = [entry.title, entry.description, *entry.highlights, *entry.technologies]
            text = " | ".join(part for part in parts if part)
            if text:
                items.append(
                    CvItem(
                        section,
                        f"{key}[{index}]",
                        entry.title,
                        text,
                        tuple(entry.evidence),
                        tuple(entry.technologies),
                    )
                )
    for index, skill in enumerate(profile.skills):
        items.append(
            CvItem(
                "compétences",
                f"skills[{index}]",
                skill.name,
                skill.name,
                tuple(skill.evidence),
                (skill.name,),
            )
        )
    # A skill group title is written in the CV too ('AI Frameworks: PyTorch, ...'): an ATS
    # reading the text sees it (2026-12-06, user report: 'AI frameworks' not found).
    seen_groups: set[str] = set()
    for index, skill in enumerate(profile.skills):
        group = (skill.category or "").strip()
        if group and group.casefold() not in seen_groups:
            seen_groups.add(group.casefold())
            items.append(
                CvItem(
                    "compétences",
                    f"skills[{index}]",
                    group,
                    group,
                    tuple(skill.evidence),
                    (group,),
                )
            )
    for index, language in enumerate(profile.languages):
        text = f"{language.name} {language.level or ''}".strip()
        items.append(
            CvItem(
                "langues",
                f"languages[{index}]",
                language.name,
                text,
                tuple(language.evidence),
                (language.name,),
            )
        )
    for index, cert in enumerate(profile.certifications):
        items.append(
            CvItem(
                "certifications",
                f"certifications[{index}]",
                cert.name,
                cert.name,
                tuple(cert.evidence),
                (cert.name,),
            )
        )
    return items


def _literal(term: str) -> re.Pattern[str]:
    """The offer's words as written, case ignored, whole words, flexible spaces."""
    words = [re.escape(w) for w in term.split()]
    return re.compile(rf"(?<![\w+#]){r'\s+'.join(words)}(?![\w+#])", re.IGNORECASE)


def lexical_match(requirement: Requirement, items: list[CvItem]) -> LexicalMatch:
    terms = [requirement.name, *requirement.aliases]  # every wording the OFFER uses
    evidence: list[EvidenceRef] = []
    form: str | None = None
    for item in items:
        for term in terms:
            found = _literal(term).search(item.text)
            if found and not is_common_word_use(term, item.text):  # not 'tableau de bord'
                form = form or found.group()
                evidence.append(item.evidence(found.group()))
                break
    return LexicalMatch(found=bool(evidence), cv_form=form, evidence=evidence)


def _language_key(name: str) -> str | None:
    return LANGUAGES.get(norm(name))


def normalized_match(requirement: Requirement, items: list[CvItem]) -> NormalizedMatch:
    target = requirement.normalized or normalize_skill(requirement.name)
    key = norm(target)
    offer_words = {norm(requirement.name), *map(norm, requirement.aliases)}
    language = LANGUAGES.get(key) or (target if target in LANGUAGES.values() else None)
    alias_spellings = spellings(target) - {key}
    target_key = tech_key(target)
    evidence: list[EvidenceRef] = []
    via: str | None = None
    form: str | None = None

    def record(item: CvItem, matched: str, how: str) -> None:
        nonlocal via, form
        evidence.append(item.evidence(matched))
        if via is None or how == "identique":
            via, form = how, matched

    for item in items:
        # 1. A name of the item (skill, technology, language) normalizes to the same skill.
        named = next(
            (
                n
                for n in item.names
                if norm(normalize_skill(n)) == key or (language and _language_key(n) == language)
            ),
            None,
        )
        if named is not None:
            # 'identique' only if the CV uses the offer's own word; 'English' vs 'Anglais'
            # is a translation even though both normalize to 'anglais'.
            if norm(named) in offer_words:
                how = "identique"
            elif not language and tech_key(named) == target_key:
                how = "ecriture"  # 'Fast API' for FastAPI: same letters, other spacing
            else:
                how = "alias_ou_traduction"
            record(item, named, how)
            continue
        text = norm(item.text)
        # 2. The normalized name, or one of its aliases/translations, in the item's text.
        common_word = is_common_word_use(target, item.text)  # 'tableau de bord' != Tableau
        if not common_word and re.search(rf"(?<![\w+#]){re.escape(key)}(?![\w+#])", text):
            record(item, target, "identique" if key in offer_words else "alias_ou_traduction")
            continue
        alias = next(
            (
                a
                for a in alias_spellings
                if re.search(rf"(?<![\w+#]){re.escape(a)}(?![\w+#])", text)
            ),
            None,
        )
        if alias is not None:
            # 'fast api' is an alias only in spacing: still a spelling variant of FastAPI.
            spelling = tech_key(alias) == target_key
            record(item, alias, "ecriture" if spelling else "alias_ou_traduction")
            continue
        # 3. Same letters, other spacing or punctuation: 'Fast API' for FastAPI.
        spelled = (
            _spelled_apart(item.text, target_key)
            if len(target_key) >= 4 and not common_word
            else None
        )
        if spelled:
            record(item, spelled, "ecriture")
    return NormalizedMatch(
        found=bool(evidence),
        via=via,
        cv_form=form,
        evidence=evidence,
    )


def _spelled_apart(text: str, key: str) -> str | None:
    """1 to 3 consecutive WHOLE tokens whose letters equal the skill's: 'Fast API' for
    FastAPI. A substring never counts: 'JavaScript' does not contain the skill Java."""
    tokens = re.findall(r"[\w+#.]+", text)
    for size in (1, 2, 3):
        for start in range(len(tokens) - size + 1):
            window = tokens[start : start + size]
            if tech_key("".join(window).rstrip(".")) == key:
                return " ".join(window).rstrip(".")
    return None


def keyword_results(requirements: list[Requirement], items: list[CvItem]) -> list[KeywordResult]:
    results: list[KeywordResult] = []
    for requirement in requirements:
        if requirement.unverified:
            continue  # read on an image by one engine only: maybe not in the offer at all
        kind = (
            "language" if requirement.category == "language" else requirement_kind(requirement.name)
        )
        if kind == "generic":
            continue  # 'Engineering', 'Software': no keyword a screening would filter on
        lexical = lexical_match(requirement, items)
        normalized = normalized_match(requirement, items)
        if lexical.found and not normalized.found:
            # A literal hit is always the same skill (defensive: keeps the two consistent).
            normalized = NormalizedMatch(
                found=True, via="identique", cv_form=lexical.cv_form, evidence=lexical.evidence
            )
        status = (
            "trouve_litteral"
            if lexical.found
            else "trouve_normalise"
            if normalized.found
            else "non_trouve"
        )
        results.append(
            KeywordResult(
                term=requirement.name,
                normalized=requirement.normalized or normalize_skill(requirement.name),
                category=requirement.category,
                strength=requirement.strength,
                status=status,
                lexical=lexical,
                normalized_match=normalized,
                demonstrated=any(e.section in PRACTICE for e in normalized.evidence),
                scored=kind != "unknown" and requirement.category != "soft_skill",
            )
        )
    return results
