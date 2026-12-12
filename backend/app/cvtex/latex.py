"""Reading a LaTeX CV line by line, without a LaTeX engine.

The template is everything that is not plain text: the preamble, the commands, braces,
brackets, column separators, line breaks, URLs and lengths. Only the plain text between
them may change, so the PDF keeps its look (option A, user's choice 2026-12-10).

- `skeleton(raw)`: the sequence of commands and structural characters of a line. An edit is
  valid only if it keeps the skeleton identical.
- `protected(raw)`: arguments that are not prose (URLs, lengths, labels, colours, files);
  they must stay identical too.
- `visible(raw)`: the text a reader sees, used to find technologies, numbers and words.
- `runs(raw)`: the plain-text spans of a line, the only places where text is replaced.

Lines before the first section (name, contacts, links), the preamble, education lines and
comments are never edited.
"""

import re
from dataclasses import dataclass
from typing import Literal

from app.extraction.grounding import norm

Section = Literal["header", "experience", "projects", "skills", "education", "other"]
SECTION_WORDS: dict[Section, tuple[str, ...]] = {
    "skills": ("competence", "skill", "technolog", "outil", "tool", "stack", "savoir-faire"),
    "projects": ("projet", "project", "realisation", "portfolio"),
    "experience": ("experience", "stage", "internship", "emploi", "employment", "work",
                   "parcours pro"),
    "education": ("formation", "education", "etude", "diplome", "cursus", "academic",
                  "certification"),
}  # fmt: skip
HEADING = re.compile(
    r"\\(?:sub)?section\*?\s*(?:\[[^\]]*\])?\s*\{([^{}]*)\}"
    r"|\\(?:cvsection|resumesection|sectiontitle|cvsect|Section)\*?\s*\{([^{}]*)\}"
)
# Arguments that are not prose: they never change.
PROTECTED = re.compile(
    r"\\(?:href|url|includegraphics|input|include|label|ref|vspace|hspace|setlength|"
    r"addtolength|color|textcolor|colorbox|fontsize|definecolor|faIcon|fa[A-Z]\w*|icon)\*?"
    r"(?:\s*\[[^\]]*\])?(?:\s*\{[^{}]*\})"
)
ENVIRONMENT = re.compile(r"\\(?:begin|end)\s*\{[^{}]*\}(?:\s*\[[^\]]*\])?")
TOKEN = re.compile(r"\\\\|\\[&%$#_{}~^ ,;!]|\\[a-zA-Z@]+\*?|[{}\[\]&]")
ESCAPED = re.compile(r"\\([&%$#_{}])")
COMMENT = re.compile(r"(?<!\\)%.*$")
SPECIALS = "%$#_^~&"


def strip_comment(raw: str) -> str:
    return COMMENT.sub("", raw)


def skeleton(raw: str) -> list[str]:
    """Commands and structure of a line; escaped characters are text, not structure."""
    tokens = TOKEN.findall(strip_comment(raw))
    return [t for t in tokens if not (len(t) == 2 and t[0] == "\\" and t[1] in "&%$#_{}")]


def protected(raw: str) -> list[str]:
    return [m.group(0) for m in PROTECTED.finditer(strip_comment(raw))]


