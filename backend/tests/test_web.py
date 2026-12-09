"""The built student site is served by the same container, behind the API routes."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def test_site_is_served_on_root_and_api_keeps_priority(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<!doctype html><title>CareerMatch</title>", "utf-8")
    with TestClient(create_app(Settings(web_dir=str(tmp_path)))) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "CareerMatch" in page.text
        assert (
            client.get("/api/v1/health/live").headers["content-type"].startswith("application/json")
        )


def test_without_a_build_the_api_runs_alone(tmp_path: Path) -> None:
    with TestClient(create_app(Settings(web_dir=str(tmp_path / "absent")))) as client:
        assert client.get("/").status_code == 404


def test_pages_are_revalidated_and_hashed_assets_cached(tmp_path: Path) -> None:
    """After an update the browser must load the new bundle, not a cached index.html."""
    (tmp_path / "index.html").write_text("<!doctype html><title>CareerMatch</title>", "utf-8")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "index-abc123.js").write_text("console.log(1)", "utf-8")
    with TestClient(create_app(Settings(web_dir=str(tmp_path)))) as client:
        assert client.get("/").headers["cache-control"] == "no-cache"
        asset = client.get("/assets/index-abc123.js")
        assert asset.headers["cache-control"].endswith("immutable")
        assert client.get("/missing.js").status_code == 404
