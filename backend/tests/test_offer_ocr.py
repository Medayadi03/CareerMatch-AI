"""Offers given as images: OCR parsing, isolation errors, same pipeline (synthetic data)."""

import shutil

import pymupdf
import pytest
from test_offer_extraction import OFFER, client

from app.documents.ocr import (
    OcrError,
    OcrInfo,
    OcrOutput,
    fix_ocr_text,
    image_format,
    ocr_isolated,
    parse_tsv,
)

HEADER = (
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
)


def row(block: int, line: int, conf: float, text: str) -> str:
    return f"5\t1\t{block}\t1\t{line}\t1\t0\t0\t10\t10\t{conf}\t{text}"


def screenshot(text: str = OFFER) -> bytes:
    """A synthetic offer rendered like a screen capture (no real offer, no personal data)."""
    with pymupdf.open() as pdf:
        page, y = pdf.new_page(width=700, height=760), 30.0
        for value in text.splitlines():
            if value.strip():
                page.insert_text((24, y), value, fontsize=10, fontname="helv")
            y += 15
        return bytes(page.get_pixmap(dpi=110).tobytes("png"))


def test_image_format_trusts_magic_bytes_only() -> None:
    assert image_format(screenshot()) == "png"
    assert image_format(b"\xff\xd8\xff\xe0rest") == "jpeg"
    assert image_format(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "webp"
    assert image_format(b"%PDF-1.7") is None


def test_tsv_lines_keep_reading_order_and_drop_icon_noise() -> None:
    tsv = "\n".join(
        [
            HEADER,
            "4\t1\t1\t1\t1\t0\t0\t0\t0\t0\t-1\t",  # line-level row: ignored
            row(1, 1, 96, "Profil"),
            row(1, 1, 95, "recherché"),
            row(1, 2, 30, "©"),  # icon read as a symbol, low confidence: dropped
            row(1, 2, 91, "Python"),
            row(2, 1, 40, "Dockre"),
        ]
    )
    assert parse_tsv(tsv) == [("Profil recherché", 95.5), ("Python", 91.0), ("Dockre", 40.0)]


def test_isolated_child_rejects_a_non_image() -> None:
    with pytest.raises(OcrError) as error:
        ocr_isolated(b"plain text, not an image", "fra+eng", 10)
    assert (error.value.status, error.value.code) == (415, "unsupported_image")


def fake_ocr(confidence: float = 93.0, low: list[str] | None = None) -> OcrOutput:
    text = "\n".join(line for line in OFFER.splitlines() if line.strip())
    return OcrOutput(
        text=text,
        info=OcrInfo(
            engine="tesseract",
            languages="fra+eng",
            image_format="png",
            width=700,
            height=760,
            upscaled=True,
            lines=text.count("\n") + 1,
            characters=len(text),
            mean_confidence=confidence,
            low_confidence_lines=low or [],
            wall_ms=1.0,
        ),
    )


def test_image_offer_goes_through_the_same_pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.api.offers.ocr_isolated", lambda *_: fake_ocr())
    with client() as test:
        texte = test.post("/api/v1/offers/extract", data={"source_type": "texte", "text": OFFER})
        image = test.post(
            "/api/v1/offers/extract",
            data={"source_type": "image"},
            files={"file": ("offre.png", screenshot(), "image/png")},
        )
        assert image.status_code == 200, image.text
        body = image.json()
        assert body["source_type"] == "image" and "warnings" not in body
        keys = ("mandatory_skills", "preferred_skills", "project_technologies")
        assert [body[k] for k in keys] == [texte.json()[k] for k in keys]
        details = test.get(body["details_url"]).json()
        assert details["ocr"]["engine"] == "tesseract"


def test_low_ocr_confidence_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.api.offers.ocr_isolated", lambda *_: fake_ocr(62.0, ["Dockre serait un pls"])
    )
    with client() as test:
        body = test.post(
            "/api/v1/offers/extract",
            data={"source_type": "image"},
            files={"file": ("offre.png", screenshot(), "image/png")},
        ).json()
    assert len(body["warnings"]) == 2 and "62/100" in body["warnings"][0]


def test_image_type_errors() -> None:
    with client() as test:
        missing = test.post("/api/v1/offers/extract", data={"source_type": "image"})
        assert missing.json()["detail"]["code"] == "missing_file"
        pdf = test.post(
            "/api/v1/offers/extract",
            data={"source_type": "image"},
            files={"file": ("offre.png", b"%PDF-1.7 fake", "image/png")},
        )
        assert (pdf.status_code, pdf.json()["detail"]["code"]) == (415, "unsupported_image")
        both = test.post(
            "/api/v1/offers/extract",
            data={"source_type": "image", "text": OFFER},
            files={"file": ("offre.png", screenshot(), "image/png")},
        )
        assert both.json()["detail"]["code"] == "type_mismatch"


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="Tesseract not installed here")
def test_real_tesseract_reads_a_synthetic_screenshot() -> None:
    read = ocr_isolated(screenshot(), "fra+eng", 30)
    assert "Kubernetes" in read.text and "Profil recherch" in read.text
    assert read.info.mean_confidence is not None and read.info.mean_confidence > 75


def test_ocr_confusions_are_fixed_only_towards_known_technologies() -> None:
    lexicon = {"fastapi": "FastAPI", "postgresql": "PostgreSQL", "go": "Go"}
    text = "+ Étudiant en informatique\nConcevoir l'API avec FastAPl et P0stgreSQL\nlabel lsolé"
    fixed, corrections = fix_ocr_text(text, lexicon)
    assert fixed.splitlines() == [
        "• Étudiant en informatique",
        "Concevoir l'API avec FastAPI et PostgreSQL",
        "label lsolé",  # ordinary words: never touched
    ]
    assert "FastAPl -> FastAPI" in corrections and "+ -> • (puce)" in corrections