def visible(raw: str) -> str:
    text = strip_comment(raw)
    text = ENVIRONMENT.sub(" ", text)
    text = re.sub(r"\\(?:href|textcolor|colorbox)\s*\{[^{}]*\}", " ", text)  # keep link text
    text = PROTECTED.sub(" ", text)
    text = re.sub(r"\\\\(?:\[[^\]]*\])?", " ", text)
    text = re.sub(r"\\[a-zA-Z@]+\*?(?:\s*\[[^\]]*\])?", " ", text)
    text = re.sub(r"\\[~^ ,;!]|(?<!\\)[{}&~]", " ", text)
    text = ESCAPED.sub(r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def unescape(text: str) -> str:
    return ESCAPED.sub(r"\1", text)


def escape(text: str) -> str:
    """Plain text from the model or the offer, made safe to place in a LaTeX line."""
    out = text.replace("\\", " ").replace("{", "(").replace("}", ")")
    for char in "&%$#_":
        out = out.replace(char, "\\" + char)
    return out.replace("^", " ").replace("~", " ")


@dataclass(frozen=True)
class Run:
    start: int
    end: int
    text: str  # unescaped plain text


PIECE = re.compile(
    r"(?P<escaped>\\[&%$#_])"
    r"|(?P<structure>\\\\|\\[a-zA-Z@]+\*?|\\.|[{}\[\]&$#^~_])"
    r"|(?P<text>[^\\{}\[\]&%$#^~_]+)"
)


def runs(raw: str) -> list[Run]:
    """Plain-text spans of a line: never a command name, an option in [...], a protected
    argument (URL, length...) or a comment. Escaped characters belong to the text."""
    code = strip_comment(raw)
    blocked = [(m.start(), m.end()) for m in PROTECTED.finditer(code)]
    blocked += [(m.start(), m.end()) for m in ENVIRONMENT.finditer(code)]
    found: list[Run] = []
    start: int | None = None
    end = 0
    brackets = 0

    def close() -> None:
        nonlocal start
        if start is not None:
            text = unescape(code[start:end])
            if text.strip():
                found.append(Run(start, end, text))
        start = None

    for piece in PIECE.finditer(code):
        kind = piece.lastgroup
        inside = any(a <= piece.start() < b for a, b in blocked)
        if kind == "structure":
            close()
            brackets += {"[": 1, "]": -1}.get(piece.group(0), 0)
            brackets = max(brackets, 0)
            continue
        if inside or brackets:
            close()
            continue
        if start is None:
            start = piece.start()
        end = piece.end()
    close()
    return found


@dataclass(frozen=True)
class TexLine:
    number: int  # 1-based, as in an editor
    raw: str  # without the line ending
    section: Section
    text: str  # visible text

    @property
    def editable(self) -> bool:
        return self.section in {"experience", "projects", "skills", "other"} and bool(self.text)


@dataclass(frozen=True)
class TexDocument:
    source: str
    lines: list[TexLine]
    newline: str

    def line(self, number: int) -> TexLine | None:
        return self.lines[number - 1] if 1 <= number <= len(self.lines) else None

    @property
    def body_text(self) -> str:
        return "\n".join(line.text for line in self.lines if line.section != "header" or line.text)


def section_kind(title: str) -> Section:
    value = norm(title)
    for kind, words in SECTION_WORDS.items():
        if any(word in value for word in words):
            return kind
    return "other"


def parse(source: str) -> TexDocument:
    """Lines with their section. Raises ValueError when this is not a LaTeX document body."""
    newline = "\r\n" if "\r\n" in source else "\n"
    raw_lines = source.split(newline)
    begin = next(
        (i for i, r in enumerate(raw_lines) if "\\begin{document}" in strip_comment(r)), None
    )
    if begin is None:
        raise ValueError(
            "Fichier LaTeX sans \\begin{document} : envoyez le fichier principal du CV."
        )
    lines: list[TexLine] = []
    section: Section = "header"
    ended = False
    for index, raw in enumerate(raw_lines):
        code = strip_comment(raw)
        heading = HEADING.search(code)
        in_body = begin < index and not ended
        if "\\end{document}" in code:
            ended = True
        if in_body and heading:
            section = section_kind(heading.group(1) or heading.group(2) or "")
            lines.append(TexLine(index + 1, raw, "header", ""))  # headings are never edited
            continue
        kind: Section = section if in_body else "header"
        text = visible(raw) if in_body else ""
        lines.append(TexLine(index + 1, raw, kind, text))
    if all(line.section == "header" for line in lines):
        raise ValueError(
            "Aucune section reconnue (\\section{...}) : modèle de CV non pris en charge."
        )
    return TexDocument(source, lines, newline)


def replace_lines(document: TexDocument, changes: dict[int, str]) -> str:
    """The source with some lines replaced; everything else byte for byte identical."""
    out = [changes.get(line.number, line.raw) for line in document.lines]
    return document.newline.join(out)
