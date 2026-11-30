"""The evaluation corpus and its scorer must be right before any benchmark is trusted."""

import copy
from pathlib import Path

from app.documents.parser import parse_pdf
from scripts.eval_corpus import gold, load_specs, render
from scripts.eval_metrics import overall, score


def test_every_gold_value_is_visible_in_its_rendered_pdf(tmp_path: Path) -> None:
    for spec in load_specs():
        pdf = tmp_path / f"{spec['id']}.pdf"
        render(spec, pdf)
        text = " ".join(page.text for page in parse_pdf(pdf.read_bytes()).pages)
        text = " ".join(text.split())
        expected = gold(spec)
        values = [expected["identity"]["full_name"]]
        for entries in expected["entries"].values():
            for entry in entries:
                values += [entry["title"], *entry["technologies"]]
        values += [skill["name"] for skill in expected["skills"]]
        missing = [v for v in values if v not in text]
        assert not missing, (spec["id"], missing)


def test_perfect_prediction_scores_one_and_errors_are_counted() -> None:
    expected = gold(load_specs()[0])
    assert overall(score(expected, copy.deepcopy(expected))).f1 == 1.0

    degraded = copy.deepcopy(expected)
    degraded["entries"]["experience"][0]["technologies"].append("Kubernetes")  # hallucination
    degraded["entries"]["experience"][0]["technologies"].remove("Airflow")  # miss
    degraded["identity"]["phone"] = "+216 22 333 445"
    counts = score(expected, degraded)
    assert (counts["technologies"].fp, counts["technologies"].fn) == (1, 1)
    assert (counts["contacts"].fp, counts["contacts"].fn) == (1, 1)
    assert overall(counts).f1 < 1.0


def test_phone_and_url_formats_are_compared_canonically() -> None:
    expected = gold(load_specs()[0])
    variant = copy.deepcopy(expected)
    variant["identity"]["phone"] = "+21622333444"
    variant["identity"]["github"] = "https://github.com/sbenali-demo/"
    assert score(expected, variant)["contacts"].fn == 0


def test_labelled_skill_group_does_not_open_a_languages_section(tmp_path: Path) -> None:
    from app.documents.layout import inspect_layout
    from app.extraction.segmenter import segment

    spec = next(s for s in load_specs() if s["id"] == "cv03-en-software")
    render(spec, tmp_path / "cv03.pdf")
    sections = segment(inspect_layout(parse_pdf((tmp_path / "cv03.pdf").read_bytes())))
    skills = next(s for s in sections if s.kind == "skills")
    assert [line.text.split(":")[0] for line in skills.lines] == ["Languages", "Backend", "DevOps"]
    assert [s.kind for s in sections].count("languages") == 1
