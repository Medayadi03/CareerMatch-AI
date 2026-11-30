"""Reproducible synthetic acceptance probes, not a representative accuracy benchmark."""

import argparse
import hashlib
import json
import platform
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

import pymupdf

from app.documents.parser import parse_pdf
from app.documents.pipeline import ResumeAnalysis, analyze_document
from app.documents.profile import validate_profile_sources


@dataclass(frozen=True)
class Probe:
    name: str
    pages: tuple[str, ...]
    expected: dict[str, object]
    right_column: str = ""


PROBES = (
    Probe(
        "explicit_identity",
        ("Nom : Alex Exemple\nContact\nalex@example.com",),
        {"name": "Alex Exemple", "candidate_emails": ["alex@example.com"]},
    ),
    Probe(
        "selected_work",
        ("Skills\nPython\nSelected work\nAtlas API\nDescription : API Python",),
        {"project_titles": ["Atlas API"], "skills": ["Python"]},
    ),
    Probe(
        "two_jobs_one_block",
        (
            "Experience\nDeveloper - Entreprise Alpha\n2023 - 2024\n"
            "Implementation API Python.\nAnalyst - Entreprise Beta\n2024 - 2025\nReporting SQL.",
        ),
        {"experience_count": 2, "employers": ["Entreprise Alpha", "Entreprise Beta"]},
    ),
    Probe(
        "unlabelled_contact_phone",
        ("Contact\nalex@example.com\n20 123 456",),
        {"phones": ["20 123 456"]},
    ),
    Probe(
        "dates_not_phone", ("Contact\n2020-2024\nFormation\nMaster informatique",), {"phones": []}
    ),
    Probe(
        "reference_is_not_candidate",
        ("Contact\nalex@example.com\nReferences\nmanager@example.org",),
        {"candidate_emails": ["alex@example.com"]},
    ),
    Probe(
        "explicit_projects",
        (
            "Projet : Atlas\nDescription : API Python\nProjet : Boreal\n"
            "Description : Interface React",
        ),
        {"project_titles": ["Atlas", "Boreal"], "project_technologies": [["Python"], ["React"]]},
    ),
    Probe(
        "role_in_description",
        (
            "Experience\nPoste : Developer\nEntreprise : Exemple\n"
            "Description : Formation analyst et support de l'equipe.",
        ),
        {"experience_count": 1, "employers": ["Exemple"]},
    ),
    Probe(
        "education",
        (
            "Formation\nDiplome : Master informatique\n"
            "Etablissement : Universite fictive\n2024 - 2026",
        ),
        {"education_titles": ["Master informatique"]},
    ),
    Probe("empty_scan_without_ocr", ("",), {"quality": "unusable", "status": "blocked"}),
    Probe(
        "page_continuation",
        (
            "Experience\nPoste : Developer\nEntreprise : Exemple",
            "Developpement API Python et documentation de la solution.",
        ),
        {
            "experience_descriptions": [
                ["Developpement API Python et documentation de la solution."]
            ]
        },
    ),
    Probe(
        "unknown_heading",
        ("Skills\nPython\nEngineering portfolio\nAtlas API\nDescription : API SQL",),
        {"project_titles": ["Atlas API"], "skills": ["Python"]},
    ),
    Probe(
        "two_columns",
        ("Skills\nPython\nSQL",),
        {"skills": ["Python", "SQL"], "project_titles": ["Atlas"]},
        right_column="Projects\nAtlas\nDescription : API React",
    ),
)


def create_pdf(probe: Probe) -> bytes:
    with pymupdf.open() as pdf:
        for index, text in enumerate(probe.pages):
            page = pdf.new_page()
            if text:
                page.insert_text((50, 50), text, fontsize=10)
            if index == 0 and probe.right_column:
                page.insert_text((310, 50), probe.right_column, fontsize=10)
        return bytes(pdf.tobytes())


def observations(result: ResumeAnalysis) -> dict[str, object]:
    values: dict[str, object] = {
        "quality": result.quality.status,
        "status": result.extraction_status,
    }
    profile = result.profile
    if profile is None:
        return values
    validate_profile_sources(profile, result.document)
    values.update(
        {
            "name": profile.identity.full_name.value if profile.identity.full_name else None,
            "candidate_emails": [
                c.value
                for c in profile.contacts
                if c.kind == "email" and c.association == "candidate_contact"
            ],
            "phones": [c.value for c in profile.contacts if c.kind == "phone"],
            "skills": [s.value for s in profile.skills],
            "experience_count": len(profile.experience),
            "employers": [
                e.organization.value if e.organization else None for e in profile.experience
            ],
            "experience_descriptions": [
                [d.value for d in e.description] for e in profile.experience
            ],
            "project_titles": [e.title.value if e.title else None for e in profile.projects],
            "project_technologies": [[t.value for t in e.technologies] for e in profile.projects],
            "education_titles": [e.title.value if e.title else None for e in profile.education],
        }
    )
    return values


def compare(expected: dict[str, object], actual: dict[str, object]) -> list[dict[str, object]]:
    return [
        {
            "field": key,
            "expected": value,
            "actual": actual.get(key),
            "passed": key in actual and actual[key] == value,
        }
        for key, value in expected.items()
    ]


def run_validation() -> dict[str, object]:
    cases: list[dict[str, object]] = []
    for probe in PROBES:
        content = create_pdf(probe)
        started = perf_counter()
        result = analyze_document(parse_pdf(content))
        elapsed = round((perf_counter() - started) * 1000, 3)
        checks = compare(probe.expected, observations(result))
        cases.append(
            {
                "case": probe.name,
                "passed": all(c["passed"] for c in checks),
                "checks": checks,
                "wall_ms": elapsed,
                "quality": result.quality.status,
                "status": result.extraction_status,
            }
        )
    root = Path(__file__).resolve().parents[1]
    return {
        "corpus": "synthetic-acceptance-v1",
        "python": platform.python_version(),
        "pymupdf": pymupdf.VersionBind,
        "implementation_sha256": hashlib.sha256(
            b"".join(p.read_bytes() for p in sorted((root / "app/documents").glob("*.py")))
        ).hexdigest(),
        "probe_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "passed_cases": sum(bool(c["passed"]) for c in cases),
        "total_cases": len(cases),
        "all_passed": all(c["passed"] for c in cases),
        "cases": cases,
        "limitations": [
            "Known development probes, not an independent test partition",
            "Partial field annotations, not field-level precision/recall",
            "Single-run latency is diagnostic, not a performance benchmark",
            "No LLM, OCR or semantic intention validation in these probes",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = run_validation()
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({k: report[k] for k in ("passed_cases", "total_cases", "all_passed")}))
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
