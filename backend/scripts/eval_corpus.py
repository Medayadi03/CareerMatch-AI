"""Render the synthetic evaluation corpus: one spec -> one PDF + one exact gold profile.

Gold labels come from the same spec that draws the PDF, so they are exact by
construction and adding a CV needs no manual annotation. Layout variety (fonts,
separators, bullets, date placement, sub-sections, inline vs sub-heading skill groups)
is driven by each spec's `style`.
"""

import json
import textwrap
from pathlib import Path
from typing import Any

import pymupdf

CORPUS = Path(__file__).resolve().parents[2] / "datasets" / "cv-eval-v1" / "cvs.json"
HELVETICA = (("helv", None), ("hebo", None))  # built into PyMuPDF: available everywhere
# Arial on Windows (where the measurements were made); Liberation Sans, metric-compatible
# with Arial, on Linux; otherwise Helvetica. CI runs on Linux without Windows fonts.
ARIAL_CANDIDATES = (
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    (
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ),
)


def _arial() -> tuple[tuple[str, str | None], tuple[str, str | None]]:
    for regular, bold in ARIAL_CANDIDATES:
        if Path(regular).is_file() and Path(bold).is_file():
            return ("ar", regular), ("ab", bold)
    return HELVETICA


FONTS = {"arial": _arial(), "helv": HELVETICA}
DATE_COLUMN_CHARS = 8  # spaces before right-aligned dates: a visible alignment gap


def load_specs(path: Path = CORPUS) -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))["cvs"]
    return specs


def skill_name(item: str | dict[str, Any]) -> str:
    return item if isinstance(item, str) else str(item["name"])


class Writer:
    def __init__(self, font: str) -> None:
        self.doc = pymupdf.open()
        self.regular, self.bold = FONTS[font]
        self.page = self.doc.new_page()
        self.y = 50.0

    def line(self, text: str, size: float = 9, bold: bool = False, x: float = 50) -> None:
        if self.y > 800:
            self.page, self.y = self.doc.new_page(), 50.0
        name, file = self.bold if bold else self.regular
        self.page.insert_text((x, self.y), text, fontsize=size, fontname=name, fontfile=file)
        self.y += size + 5

    def link(self, text: str, uri: str, size: float = 9, x: float = 50) -> None:
        name, file = self.regular
        self.page.insert_text((x, self.y), text, fontsize=size, fontname=name, fontfile=file)
        width = pymupdf.get_text_length(text, fontsize=size)
        rect = pymupdf.Rect(x, self.y - size, x + width, self.y + 2)
        self.page.insert_link({"kind": pymupdf.LINK_URI, "from": rect, "uri": uri})
        self.y += size + 5

    def paragraph(self, text: str, size: float = 9, x: float = 50, width: int = 95) -> None:
        for chunk in textwrap.wrap(text, width):
            self.line(chunk, size, x=x)

    def gap(self, size: float = 6) -> None:
        self.y += size


