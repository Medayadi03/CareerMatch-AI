import asyncio
import subprocess
import sys

import pymupdf
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from app.core.config import Settings
from app.core.upload_limits import DocumentUploadLimits
from app.documents.models import ParsingLimits
from app.documents.service import DocumentServiceError, analyze_isolated
from app.main import create_app


def pdf_bytes(
    text: str = "Skills\nPython\nProjects\nAPI FastAPI", *, encrypted: bool = False
) -> bytes:
    with pymupdf.open() as doc:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text)
        if encrypted:
            return bytes(
                doc.tobytes(
                    encryption=pymupdf.PDF_ENCRYPT_AES_256,
                    owner_pw="synthetic-owner",
                    user_pw="synthetic-user",
                )
            )
        return bytes(doc.tobytes())


def test_real_upload_subprocess_and_swagger() -> None:
    with TestClient(create_app()) as client:
        response = client.post(
            "/api/v1/documents/analyze", files={"file": ("cv.pdf", pdf_bytes(), "application/pdf")}
        )
        assert response.status_code == 200
        body = response.json()
        assert "Python" in body["document"]["pages"][0]["text"]
        assert body["document"]["pages"][0]["blocks"][0]["bbox"]
        assert body["structure"]["technology_mentions"][0]["technology"] == "Python"
        assert body["profile"]["schema_version"] == "3.0"
        assert body["profile"]["skills"][0]["value"] == "Python"
        assert response.headers["cache-control"] == "no-store"
        assert "filename" not in body
        schema = client.get("/openapi.json").json()
        content = schema["paths"]["/api/v1/documents/analyze"]["post"]["requestBody"]["content"]
        assert "multipart/form-data" in content


def test_invalid_empty_encrypted_and_wrong_type() -> None:
    with TestClient(create_app()) as client:
        for data, mime, status, code in [
            (b"not a PDF", "application/pdf", 422, "invalid_pdf"),
            (b"", "application/pdf", 422, "empty_file"),
            (pdf_bytes(encrypted=True), "application/pdf", 422, "encrypted_pdf"),
            (b"text", "text/plain", 415, "unsupported_media_type"),
        ]:
            response = client.post(
                "/api/v1/documents/analyze", files={"file": ("cv.pdf", data, mime)}
            )
            assert response.status_code == status
            assert response.json()["detail"]["code"] == code


def test_empty_page_is_not_fabricated() -> None:
    with TestClient(create_app()) as client:
        response = client.post(
            "/api/v1/documents/analyze",
            files={"file": ("scan.pdf", pdf_bytes(""), "application/pdf")},
        )
        assert response.status_code == 200
        assert response.json()["structure"] is None
        assert response.json()["extraction_status"] == "blocked"


def test_missing_file_and_upload_size_limit() -> None:
    with TestClient(create_app(Settings(pdf_max_bytes=10))) as client:
        assert client.post("/api/v1/documents/analyze").status_code == 422
        response = client.post(
            "/api/v1/documents/analyze",
            files={"file": ("cv.pdf", b"%PDF-" + b"x" * 100, "application/pdf")},
        )
        assert response.status_code == 413
        assert response.json()["detail"]["code"] == "file_too_large"


def test_chunked_body_limit_does_not_trust_content_length() -> None:
    with TestClient(create_app(Settings(pdf_max_bytes=10))) as client:
        response = client.post(
            "/api/v1/documents/analyze",
            content=iter([b"a" * 40000] * 2),
            headers={"Content-Type": "multipart/form-data; boundary=demo"},
        )
        assert response.status_code == 413
        assert response.json()["detail"]["code"] == "request_too_large"


def test_real_worker_timeout_returns_504_and_health_survives() -> None:
    with TestClient(create_app(Settings(pdf_timeout_seconds=0.0001))) as client:
        response = client.post(
            "/api/v1/documents/analyze", files={"file": ("cv.pdf", pdf_bytes(), "application/pdf")}
        )
        assert response.status_code == 504
        assert client.get("/api/v1/health/live").status_code == 200


def test_post_cors() -> None:
    with TestClient(create_app()) as client:
        response = client.options(
            "/api/v1/documents/analyze",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert response.status_code == 200


def test_worker_crash_does_not_leak_diagnostics() -> None:
    # A separate crashing command verifies the subprocess failure envelope with a local patch.
    from unittest.mock import patch

    failure = subprocess.CompletedProcess([sys.executable], 1, b"", b"private document content")
    with patch("app.documents.service.subprocess.run", return_value=failure):
        try:
            analyze_isolated(b"%PDF-", ParsingLimits(), 1)
        except DocumentServiceError as error:
            assert error.status == 500
            assert "private" not in str(error)
        else:
            raise AssertionError("Expected a sanitized service error")


def test_upload_concurrency_and_timeout_release_capacity() -> None:
    async def scenario() -> None:
        entered = asyncio.Event()
        release = asyncio.Event()
        messages: list[Message] = []

        async def app(scope: Scope, receive: Receive, send: Send) -> None:
            await receive()
            entered.set()
            await release.wait()

        async def receive() -> Message:
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message: Message) -> None:
            messages.append(message)

        scope: Scope = {"type": "http", "method": "POST", "path": "/api/v1/documents/analyze"}
        middleware = DocumentUploadLimits(app, max_bytes=100, timeout=0.01, max_concurrent=1)
        first = asyncio.create_task(middleware(scope, receive, send))
        await entered.wait()
        await middleware(scope, receive, send)
        assert messages[0]["status"] == 429
        release.set()
        await first
        assert middleware.active == 0
        messages.clear()

        async def slow_receive() -> Message:
            await asyncio.sleep(1)
            return await receive()

        await middleware(scope, slow_receive, send)
        assert messages[0]["status"] == 408
        assert middleware.active == 0

    asyncio.run(scenario())
