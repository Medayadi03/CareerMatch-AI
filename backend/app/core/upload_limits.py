"""Bound multipart requests before FastAPI parses or spools any file."""

import asyncio

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Every route that receives a document (CV PDF, LaTeX CV or job offer).
UPLOAD_PATHS = frozenset(
    {
        "/api/v1/documents/analyze",
        "/api/v1/cv/extract",
        "/api/v1/offers/extract",
        "/api/v1/cvtex/proposals",
        "/api/v1/subjects/documents",
    }
)


class DocumentUploadLimits:
    def __init__(
        self,
        app: ASGIApp,
        max_bytes: int,
        timeout: float,
        max_concurrent: int,
        larger: dict[str, int] | None = None,
    ) -> None:
        self.app = app
        self.max_bytes = max_bytes
        # Routes allowed a larger body (scanned catalogues of subjects), by path.
        self.larger = larger or {}
        self.timeout = timeout
        self.max_concurrent = max_concurrent
        self.active = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"].rstrip("/") not in UPLOAD_PATHS
        ):
            await self.app(scope, receive, send)
            return
        if self.active >= self.max_concurrent:
            await JSONResponse(
                {"detail": {"code": "busy", "message": "Réessayez plus tard."}},
                status_code=429,
                headers={"Retry-After": "2"},
            )(scope, receive, send)
            return
        self.active += 1
        max_bytes = self.larger.get(scope["path"].rstrip("/"), self.max_bytes)
        try:
            body = bytearray()
            try:
                async with asyncio.timeout(self.timeout):
                    while True:
                        message = await receive()
                        if message["type"] == "http.disconnect":
                            return
                        chunk = message.get("body", b"")
                        if len(body) + len(chunk) > max_bytes:
                            await JSONResponse(
                                {
                                    "detail": {
                                        "code": "request_too_large",
                                        "message": "La requête dépasse la taille autorisée.",
                                    }
                                },
                                status_code=413,
                            )(scope, receive, send)
                            return
                        body.extend(chunk)
                        if not message.get("more_body", False):
                            break
            except TimeoutError:
                await JSONResponse(
                    {
                        "detail": {
                            "code": "upload_timeout",
                            "message": "Délai de réception du fichier dépassé.",
                        }
                    },
                    status_code=408,
                )(scope, receive, send)
                return
            delivered = False

            async def replay() -> Message:
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {"type": "http.request", "body": bytes(body), "more_body": False}
                return await receive()

            await self.app(scope, replay, send)
        finally:
            self.active -= 1
