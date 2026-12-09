"""Image offers read by the VLM and cross-checked by Tesseract (synthetic data only)."""

import pytest
from test_offer_extraction import OFFER, client
from test_offer_ocr import fake_ocr, screenshot

from app.core.config import Settings
from app.documents.ocr import OcrOutput
from app.documents.vision import VisionError
from app.offers.crossread import cross_check, read_with_vision, witness_only, witnessed
from app.offers.models import OfferProfile, Requirement


def _req(name: str, **update: object) -> Requirement:
    requirement = Requirement(
        name=name, category="technical", strength="mandatory", reason="model", source=name,
        evidence=["o-l1"],
    )  # fmt: skip
    return requirement.model_copy(update=update)


class FakeVision:
    model = "fake-vlm"

    def __init__(self, text: str | None) -> None:
        self.text = text

    def read(self, image: bytes) -> str:
        if self.text is None:
            raise VisionError("vision_unreachable_or_timeout")
        return self.text


def test_a_close_misread_by_tesseract_still_confirms_the_name() -> None:
    witness = "Stack : FastAPt, Kubemetes, Pyth0n et Power Bl"
    for name in ("FastAPI", "Kubernetes", "Python", "Power BI"):
        assert witnessed(name, witness), name
    # Short names need the exact word; a plausible invented name is not confirmed.
    assert not witnessed("n8n", "Stack : nbn, FastAPt")
    assert not witnessed("Celery", witness)
    assert not witnessed("Python", "Stack : n8n, LangGraph, FastAPI, Qdrant, React")


def test_names_read_by_the_vlm_alone_are_not_scored() -> None:
    # Observed on a blurred capture: the VLM wrote Python and Celery for n8n and Qdrant.
    profile = OfferProfile(
        requirements=[
            _req("FastAPI"),
            _req("Python"),
            _req("Celery"),
            _req("n8n", unverified=True),  # in no lexicon, flagged by verify_requirements
            _req("Communication", category="soft_skill"),
        ]
    )
    witness = "Technologies\nn8n, LangGraph, FastAPt, Qdrnt, React"
    unconfirmed, confirmed = cross_check(profile, witness)
    assert unconfirmed == ["Python", "Celery"]
    assert confirmed == ["n8n"]  # read identically by both engines: not a misread
    flags = {r.name: r.unverified for r in profile.requirements}
    assert flags == {
        "FastAPI": False, "Python": True, "Celery": True, "n8n": False, "Communication": False,
    }  # fmt: skip
    assert "VLM seul" in profile.requirements[1].reason


def test_technologies_only_tesseract_read_are_reported() -> None:
    primary = "Technologies : LangGraph, FastAPI, React"
    witness = "Technologies : LangGraph, FastAPt, React, Kubernetes"
    assert witness_only(primary, witness) == ["Kubernetes"]


def test_vision_failure_falls_back_to_tesseract_alone() -> None:
    info = fake_ocr().info
    assert read_with_vision(None, b"img", info) == (None, info)
    text, failed = read_with_vision(FakeVision(None), b"img", info)
    assert text is None and failed.vision_error == "vision_unreachable_or_timeout"
    short, empty = read_with_vision(FakeVision("Offre"), b"img", info)
    assert short is None and empty.vision_error == "vision_empty_text"
    text, ok = read_with_vision(FakeVision(OFFER), b"img", info)
    assert text == OFFER and ok.engine == "fake-vlm + tesseract" and ok.vision_ms is not None


def _witness_without(word: str) -> OcrOutput:
    output = fake_ocr()
    text = "\n".join(line for line in output.text.splitlines() if word not in line)
    return output.model_copy(update={"text": text})


def test_image_offer_uses_the_vlm_text_and_tesseract_as_witness(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.api.offers.ocr_isolated", lambda *_: _witness_without("Kubernetes"))
    with client() as test:
        test.app.state.vision = FakeVision(OFFER)  # type: ignore[attr-defined]
        body = test.post(
            "/api/v1/offers/extract",
            data={"source_type": "image"},
            files={"file": ("offre.png", screenshot(), "image/png")},
        ).json()
        details = test.get(body["details_url"]).json()
    assert details["ocr"]["engine"] == "fake-vlm + tesseract"
    assert details["ocr"]["unconfirmed"] == ["Kubernetes"]
    assert any("Kubernetes" in w and "non confirmée" in w for w in body["warnings"])
    kubernetes = next(r for r in details["requirements"] if r["name"] == "Kubernetes")
    assert kubernetes["unverified"] is True


def test_unreachable_vlm_keeps_the_tesseract_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.api.offers.ocr_isolated", lambda *_: fake_ocr())
    with client() as test:
        test.app.state.vision = FakeVision(None)  # type: ignore[attr-defined]
        body = test.post(
            "/api/v1/offers/extract",
            data={"source_type": "image"},
            files={"file": ("offre.png", screenshot(), "image/png")},
        ).json()
    assert body["source_type"] == "image"
    assert any("Tesseract seul" in w for w in body["warnings"])


def test_vision_model_setting_can_be_disabled() -> None:
    assert Settings(vision_model="").vision_model is None
    assert Settings(_env_file=None).vision_model == "qwen2.5vl:3b"
