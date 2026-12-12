"""The checks every proposed line must pass, by code, before the candidate sees it (and
again when it is applied). A failing proposal is dropped, never « repaired ».

1. Template: same commands, braces, brackets, separators and line breaks (`skeleton`), the
   same URLs, lengths, colours (`protected`), no new unescaped special character.
2. No invented technology: every technology of the new line is already in the CV, and every
   technology of the old line is still there (nothing silently removed).
3. No invented fact: exactly the same numbers (dates, durations, percentages, grades).
4. No unproven new name: a capitalised or technical word (« Kubernetes », « GPT-4 »,
   « Node.js ») that the CV never contains is refused, even outside the taxonomy.
5. Size: the visible text grows by 30 % + 40 characters at most (the page must still fit)
   and keeps at least 60 % of its length.
6. Not an instruction: the new text goes through the prompt-injection guard.
7. Same language: a French sentence stays French (measured 2026-12-10: the local model
   translated French CV sentences into English despite the instruction).
8. A real change: the same words in another order or punctuation is not a proposal.
"""

import re
from collections import Counter

from app.cvtex.latex import TexDocument, protected, skeleton, strip_comment, visible
from app.extraction.grounding import norm
from app.matching.matcher import TEXT_PATTERNS
from app.matching.taxonomy import canonical
from app.security.guard import screen

NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
WORD = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9][\w.+#/-]*")
SENTENCE_START = re.compile(r"(?:^|[.!?:;•–—-]\s*|\(\s*)$")


FRENCH = {
    "le",
    "la",
    "les",
    "de",
    "des",
    "du",
    "un",
    "une",
    "et",
    "avec",
    "pour",
    "en",
    "au",
    "aux",
    "sur",
    "par",
    "dans",
    "d",
    "l",
    "à",
    "a",
    "plus",
    "réalisé",
    "réalisée",
    "développement",
    "conception",
    "mise",
    "gestion",
    "application",
    "équipe",
    "équipes",
    "réponses",
}
ENGLISH = {
    "the", "and", "with", "for", "of", "to", "in", "on", "by", "an", "using", "based",
    "powered", "developed", "built", "designed", "faster", "management", "team", "teams",
    "delivering", "responses", "application", "development",
}  # fmt: skip


def language(text: str) -> str | None:
    """'fr' or 'en' when the small words clearly say so, else None."""
    words = re.findall(r"[a-zà-ÿ]+", text.lower().replace("’", "'"))
    french = sum(w in FRENCH for w in words)
    english = sum(w in ENGLISH for w in words)
    if french >= 2 and french > 2 * english:
        return "fr"
    if english >= 2 and english > 2 * french:
        return "en"
    return None


def _words(text: str) -> list[str]:
    return sorted(re.findall(r"\w+", norm(text)))


def technologies(text: str) -> set[str]:
    value = norm(text)
    return {name for pattern, name in TEXT_PATTERNS if pattern.search(value)}


def _unescaped(raw: str, char: str) -> int:
    return len(re.findall(rf"(?<!\\){re.escape(char)}", strip_comment(raw)))


def _known_words(document: TexDocument) -> set[str]:
    words = {norm(w).strip(".,/") for w in WORD.findall(document.body_text)}
    return {w for w in words if w}


def _technical(token: str, before: str) -> bool:
    """A word that names something: capitalised mid-sentence, with a digit, or shaped like a
    product name (camelCase, dots, +, #, /)."""
    core = token.rstrip(".,/-")
    if len(core) < 2:
        return False
    if any(c.isdigit() for c in core) or re.search(r"[a-z][A-Z]|[.+#/]", core[1:]):
        return True
    return core[0].isupper() and not SENTENCE_START.search(before)


def check(old_raw: str, new_raw: str, document: TexDocument) -> list[str]:
    """Problems of the change, in French; empty when it may be proposed."""
    problems: list[str] = []
    if strip_comment(new_raw) == strip_comment(old_raw):
        return ["aucun changement"]
    if skeleton(new_raw) != skeleton(old_raw):
        problems.append("mise en page modifiée (commandes LaTeX différentes)")
    if protected(new_raw) != protected(old_raw):
        problems.append("lien, longueur ou couleur modifiés")
    if "\n" in new_raw or "\r" in new_raw:
        problems.append("saut de ligne ajouté")
    for char in "%$#^~":
        if _unescaped(new_raw, char) > _unescaped(old_raw, char):
            problems.append(f"caractère spécial « {char} » ajouté")
    old_text, new_text = visible(old_raw), visible(new_raw)
    in_cv = technologies(document.body_text)
    invented = technologies(new_text) - in_cv
    if invented:
        problems.append("technologie absente du CV : " + ", ".join(sorted(invented)))
    dropped = technologies(old_text) - technologies(new_text)
    if dropped:
        problems.append("technologie retirée : " + ", ".join(sorted(dropped)))
    if Counter(NUMBER.findall(new_text)) != Counter(NUMBER.findall(old_text)):
        problems.append("nombres ou dates modifiés")
    known = _known_words(document)
    for match in WORD.finditer(new_text):
        token = match.group(0)
        word = norm(token).strip(".,/-")
        if not _technical(token, new_text[: match.start()]) or word in known:
            continue
        if canonical(token) in in_cv or technologies(token) & in_cv:
            continue  # another spelling of a technology the CV has (« FastAPI » / « Fast API »)
        problems.append(f"mot nouveau non prouvé par le CV : « {token} »")
    if len(new_text) > len(old_text) * 1.3 + 40:
        problems.append("texte trop long pour garder la mise en page")
    if len(new_text) < len(old_text) * 0.6:
        problems.append("texte trop raccourci")
    if screen(new_text).suspicious:
        problems.append("texte refusé par la garde anti-injection")
    before_language, after_language = language(old_text), language(new_text)
    if before_language and after_language and before_language != after_language:
        problems.append("langue de la phrase changée")
    if _words(new_text) == _words(old_text):
        problems.append("aucun changement utile (mêmes mots)")
    return problems