def render(spec: dict[str, Any], destination: Path) -> None:
    style, identity = spec["style"], spec["identity"]
    english = "-en-" in spec["id"]
    colon = ": " if english else " : "
    sep = style["separator"]
    out = Writer(style["font"])
    out.line(identity["full_name"], 18, bold=True)
    out.line(identity["headline"], 11)
    contacts = [identity["location"]] + [identity[k] for k in ("email", "phone") if k in identity]
    out.line("  |  ".join(contacts))
    links = [identity[k] for k in ("linkedin", "github") if k in identity]
    if links:
        out.line("  |  ".join(links))
    if "portfolio" in identity:
        out.link("Portfolio", identity["portfolio"])
    if "header_extra" in identity:
        out.line(identity["header_extra"], 10)
    if identity.get("presentation_mode") == "header":
        out.gap(4)
        out.paragraph(identity["presentation"])

    def heading(text: str) -> None:
        out.gap()
        out.line(text.upper() if style["heading_case"] == "upper" else text, 12, bold=True)

    def item(entry: dict[str, Any], indent: float = 50) -> None:
        title = entry["title"]
        if entry.get("organization"):
            title += sep + entry["organization"]
            if entry.get("location"):
                title += ", " + entry["location"]
        if entry.get("dates"):
            gap = " " * DATE_COLUMN_CHARS if style["dates"] == "right" else sep
            title += gap + entry["dates"]
        out.line(title, 10, bold=True, x=indent)
        details = entry.get("details", [])
        for detail in details:
            out.line(f"{style['bullet']} {detail}", x=indent + 10)
        technologies = entry.get("technologies", [])
        mode = entry.get("tech_line")
        missing = [t for t in technologies if not any(t in d for d in details)]
        if mode == "labelled_fr":
            out.line("Technologies : " + ", ".join(technologies), x=indent + 10)
        elif mode == "labelled_en":
            out.line("Tech stack: " + ", ".join(technologies), x=indent + 10)
        elif mode == "plain" or missing:
            out.line(", ".join(technologies if mode == "plain" else missing), x=indent + 10)

    for section in spec["sections"]:
        heading(section["heading"])
        kind = section["kind"]
        if kind == "summary":
            out.paragraph(section["presentation"])
        elif "subsections" in section:
            for sub in section["subsections"]:
                out.line(sub["title"], 10, bold=True)
                for entry in sub["items"]:
                    item(entry, indent=60)
        elif kind in {"education", "experience", "projects", "associations"}:
            for entry in section["items"]:
                item(entry)
        elif kind == "skills":
            for group in section["groups"]:
                names = [
                    s
                    if isinstance(s, str)
                    else s.get("prefix", "") + s["name"] + s.get("suffix", "")
                    for s in group["items"]
                ]
                if group["style"] == "subheading":
                    out.line(group["category"], 10, bold=True)
                    out.line(", ".join(names), x=60)
                else:
                    out.line(group["category"] + colon + ", ".join(names))
        elif kind == "languages":
            if section["format"] == "parentheses":
                out.line(", ".join(f"{i['name']} ({i['level']})" for i in section["items"]))
            else:
                out.line(" | ".join(f"{i['name']}{colon}{i['level']}" for i in section["items"]))
        elif kind == "certifications":
            for cert in section["items"]:
                text = cert["name"] + (sep + cert["issuer"] if cert.get("issuer") else "")
                out.line(text + (f" ({cert['date']})" if cert.get("date") else ""))
    destination.parent.mkdir(parents=True, exist_ok=True)
    out.doc.save(destination)


def gold(spec: dict[str, Any]) -> dict[str, Any]:
    identity = spec["identity"]
    result: dict[str, Any] = {
        "identity": {
            key: identity.get(key)
            for key in (
                "full_name",
                "headline",
                "location",
                "target_role",
                "email",
                "phone",
                "linkedin",
                "github",
                "portfolio",
            )
        },
        "entries": {"education": [], "experience": [], "projects": [], "associations": []},
        "skills": [],
        "languages": [],
        "certifications": [],
        "subsections": [],
    }
    result["identity"]["presentation"] = identity.get("presentation")

    def entry(item: dict[str, Any], subsection: str | None) -> dict[str, Any]:
        return {
            "subsection": subsection,
            **{k: item.get(k) for k in ("title", "organization", "location", "start", "end")},
            "is_current": bool(item.get("is_current")),
            "technologies": item.get("technologies", []),
        }

    for section in spec["sections"]:
        kind = section["kind"]
        if kind == "summary":
            result["identity"]["presentation"] = section["presentation"]
        elif kind in result["entries"]:
            for sub in section.get("subsections", []):
                result["subsections"].append([kind, sub["title"]])
                result["entries"][kind].extend(entry(i, sub["title"]) for i in sub["items"])
            result["entries"][kind].extend(entry(i, None) for i in section.get("items", []))
        elif kind == "skills":
            for group in section["groups"]:
                if group["style"] == "subheading":
                    result["subsections"].append(["skills", group["category"]])
                for skill in group["items"]:
                    result["skills"].append(
                        {
                            "name": skill_name(skill),
                            "category": group["category"],
                            "assertion": "claimed"
                            if isinstance(skill, str)
                            else skill.get("assertion", "claimed"),
                        }
                    )
        elif kind == "languages":
            result["languages"] = [{"name": i["name"], "cefr": i["cefr"]} for i in section["items"]]
        elif kind == "certifications":
            result["certifications"] = [
                {"name": c["name"], "issuer": c.get("issuer")} for c in section["items"]
            ]
    return result


def build(output_dir: Path) -> list[tuple[str, Path, dict[str, Any]]]:
    """Render every PDF (overwriting generated files only) and return (id, pdf, gold)."""
    built = []
    for spec in load_specs():
        pdf = output_dir / f"{spec['id']}.pdf"
        render(spec, pdf)
        built.append((spec["id"], pdf, gold(spec)))
    return built


if __name__ == "__main__":
    target = Path(__file__).resolve().parents[2] / ".runtime" / "eval" / "cv-eval-v1"
    for cv_id, pdf, expected in build(target):
        (target / f"{cv_id}.gold.json").write_text(
            json.dumps(expected, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(cv_id, pdf)
